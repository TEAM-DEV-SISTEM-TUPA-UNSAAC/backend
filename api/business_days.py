from datetime import date, datetime, timedelta
import math

from django.utils import timezone


def _to_local_date(valor: date | datetime) -> date:
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            return timezone.localtime(valor).date()
        return valor.date()
    return valor


def _cargar_feriados(
    fecha_desde: date,
    fecha_hasta: date,
    feriados: set[date] | None = None,
) -> set[date]:
    if feriados is not None:
        return feriados

    from .models import Feriado

    return set(
        Feriado.objects.filter(fecha__range=(fecha_desde, fecha_hasta)).values_list(
            'fecha',
            flat=True,
        )
    )


def es_dia_habil(fecha: date | datetime, feriados: set[date] | None = None) -> bool:
    """Retorna True si la fecha es de lunes a viernes y no es un feriado registrado."""
    dia = _to_local_date(fecha)
    if dia.weekday() >= 5:
        return False
    feriados_set = _cargar_feriados(dia, dia, feriados)
    return dia not in feriados_set


def sumar_dias_habiles(
    fecha_inicio: date | datetime,
    dias_habiles: int,
    feriados: set[date] | None = None,
) -> date:
    """Suma N días hábiles a una fecha excluyendo sábados, domingos y feriados."""
    actual = _to_local_date(fecha_inicio)
    if dias_habiles <= 0:
        return actual

    # Ventana conservadora para traer feriados en una sola consulta SQL
    rango_estimado = max(dias_habiles * 3, 21)
    feriados_set = _cargar_feriados(
        actual + timedelta(days=1),
        actual + timedelta(days=rango_estimado),
        feriados,
    )

    restantes = dias_habiles
    while restantes > 0:
        actual += timedelta(days=1)
        if actual.weekday() < 5 and actual not in feriados_set:
            restantes -= 1

    return actual


def contar_dias_habiles_transcurridos(
    fecha_inicio: date | datetime,
    fecha_actual: date | datetime | None = None,
    feriados: set[date] | None = None,
) -> int:
    """Cuenta cuántos días hábiles han transcurrido después de fecha_inicio hasta fecha_actual."""
    inicio = _to_local_date(fecha_inicio)
    fin = _to_local_date(fecha_actual) if fecha_actual is not None else timezone.localdate()

    if fin <= inicio:
        return 0

    feriados_set = _cargar_feriados(inicio + timedelta(days=1), fin, feriados)
    cursor = inicio
    transcurridos = 0
    while cursor < fin:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5 and cursor not in feriados_set:
            transcurridos += 1

    return transcurridos


def calcular_plazo_subsanacion(
    dt_inicio: datetime | None = None,
    horas_habiles: int = 48,
    feriados: set[date] | None = None,
) -> datetime:
    """Calcula la fecha/hora límite de subsanación (por defecto 48 horas = 2 días hábiles)."""
    base = dt_inicio if dt_inicio is not None else timezone.now()
    base_local = timezone.localtime(base) if timezone.is_aware(base) else base

    dias_habiles = max(1, math.ceil(horas_habiles / 24))
    fecha_limite = sumar_dias_habiles(base_local.date(), dias_habiles, feriados=feriados)

    resultado = datetime.combine(
        fecha_limite,
        base_local.time(),
        tzinfo=base_local.tzinfo,
    )
    return resultado
