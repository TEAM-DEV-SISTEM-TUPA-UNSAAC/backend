import re
from uuid import uuid4

from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from .models import DocumentoAdjunto, Expediente, Feriado, TrazabilidadExpediente
from .pagination import StandardResultsSetPagination
from .permissions import ConsultaAnonimaPorClave, IsOwnerExpediente, IsSolicitanteExpediente
from .solicitudes_archivos import guardar_adjuntos_atomicamente, respuesta_documento, validar_archivo_subsanacion
from .solicitudes_serializers import (
    ConsultaRapidaCredencialesSerializer,
    ConsultaRapidaSeguimientoSerializer,
    ExpedienteDetalleSerializer,
    ExpedienteResumenSerializer,
    FiltrosMisSolicitudesSerializer,
    SolicitudVirtualSerializer,
    SubsanacionSerializer,
    normalizar_credencial_expediente,
)

EstadoExpediente = Expediente.EstadoExpediente
EstadoDocumento = DocumentoAdjunto.EstadoCalificacion
ESTADOS_HISTORIAL = (EstadoExpediente.APROBADO, EstadoExpediente.RECHAZADO)
CAMPO_DOCUMENTO = re.compile(r'documento_([1-9][0-9]{0,18})')


def _detalle_queryset():
    return Expediente.objects.select_related('procedimiento', 'unidad_actual').prefetch_related(
        'documentos', 'trazabilidad',
    )


class SolicitudVirtualView(generics.GenericAPIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]
    serializer_class = SolicitudVirtualSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expediente = serializer.save()
        detalle = _detalle_queryset().get(pk=expediente.pk)
        respuesta = Response(
            ExpedienteDetalleSerializer(detalle, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )
        add_never_cache_headers(respuesta)
        return respuesta


class MisSolicitudesView(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = ExpedienteResumenSerializer
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        filtros = FiltrosMisSolicitudesSerializer(data=self.request.query_params)
        filtros.is_valid(raise_exception=True)
        valores = filtros.validated_data

        observados = DocumentoAdjunto.objects.filter(estado_calificacion=EstadoDocumento.OBSERVADO).only(
            'expediente_id', 'estado_calificacion', 'observacion_evaluador',
        )
        queryset = (
            Expediente.objects.filter(solicitante_id=self.request.user.pk)
            .select_related('procedimiento')
            .prefetch_related(Prefetch('documentos', queryset=observados))
            .order_by('-fecha_ingreso', '-pk')
        )
        if valores.get('grupo') == 'historial':
            queryset = queryset.filter(estado__in=ESTADOS_HISTORIAL)
        elif valores.get('grupo') == 'en_curso':
            queryset = queryset.exclude(estado__in=ESTADOS_HISTORIAL)
        if 'estado' in valores:
            queryset = queryset.filter(estado=valores['estado'])
        return queryset

    def list(self, request, *args, **kwargs):
        pagina = self.paginate_queryset(self.get_queryset())
        contexto = self.get_serializer_context()
        contexto['hoy'] = timezone.localdate()
        if pagina:
            inicio = min(timezone.localdate(expediente.fecha_ingreso) for expediente in pagina)
            fin = max(
                timezone.localdate(expediente.fecha_resolucion)
                if expediente.fecha_resolucion else contexto['hoy']
                for expediente in pagina
            )
            contexto['feriados'] = set(
                Feriado.objects.filter(fecha__range=(inicio, fin)).values_list('fecha', flat=True)
            )
        serializer = self.get_serializer(pagina, context=contexto, many=True)
        respuesta = self.get_paginated_response(serializer.data)
        add_never_cache_headers(respuesta)
        return respuesta


class ConsultaPorClaveThrottle(SimpleRateThrottle):
    scope = 'consulta-expediente-por-clave'
    rate = '20/minute'

    def get_cache_key(self, request, view):
        if request.user.is_authenticated:
            return None
        numero = view.kwargs.get('numero_expediente')
        if numero is None and isinstance(request.data, dict):
            numero = request.data.get('numero_expediente')
        if not isinstance(numero, str):
            return None
        numero = normalizar_credencial_expediente(numero)
        if len(numero) > 25 or not numero.isascii() or not numero.replace('-', '').isalnum():
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': numero,
        }


class ConsultaRapidaView(generics.GenericAPIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser, FormParser]
    throttle_classes = [ConsultaPorClaveThrottle]
    serializer_class = ConsultaRapidaCredencialesSerializer

    def post(self, request, *args, **kwargs):
        mensaje = {'detail': 'El número de expediente o la clave de seguridad no son válidos.'}
        credenciales = self.get_serializer(data=request.data)
        if not credenciales.is_valid():
            return Response(mensaje, status=status.HTTP_400_BAD_REQUEST)

        expediente = _detalle_queryset().filter(**credenciales.validated_data).first()
        if expediente is None:
            return Response(mensaje, status=status.HTTP_404_NOT_FOUND)

        detalle = ConsultaRapidaSeguimientoSerializer(expediente, context=self.get_serializer_context())
        respuesta = Response(detalle.data)
        add_never_cache_headers(respuesta)
        return respuesta


class ConsultaExpedienteView(generics.GenericAPIView):
    permission_classes = [IsOwnerExpediente | ConsultaAnonimaPorClave]
    throttle_classes = [ConsultaPorClaveThrottle]
    lookup_field = 'numero_expediente'

    def get_queryset(self):
        queryset = super().get_queryset()
        if not self.request.user.is_authenticated:
            clave = normalizar_credencial_expediente(self.request.query_params.get('clave', ''))
            queryset = queryset.filter(clave_seguridad=clave)
        return queryset


class ExpedienteDetalleView(ConsultaExpedienteView):
    serializer_class = ExpedienteDetalleSerializer
    queryset = _detalle_queryset()

    def get(self, request, *args, **kwargs):
        expediente = self.get_object()
        respuesta = Response(self.get_serializer(expediente).data)
        add_never_cache_headers(respuesta)
        return respuesta


class ExpedienteDocumentoView(ConsultaExpedienteView):
    queryset = Expediente.objects.all()

    def get(self, request, *args, **kwargs):
        expediente = self.get_object()
        documento = get_object_or_404(
            DocumentoAdjunto, expediente=expediente, pk=self.kwargs['documento_id']
        )
        return respuesta_documento(documento)


class SubsanarExpedienteView(generics.GenericAPIView):
    permission_classes = [IsAuthenticated, IsSolicitanteExpediente]
    parser_classes = [MultiPartParser]
    serializer_class = SubsanacionSerializer
    queryset = Expediente.objects.select_for_update()
    lookup_field = 'numero_expediente'

    def post(self, request, *args, **kwargs):
        with guardar_adjuntos_atomicamente() as archivos_guardados:
            expediente = self.get_object()
            self._subsanar(expediente, request, archivos_guardados)

        detalle = _detalle_queryset().get(pk=expediente.pk)
        respuesta = Response(ExpedienteDetalleSerializer(detalle, context=self.get_serializer_context()).data)
        add_never_cache_headers(respuesta)
        return respuesta

    def _subsanar(self, expediente, request, archivos_guardados):
        if expediente.estado != EstadoExpediente.OBSERVADO:
            raise ValidationError({'estado': 'Solo se puede subsanar un expediente observado.'})
        if not expediente.fecha_limite_subsanacion or timezone.now() >= expediente.fecha_limite_subsanacion:
            raise ValidationError({'fecha_limite_subsanacion': 'El plazo de subsanación no está vigente.'})

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        archivos = self._leer_archivos(request)
        documentos = {
            documento.pk: documento for documento in
            expediente.documentos.filter(pk__in=archivos).select_related('requisito')
            .select_for_update(of=('self',)).order_by('pk')
        }
        reemplazos = []
        for documento_id, archivo in archivos.items():
            campo = f'documento_{documento_id}'
            documento = documentos.get(documento_id)
            if not documento or documento.estado_calificacion != EstadoDocumento.OBSERVADO:
                raise ValidationError({campo: 'Selecciona un documento observado de este expediente.'})
            extension = validar_archivo_subsanacion(campo, archivo, documento)
            reemplazos.append((documento, archivo, extension))

        for documento, archivo, extension in reemplazos:
            documento.archivo.save(f'{uuid4().hex}{extension}', archivo, save=False)
            archivos_guardados.append((documento.archivo.storage, documento.archivo.name))
            documento.nombre_original = archivo.name
            documento.tamano_bytes = archivo.size
            documento.version += 1
            documento.estado_calificacion = EstadoDocumento.PENDIENTE
            documento.save(update_fields=(
                'archivo', 'nombre_original', 'tamano_bytes', 'version',
                'estado_calificacion', 'actualizado_en',
            ))

        ultimo_evento = expediente.trazabilidad.last()
        etapa = expediente.etapa_segun_trazabilidad(ultimo_evento)
        expediente.aclaracion_ciudadano = serializer.validated_data['aclaracion_ciudadano']
        expediente.estado = EstadoExpediente.SUBSANADO
        expediente.save(update_fields=('aclaracion_ciudadano', 'estado', 'actualizado_en'))
        TrazabilidadExpediente.objects.create(
            expediente=expediente,
            etapa=etapa,
            estado_resultante=expediente.estado,
            titulo='Subsanación presentada',
            descripcion=f'Documentos reemplazados: {len(reemplazos)}.',
            usuario=request.user,
        )

    @staticmethod
    def _leer_archivos(request):
        archivos = {}
        for campo in request.data:
            if campo == 'aclaracion_ciudadano' and campo not in request.FILES:
                continue
            coincidencia = CAMPO_DOCUMENTO.fullmatch(campo)
            valores = request.FILES.getlist(campo)
            if not coincidencia or len(valores) != 1 or len(request.data.getlist(campo)) != 1:
                raise ValidationError({campo: 'Envía un archivo por campo documento_<id>.'})
            documento_id = int(coincidencia[1])
            if documento_id > 2**63 - 1:
                raise ValidationError({campo: 'Identificador de documento inválido.'})
            archivos[documento_id] = valores[0]
        if not archivos:
            raise ValidationError({'documentos': 'Adjunta al menos un documento observado.'})
        return archivos
