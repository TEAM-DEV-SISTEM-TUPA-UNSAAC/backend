from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from rest_framework import generics, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from .admin_alertas import (
    ESTADOS_FINALES,
    cargar_feriados_para_expedientes,
    evaluar_plazo_expediente,
)
from .admin_expedientes_serializers import (
    ExpedienteAdminListSerializer,
    FiltrosAdminExpedientesSerializer,
    RegistroPresencialSerializer,
)
from .filters import normalizar_texto
from .models import Expediente, Procedimiento, Sede
from .pagination import StandardResultsSetPagination
from .permissions import IsPersonalAdministrativo
from .serializers import SedePresentacionSerializer
from .solicitudes_serializers import ExpedienteDetalleSerializer


def _admin_expedientes_queryset():
    return Expediente.objects.select_related(
        'procedimiento',
        'unidad_actual',
        'sede_recepcion',
    ).order_by('-fecha_ingreso', '-pk')


def _filtrar_busqueda_expedientes(queryset, query: str):
    tokens = [token for token in normalizar_texto(query).split() if token]
    if not tokens:
        return queryset

    candidatos = queryset.values_list(
        'id',
        'numero_expediente',
        'dni_administrado',
        'nombre_administrado',
        'procedimiento__codigo',
        'procedimiento__denominacion',
    )
    coincidentes = []
    for exp_id, numero, dni, nombre, proc_cod, proc_den in candidatos:
        texto = normalizar_texto(f'{numero} {dni} {nombre} {proc_cod} {proc_den}')
        if all(token in texto for token in tokens):
            coincidentes.append(exp_id)
    return queryset.filter(id__in=coincidentes)


class AdminExpedientesListView(generics.ListAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = ExpedienteAdminListSerializer
    pagination_class = StandardResultsSetPagination

    def _leer_filtros(self):
        filtros = FiltrosAdminExpedientesSerializer(data=self.request.query_params)
        filtros.is_valid(raise_exception=True)
        return filtros.validated_data

    def get_queryset(self):
        valores = self._leer_filtros()
        queryset = _admin_expedientes_queryset()

        if valores.get('estado'):
            queryset = queryset.filter(estado=valores['estado'])
        if valores.get('unidad'):
            queryset = queryset.filter(unidad_actual_id=valores['unidad'])
        if valores.get('procedimiento'):
            queryset = queryset.filter(
                procedimiento__codigo__iexact=valores['procedimiento'].strip()
            )
        if valores.get('canal'):
            queryset = queryset.filter(canal_ingreso=valores['canal'])
        if valores.get('fecha_desde'):
            queryset = queryset.filter(fecha_ingreso__date__gte=valores['fecha_desde'])
        if valores.get('fecha_hasta'):
            queryset = queryset.filter(fecha_ingreso__date__lte=valores['fecha_hasta'])
        if valores.get('q'):
            queryset = _filtrar_busqueda_expedientes(queryset, valores['q'])
        if valores.get('solo_criticos'):
            queryset = queryset.exclude(estado__in=ESTADOS_FINALES).filter(
                procedimiento__silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO
            )

        return queryset

    def list(self, request, *args, **kwargs):
        valores = self._leer_filtros()
        hoy = timezone.localdate()
        queryset = self.get_queryset()

        if valores.get('solo_criticos'):
            expedientes = list(queryset)
            feriados = cargar_feriados_para_expedientes(expedientes, hoy=hoy)
            evaluaciones = {}
            criticos = []
            for expediente in expedientes:
                ev = evaluar_plazo_expediente(expediente, hoy=hoy, feriados=feriados)
                if ev['es_alerta_critica']:
                    evaluaciones[expediente.pk] = ev
                    criticos.append(expediente)

            criticos.sort(
                key=lambda exp: (
                    evaluaciones[exp.pk]['dias_restantes']
                    if evaluaciones[exp.pk]['dias_restantes'] is not None
                    else 9999,
                    -evaluaciones[exp.pk]['porcentaje_plazo'],
                    exp.fecha_ingreso,
                )
            )
            pagina = self.paginate_queryset(criticos)
            contexto = self.get_serializer_context()
            contexto.update(hoy=hoy, feriados=feriados, _evaluaciones_plazo=evaluaciones)
            serializer = self.get_serializer(pagina, context=contexto, many=True)
            respuesta = self.get_paginated_response(serializer.data)
            add_never_cache_headers(respuesta)
            return respuesta

        pagina = self.paginate_queryset(queryset)
        contexto = self.get_serializer_context()
        contexto['hoy'] = hoy
        if pagina:
            contexto['feriados'] = cargar_feriados_para_expedientes(pagina, hoy=hoy)
        serializer = self.get_serializer(pagina, context=contexto, many=True)
        respuesta = self.get_paginated_response(serializer.data)
        add_never_cache_headers(respuesta)
        return respuesta


class AdminAlertasCriticasView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = ExpedienteAdminListSerializer

    def get(self, request, *args, **kwargs):
        hoy = timezone.localdate()
        candidatos = list(
            _admin_expedientes_queryset()
            .exclude(estado__in=ESTADOS_FINALES)
            .filter(
                procedimiento__silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO
            )
        )
        feriados = cargar_feriados_para_expedientes(candidatos, hoy=hoy) if candidatos else set()
        evaluaciones = {}
        criticos = []

        for expediente in candidatos:
            ev = evaluar_plazo_expediente(expediente, hoy=hoy, feriados=feriados)
            if ev['es_alerta_critica']:
                evaluaciones[expediente.pk] = ev
                criticos.append(expediente)

        criticos.sort(
            key=lambda exp: (
                evaluaciones[exp.pk]['dias_restantes']
                if evaluaciones[exp.pk]['dias_restantes'] is not None
                else 9999,
                -evaluaciones[exp.pk]['porcentaje_plazo'],
                exp.fecha_ingreso,
            )
        )

        fechas_limite = [exp.fecha_limite_legal for exp in criticos if exp.fecha_limite_legal]
        proximo_vencimiento = min(fechas_limite).isoformat() if fechas_limite else None

        contexto = self.get_serializer_context()
        contexto.update(hoy=hoy, feriados=feriados, _evaluaciones_plazo=evaluaciones)
        serializer = self.get_serializer(criticos, context=contexto, many=True)

        respuesta = Response(
            {
                'count': len(criticos),
                'proximo_vencimiento': proximo_vencimiento,
                'results': serializer.data,
            }
        )
        add_never_cache_headers(respuesta)
        return respuesta


class AdminSedesListView(generics.ListAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = SedePresentacionSerializer
    pagination_class = None

    def get_queryset(self):
        return Sede.objects.all().order_by('es_filial', 'ubicacion', 'unidad_presentacion')


class AdminRegistroPresencialView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    serializer_class = RegistroPresencialSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expediente = serializer.save()

        detalle = (
            Expediente.objects.select_related('procedimiento', 'unidad_actual', 'sede_recepcion')
            .prefetch_related('documentos', 'trazabilidad')
            .get(pk=expediente.pk)
        )
        datos = ExpedienteDetalleSerializer(
            detalle,
            context=self.get_serializer_context(),
        ).data
        datos['sede_recepcion'] = (
            SedePresentacionSerializer(detalle.sede_recepcion).data
            if detalle.sede_recepcion
            else None
        )
        respuesta = Response(datos, status=status.HTTP_201_CREATED)
        add_never_cache_headers(respuesta)
        return respuesta
