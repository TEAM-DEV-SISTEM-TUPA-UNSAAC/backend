import csv
from io import StringIO

from django.http import HttpResponse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from rest_framework import generics
from rest_framework.renderers import BaseRenderer, JSONRenderer
from rest_framework.response import Response

from .admin_alertas import (
    ESTADOS_FINALES,
    cargar_feriados_para_expedientes,
    evaluar_plazo_expediente,
)
from .admin_reportes_serializers import (
    AuditoriaEventoSerializer,
    FiltrosAdminAuditoriaSerializer,
    FiltrosAdminExportarCsvSerializer,
    FiltrosAdminReportesSerializer,
)
from .business_days import _to_local_date
from .filters import normalizar_texto
from .models import Expediente, TrazabilidadExpediente
from .pagination import StandardResultsSetPagination
from .permissions import IsPersonalAdministrativo

CSV_FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')
CSV_COLUMNAS_REPORTE = (
    'N° Expediente',
    'Procedimiento',
    'Canal',
    'Administrado',
    'DNI',
    'Dependencia',
    'Estado',
    'Fecha Ingreso',
    'Fecha Límite Legal',
    'Fecha Resolución',
    'Días Hábiles',
    'Tasa Pagada',
)


class CsvPassthroughRenderer(BaseRenderer):
    media_type = 'text/csv'
    format = 'csv'
    charset = 'utf-8'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if isinstance(data, bytes):
            return data
        if isinstance(data, str):
            return data.encode(self.charset)
        return JSONRenderer().render(data, accepted_media_type, renderer_context)


def sanitizar_celda_csv(valor) -> str:
    """Neutraliza prefijos de fórmulas peligrosas (=, +, -, @, tab, CR) para evitar CSV injection."""
    if valor is None:
        return ''
    texto = str(valor)
    if not texto:
        return ''
    recortado = texto.lstrip(' \t\r\n')
    if texto[0] in CSV_FORMULA_PREFIXES or (recortado and recortado[0] in ('=', '+', '-', '@')):
        return f"'{texto}"
    return texto


def _formatear_fecha_hora(valor) -> str:
    if valor is None:
        return ''
    dt = timezone.localtime(valor) if timezone.is_aware(valor) else valor
    return dt.strftime('%Y-%m-%d %H:%M')


def _porcentaje(parte: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round((parte / total) * 100, 1)


def _expedientes_reporte_queryset():
    return Expediente.objects.select_related(
        'procedimiento',
        'procedimiento__unidad_responsable',
        'unidad_actual',
    ).order_by('-fecha_ingreso', '-pk')


def _aplicar_filtros_expedientes_reporte(queryset, valores: dict):
    if valores.get('fecha_desde'):
        queryset = queryset.filter(fecha_ingreso__date__gte=valores['fecha_desde'])
    if valores.get('fecha_hasta'):
        queryset = queryset.filter(fecha_ingreso__date__lte=valores['fecha_hasta'])
    if valores.get('unidad'):
        queryset = queryset.filter(unidad_actual_id=valores['unidad'])
    if valores.get('estado'):
        queryset = queryset.filter(estado=valores['estado'])
    if valores.get('canal'):
        queryset = queryset.filter(canal_ingreso=valores['canal'])
    return queryset


def _auditoria_base_queryset():
    return TrazabilidadExpediente.objects.select_related(
        'expediente',
        'expediente__procedimiento',
        'expediente__procedimiento__unidad_responsable',
        'expediente__unidad_actual',
        'usuario',
        'usuario__perfil',
    ).order_by('-creado_en', '-pk')


def _filtrar_busqueda_auditoria(queryset, query: str):
    tokens = [token for token in normalizar_texto(query).split() if token]
    if not tokens:
        return queryset

    candidatos = queryset.values_list(
        'id',
        'expediente__numero_expediente',
        'expediente__procedimiento__codigo',
        'usuario__username',
        'usuario__first_name',
        'usuario__last_name',
        'usuario__email',
        'usuario__perfil__numero_documento',
        'titulo',
        'descripcion',
    )
    coincidentes = []
    for (
        evento_id,
        numero_exp,
        proc_cod,
        username,
        first_name,
        last_name,
        email,
        num_doc,
        titulo,
        descripcion,
    ) in candidatos:
        operador_texto = (
            f'{username} {first_name or ""} {last_name or ""} '
            f'{email or ""} {num_doc or ""}'
            if username is not None
            else 'sistema tupa'
        )
        texto = normalizar_texto(
            f'{numero_exp or ""} {proc_cod or ""} {operador_texto} '
            f'{titulo or ""} {descripcion or ""}'
        )
        if all(token in texto for token in tokens):
            coincidentes.append(evento_id)
    return queryset.filter(id__in=coincidentes)


class AdminReportesView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]

    def get(self, request, *args, **kwargs):
        filtros = FiltrosAdminReportesSerializer(data=request.query_params)
        filtros.is_valid(raise_exception=True)
        valores = filtros.validated_data

        hoy = timezone.localdate()
        expedientes_qs = _aplicar_filtros_expedientes_reporte(
            _expedientes_reporte_queryset(),
            valores,
        )
        expedientes = list(expedientes_qs)
        total_expedientes = len(expedientes)
        feriados = (
            cargar_feriados_para_expedientes(expedientes, hoy=hoy)
            if expedientes
            else set()
        )

        estado_enum = Expediente.EstadoExpediente
        canal_enum = Expediente.CanalIngreso

        pendientes_admision = 0
        pendientes_virtuales = 0
        en_calificacion = 0
        observados = 0
        verificados_aprobados = 0
        rechazados = 0
        por_vencer_24h = 0
        alertas_silencio_positivo = 0
        resueltos_total = 0
        resueltos_a_tiempo = 0
        total_virtual = 0
        total_presencial = 0
        conteo_unidades: dict[int | None, dict] = {}

        for expediente in expedientes:
            if expediente.canal_ingreso == canal_enum.VIRTUAL:
                total_virtual += 1
            elif expediente.canal_ingreso == canal_enum.PRESENCIAL:
                total_presencial += 1

            if expediente.estado == estado_enum.REGISTRADO:
                pendientes_admision += 1
                if expediente.canal_ingreso == canal_enum.VIRTUAL:
                    pendientes_virtuales += 1
            elif expediente.estado in (estado_enum.EN_CALIFICACION, estado_enum.SUBSANADO):
                en_calificacion += 1
            elif expediente.estado == estado_enum.OBSERVADO:
                observados += 1
            elif expediente.estado == estado_enum.APROBADO:
                verificados_aprobados += 1
            elif expediente.estado == estado_enum.RECHAZADO:
                rechazados += 1

            evaluacion = evaluar_plazo_expediente(expediente, hoy=hoy, feriados=feriados)
            if expediente.estado in ESTADOS_FINALES:
                resueltos_total += 1
                fecha_resolucion_local = _to_local_date(
                    expediente.fecha_resolucion or expediente.actualizado_en
                )
                if (
                    expediente.fecha_limite_legal is None
                    or fecha_resolucion_local <= expediente.fecha_limite_legal
                ):
                    resueltos_a_tiempo += 1
            else:
                dias_restantes = evaluacion['dias_restantes']
                if dias_restantes is not None and dias_restantes <= 1:
                    por_vencer_24h += 1
                if evaluacion['es_alerta_critica']:
                    alertas_silencio_positivo += 1

            unidad = expediente.unidad_actual or expediente.procedimiento.unidad_responsable
            unidad_key = unidad.pk if unidad else None
            if unidad_key not in conteo_unidades:
                conteo_unidades[unidad_key] = {
                    'unidad_id': unidad.pk if unidad else None,
                    'nombre': unidad.nombre if unidad else 'Sin dependencia asignada',
                    'sigla': unidad.sigla if unidad else '',
                    'cantidad': 0,
                }
            conteo_unidades[unidad_key]['cantidad'] += 1

        distribucion_dependencias = sorted(
            (
                {
                    **item,
                    'porcentaje': _porcentaje(item['cantidad'], total_expedientes),
                }
                for item in conteo_unidades.values()
            ),
            key=lambda item: (-item['cantidad'], item['nombre']),
        )

        ultimos_qs = (
            _auditoria_base_queryset().filter(
                expediente_id__in=expedientes_qs.order_by().values('pk')
            )[:5]
            if total_expedientes > 0
            else []
        )
        ultimos_movimientos = AuditoriaEventoSerializer(ultimos_qs, many=True).data

        respuesta = Response(
            {
                'filtros_aplicados': {
                    'fecha_desde': (
                        valores['fecha_desde'].isoformat()
                        if valores.get('fecha_desde')
                        else None
                    ),
                    'fecha_hasta': (
                        valores['fecha_hasta'].isoformat()
                        if valores.get('fecha_hasta')
                        else None
                    ),
                    'unidad': valores.get('unidad'),
                },
                'kpis': {
                    'pendientes_admision': pendientes_admision,
                    'pendientes_virtuales': pendientes_virtuales,
                    'en_calificacion': en_calificacion,
                    'observados': observados,
                    'verificados_aprobados': verificados_aprobados,
                    'rechazados': rechazados,
                    'por_vencer_24h': por_vencer_24h,
                    'alertas_silencio_positivo': alertas_silencio_positivo,
                    'total_expedientes': total_expedientes,
                    'resueltos_total': resueltos_total,
                    'resueltos_a_tiempo': resueltos_a_tiempo,
                    'eficiencia_a_tiempo_pct': _porcentaje(resueltos_a_tiempo, resueltos_total),
                },
                'distribucion_dependencias': distribucion_dependencias,
                'resumen_canales': {
                    'virtual': total_virtual,
                    'presencial': total_presencial,
                    'virtual_pct': _porcentaje(total_virtual, total_expedientes),
                    'presencial_pct': _porcentaje(total_presencial, total_expedientes),
                },
                'ultimos_movimientos': ultimos_movimientos,
            }
        )
        add_never_cache_headers(respuesta)
        return respuesta


class AdminAuditoriaListView(generics.ListAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = AuditoriaEventoSerializer
    pagination_class = StandardResultsSetPagination

    def _leer_filtros(self):
        filtros = FiltrosAdminAuditoriaSerializer(data=self.request.query_params)
        filtros.is_valid(raise_exception=True)
        return filtros.validated_data

    def get_queryset(self):
        valores = self._leer_filtros()
        queryset = _auditoria_base_queryset()

        if valores.get('numero_expediente'):
            queryset = queryset.filter(
                expediente__numero_expediente__icontains=valores['numero_expediente'].strip()
            )
        if valores.get('estado_resultante'):
            queryset = queryset.filter(estado_resultante=valores['estado_resultante'])
        if valores.get('unidad'):
            queryset = queryset.filter(expediente__unidad_actual_id=valores['unidad'])
        if valores.get('fecha_desde'):
            queryset = queryset.filter(creado_en__date__gte=valores['fecha_desde'])
        if valores.get('fecha_hasta'):
            queryset = queryset.filter(creado_en__date__lte=valores['fecha_hasta'])
        if valores.get('q'):
            queryset = _filtrar_busqueda_auditoria(queryset, valores['q'])

        return queryset

    def list(self, request, *args, **kwargs):
        respuesta = super().list(request, *args, **kwargs)
        add_never_cache_headers(respuesta)
        return respuesta


class AdminReportesExportarCsvView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]
    renderer_classes = [JSONRenderer, CsvPassthroughRenderer]

    def get(self, request, *args, **kwargs):
        filtros = FiltrosAdminExportarCsvSerializer(data=request.query_params)
        filtros.is_valid(raise_exception=True)
        valores = filtros.validated_data

        hoy = timezone.localdate()
        expedientes = list(
            _aplicar_filtros_expedientes_reporte(
                _expedientes_reporte_queryset(),
                valores,
            )
        )
        feriados = (
            cargar_feriados_para_expedientes(expedientes, hoy=hoy)
            if expedientes
            else set()
        )

        buffer = StringIO()
        buffer.write('\ufeff')
        writer = csv.writer(buffer, lineterminator='\r\n')
        writer.writerow(CSV_COLUMNAS_REPORTE)

        for expediente in expedientes:
            evaluacion = evaluar_plazo_expediente(expediente, hoy=hoy, feriados=feriados)
            unidad = expediente.unidad_actual or expediente.procedimiento.unidad_responsable
            fila = (
                expediente.numero_expediente,
                f'{expediente.procedimiento.codigo} - {expediente.procedimiento.denominacion}',
                expediente.get_canal_ingreso_display(),
                expediente.nombre_administrado,
                expediente.dni_administrado,
                unidad.nombre if unidad else '',
                expediente.get_estado_display(),
                _formatear_fecha_hora(expediente.fecha_ingreso),
                expediente.fecha_limite_legal.isoformat() if expediente.fecha_limite_legal else '',
                _formatear_fecha_hora(expediente.fecha_resolucion),
                evaluacion['dias_transcurridos'],
                f'{expediente.monto_pagado:.2f}',
            )
            writer.writerow([sanitizar_celda_csv(celda) for celda in fila])

        nombre_archivo = f'reporte-tupa-{hoy.strftime("%Y%m%d")}.csv'
        respuesta = HttpResponse(
            buffer.getvalue().encode('utf-8'),
            content_type='text/csv; charset=utf-8',
        )
        respuesta['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'
        respuesta['X-Content-Type-Options'] = 'nosniff'
        add_never_cache_headers(respuesta)
        return respuesta
