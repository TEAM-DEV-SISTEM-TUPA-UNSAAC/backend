from datetime import date

from django.utils import timezone

from .business_days import _to_local_date, contar_dias_habiles_transcurridos
from .models import Expediente, Feriado, Procedimiento

ESTADOS_FINALES = (
    Expediente.EstadoExpediente.APROBADO,
    Expediente.EstadoExpediente.RECHAZADO,
)
UMBRAL_ALERTA_PORCENTAJE = 90


def cargar_feriados_para_expedientes(expedientes, hoy: date | None = None) -> set[date]:
    """Carga en una sola consulta todos los feriados necesarios para evaluar un lote de expedientes."""
    hoy_ref = hoy or timezone.localdate()
    fechas = [hoy_ref]
    for expediente in expedientes:
        if expediente.fecha_ingreso:
            fechas.append(_to_local_date(expediente.fecha_ingreso))
        if expediente.fecha_limite_legal:
            fechas.append(expediente.fecha_limite_legal)
        if expediente.fecha_resolucion:
            fechas.append(_to_local_date(expediente.fecha_resolucion))

    inicio = min(fechas)
    fin = max(fechas)
    return set(Feriado.objects.filter(fecha__range=(inicio, fin)).values_list('fecha', flat=True))


def calcular_dias_habiles_restantes(
    hoy: date,
    fecha_limite_legal: date | None,
    feriados: set[date],
) -> int | None:
    """Retorna días hábiles restantes (>0), 0 si vence hoy, o negativo si ya venció."""
    if fecha_limite_legal is None:
        return None
    if hoy == fecha_limite_legal:
        return 0
    if hoy < fecha_limite_legal:
        return contar_dias_habiles_transcurridos(hoy, fecha_limite_legal, feriados=feriados)
    return -contar_dias_habiles_transcurridos(fecha_limite_legal, hoy, feriados=feriados)


def evaluar_plazo_expediente(
    expediente: Expediente,
    *,
    hoy: date | None = None,
    feriados: set[date] | None = None,
) -> dict:
    """Evalúa avance legal en días hábiles y determina riesgo crítico de Silencio Positivo."""
    hoy_ref = hoy or timezone.localdate()
    feriados_set = (
        feriados
        if feriados is not None
        else cargar_feriados_para_expedientes([expediente], hoy=hoy_ref)
    )

    resuelto = expediente.estado in ESTADOS_FINALES
    plazo = expediente.procedimiento.plazo_dias_habiles
    hasta = expediente.fecha_resolucion if resuelto and expediente.fecha_resolucion else hoy_ref
    dias_transcurridos = contar_dias_habiles_transcurridos(
        expediente.fecha_ingreso,
        hasta,
        feriados=feriados_set,
    )

    if plazo > 0:
        porcentaje_plazo = round((dias_transcurridos / plazo) * 100)
    else:
        porcentaje_plazo = 100 if resuelto else 0

    dias_restantes = (
        None
        if resuelto
        else calcular_dias_habiles_restantes(hoy_ref, expediente.fecha_limite_legal, feriados_set)
    )

    es_silencio_positivo = (
        expediente.procedimiento.silencio_administrativo
        == Procedimiento.SilencioAdministrativo.POSITIVO
    )

    es_alerta_critica = False
    motivo_alerta = ''
    nivel_urgencia = 'NORMAL'

    if not resuelto and es_silencio_positivo:
        vence_pronto = dias_restantes is not None and dias_restantes <= 1
        supera_umbral = plazo > 0 and porcentaje_plazo >= UMBRAL_ALERTA_PORCENTAJE
        if vence_pronto or supera_umbral:
            es_alerta_critica = True
            if dias_restantes is not None and dias_restantes < 0:
                nivel_urgencia = 'VENCIDO'
                motivo_alerta = (
                    f'Plazo vencido hace {abs(dias_restantes)} '
                    f'{"día hábil" if abs(dias_restantes) == 1 else "días hábiles"} '
                    '(Silencio Administrativo Positivo en riesgo inmediato).'
                )
            elif dias_restantes == 0:
                nivel_urgencia = 'HOY'
                motivo_alerta = 'Vence hoy: Silencio Administrativo Positivo en riesgo crítico.'
            elif dias_restantes == 1:
                nivel_urgencia = 'CRITICO'
                motivo_alerta = 'Vence en menos de 24h hábiles (Silencio Administrativo Positivo).'
            else:
                nivel_urgencia = 'CRITICO'
                motivo_alerta = (
                    f'Superó el {porcentaje_plazo}% del plazo legal '
                    '(Silencio Administrativo Positivo).'
                )

    return {
        'plazo_dias_habiles': plazo,
        'dias_transcurridos': dias_transcurridos,
        'dias_restantes': dias_restantes,
        'porcentaje_plazo': porcentaje_plazo,
        'es_alerta_critica': es_alerta_critica,
        'nivel_urgencia': nivel_urgencia,
        'motivo_alerta': motivo_alerta,
    }
