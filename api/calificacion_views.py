from pathlib import Path
import re
import shutil
import tempfile
import unicodedata
import zipfile

from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .business_days import calcular_plazo_subsanacion
from .calificacion_serializers import (
    CalificarDocumentoSerializer,
    DictamenExpedienteSerializer,
)
from .models import DocumentoAdjunto, Expediente, TrazabilidadExpediente
from .permissions import IsPersonalAdministrativo
from .solicitudes_serializers import (
    DocumentoExpedienteSerializer,
    ExpedienteDetalleSerializer,
)
from .solicitudes_views import _detalle_queryset

EstadoExpediente = Expediente.EstadoExpediente
EstadoDocumento = DocumentoAdjunto.EstadoCalificacion
ESTADOS_FINALIZADOS = (EstadoExpediente.APROBADO, EstadoExpediente.RECHAZADO)


def _obtener_expediente_bloqueado(numero_expediente: str) -> Expediente:
    return get_object_or_404(
        Expediente.objects.select_for_update(),
        numero_expediente__iexact=(numero_expediente or '').strip(),
    )


def _validar_expediente_abierto(expediente: Expediente) -> None:
    if expediente.estado in ESTADOS_FINALIZADOS:
        raise ValidationError(
            {'estado': 'El expediente ya se encuentra finalizado y no admite modificaciones.'}
        )


def _etapa_revision_actual(expediente: Expediente) -> int:
    ultimo = expediente.trazabilidad.last()
    return max(2, expediente.etapa_segun_trazabilidad(ultimo))


def _sanitizar_segmento(texto: str, fallback: str = 'documento') -> str:
    sin_tildes = ''.join(
        ch for ch in unicodedata.normalize('NFKD', texto or '') if not unicodedata.combining(ch)
    )
    limpio = re.sub(r'[^a-zA-Z0-9]+', '_', sin_tildes).strip('_').lower()
    if not limpio:
        return fallback
    return limpio[:80].rstrip('_') or fallback


def _nombre_archivo_zip(indice: int, documento: DocumentoAdjunto, usados: set[str]) -> str:
    if documento.folio_inicio is not None:
        if documento.folio_fin is None or documento.folio_fin == documento.folio_inicio:
            etiqueta_folios = f'folio_{documento.folio_inicio}'
        else:
            etiqueta_folios = f'folios_{documento.folio_inicio}-{documento.folio_fin}'
    else:
        etiqueta_folios = 'sin_folio'

    nombre_fuente = documento.nombre_original or Path(documento.archivo.name).name
    ruta = Path(nombre_fuente)
    extension_raw = ruta.suffix.lower()
    extension = extension_raw if re.fullmatch(r'\.[a-z0-9]{1,10}', extension_raw) else ''
    base = _sanitizar_segmento(ruta.stem, fallback=documento.tipo_adjunto.lower())

    candidato = f'{indice:02d}_{etiqueta_folios}_{base}{extension}'
    if candidato not in usados:
        usados.add(candidato)
        return candidato

    sufijo = 2
    while True:
        alternativo = f'{indice:02d}_{etiqueta_folios}_{base}_{sufijo}{extension}'
        if alternativo not in usados:
            usados.add(alternativo)
            return alternativo
        sufijo += 1


class CalificarDocumentoView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = CalificarDocumentoSerializer

    def patch(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        datos = serializer.validated_data

        with transaction.atomic():
            expediente = _obtener_expediente_bloqueado(self.kwargs['numero_expediente'])
            _validar_expediente_abierto(expediente)

            documento = get_object_or_404(
                DocumentoAdjunto.objects.select_for_update(),
                expediente=expediente,
                pk=self.kwargs['documento_id'],
            )
            documento.estado_calificacion = datos['estado_calificacion']
            documento.observacion_evaluador = datos['observacion_evaluador']
            documento.save(
                update_fields=('estado_calificacion', 'observacion_evaluador', 'actualizado_en')
            )

            if documento.tipo_adjunto == DocumentoAdjunto.TipoAdjunto.VOUCHER:
                verificado = datos['estado_calificacion'] == EstadoDocumento.CONFORME
                if expediente.voucher_verificado != verificado:
                    expediente.voucher_verificado = verificado
                    expediente.save(update_fields=('voucher_verificado', 'actualizado_en'))

        documento.expediente = expediente
        respuesta = Response(
            DocumentoExpedienteSerializer(
                documento,
                context=self.get_serializer_context(),
            ).data
        )
        add_never_cache_headers(respuesta)
        return respuesta


class MarcarConformesView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            expediente = _obtener_expediente_bloqueado(self.kwargs['numero_expediente'])
            _validar_expediente_abierto(expediente)

            ahora = timezone.now()
            actualizados = expediente.documentos.update(
                estado_calificacion=EstadoDocumento.CONFORME,
                observacion_evaluador='',
                actualizado_en=ahora,
            )
            if expediente.documentos.filter(
                tipo_adjunto=DocumentoAdjunto.TipoAdjunto.VOUCHER
            ).exists():
                expediente.voucher_verificado = True
                expediente.save(update_fields=('voucher_verificado', 'actualizado_en'))

            etapa = _etapa_revision_actual(expediente)
            TrazabilidadExpediente.objects.create(
                expediente=expediente,
                etapa=etapa,
                estado_resultante=expediente.estado,
                titulo='Documentación marcada conforme',
                descripcion=(
                    f'Se marcaron {actualizados} documento(s) como conformes en bloque.'
                    if actualizados
                    else 'Revisión en bloque sin documentos adjuntos.'
                ),
                usuario=request.user,
                creado_en=ahora,
            )

        detalle = _detalle_queryset().get(pk=expediente.pk)
        respuesta = Response(
            ExpedienteDetalleSerializer(detalle, context=self.get_serializer_context()).data
        )
        add_never_cache_headers(respuesta)
        return respuesta


class RestablecerCalificacionView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            expediente = _obtener_expediente_bloqueado(self.kwargs['numero_expediente'])
            _validar_expediente_abierto(expediente)

            ahora = timezone.now()
            restablecidos = expediente.documentos.update(
                estado_calificacion=EstadoDocumento.PENDIENTE,
                observacion_evaluador='',
                actualizado_en=ahora,
            )
            if expediente.voucher_verificado:
                expediente.voucher_verificado = False
                expediente.save(update_fields=('voucher_verificado', 'actualizado_en'))

            etapa = _etapa_revision_actual(expediente)
            TrazabilidadExpediente.objects.create(
                expediente=expediente,
                etapa=etapa,
                estado_resultante=expediente.estado,
                titulo='Calificación documental restablecida',
                descripcion=f'Se restablecieron {restablecidos} documento(s) a estado pendiente.',
                usuario=request.user,
                creado_en=ahora,
            )

        detalle = _detalle_queryset().get(pk=expediente.pk)
        respuesta = Response(
            ExpedienteDetalleSerializer(detalle, context=self.get_serializer_context()).data
        )
        add_never_cache_headers(respuesta)
        return respuesta


class EmitirDictamenView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]
    serializer_class = DictamenExpedienteSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        accion = serializer.validated_data['accion']
        comentario = serializer.validated_data['comentario']

        with transaction.atomic():
            expediente = _obtener_expediente_bloqueado(self.kwargs['numero_expediente'])
            _validar_expediente_abierto(expediente)
            ahora = timezone.now()

            if accion == DictamenExpedienteSerializer.ACCION_OBSERVAR:
                self._emitir_observacion(expediente, comentario, request.user, ahora)
            elif accion == DictamenExpedienteSerializer.ACCION_APROBAR:
                self._emitir_aprobacion(expediente, comentario, request.user, ahora)
            else:
                self._emitir_rechazo(expediente, comentario, request.user, ahora)

        detalle = _detalle_queryset().get(pk=expediente.pk)
        respuesta = Response(
            ExpedienteDetalleSerializer(detalle, context=self.get_serializer_context()).data
        )
        add_never_cache_headers(respuesta)
        return respuesta

    @staticmethod
    def _emitir_observacion(expediente: Expediente, comentario: str, usuario, ahora) -> None:
        observados = expediente.documentos.filter(
            estado_calificacion=EstadoDocumento.OBSERVADO
        ).count()
        if observados < 1:
            raise ValidationError(
                {
                    'documentos': (
                        'Debe existir al menos un documento en estado OBSERVADO '
                        'para emitir observaciones.'
                    )
                }
            )

        expediente.estado = EstadoExpediente.OBSERVADO
        expediente.fecha_limite_subsanacion = calcular_plazo_subsanacion(
            ahora,
            horas_habiles=48,
        )
        if comentario:
            expediente.dictamen_tecnico = comentario
        expediente.save(
            update_fields=(
                'estado',
                'fecha_limite_subsanacion',
                'dictamen_tecnico',
                'actualizado_en',
            )
        )
        TrazabilidadExpediente.objects.create(
            expediente=expediente,
            etapa=2,
            estado_resultante=EstadoExpediente.OBSERVADO,
            titulo='Expediente observado para subsanación',
            descripcion=(
                comentario
                or f'Se observaron {observados} documento(s). Plazo de subsanación: 48 horas hábiles.'
            ),
            usuario=usuario,
            creado_en=ahora,
        )

    @staticmethod
    def _emitir_aprobacion(expediente: Expediente, comentario: str, usuario, ahora) -> None:
        if expediente.documentos.exclude(
            estado_calificacion=EstadoDocumento.CONFORME
        ).exists():
            raise ValidationError(
                {
                    'documentos': (
                        'Todos los documentos adjuntos deben estar en estado CONFORME '
                        'para aprobar el expediente.'
                    )
                }
            )

        expediente.estado = EstadoExpediente.APROBADO
        expediente.fecha_resolucion = ahora
        expediente.fecha_limite_subsanacion = None
        if comentario:
            expediente.dictamen_tecnico = comentario
        expediente.save(
            update_fields=(
                'estado',
                'fecha_resolucion',
                'fecha_limite_subsanacion',
                'dictamen_tecnico',
                'actualizado_en',
            )
        )
        TrazabilidadExpediente.objects.create(
            expediente=expediente,
            etapa=4,
            estado_resultante=EstadoExpediente.APROBADO,
            titulo='Emisión de Dictamen o Resolución',
            descripcion=comentario or 'Dictamen técnico favorable emitido.',
            usuario=usuario,
            creado_en=ahora,
        )
        TrazabilidadExpediente.objects.create(
            expediente=expediente,
            etapa=5,
            estado_resultante=EstadoExpediente.APROBADO,
            titulo='Notificación y Resultados',
            descripcion=comentario or 'Expediente aprobado y notificado al administrado.',
            usuario=usuario,
            creado_en=ahora,
        )

    @staticmethod
    def _emitir_rechazo(expediente: Expediente, comentario: str, usuario, ahora) -> None:
        expediente.estado = EstadoExpediente.RECHAZADO
        expediente.fecha_resolucion = ahora
        expediente.fecha_limite_subsanacion = None
        expediente.dictamen_tecnico = comentario
        expediente.save(
            update_fields=(
                'estado',
                'fecha_resolucion',
                'fecha_limite_subsanacion',
                'dictamen_tecnico',
                'actualizado_en',
            )
        )
        TrazabilidadExpediente.objects.create(
            expediente=expediente,
            etapa=5,
            estado_resultante=EstadoExpediente.RECHAZADO,
            titulo='Expediente rechazado',
            descripcion=comentario,
            usuario=usuario,
            creado_en=ahora,
        )


class DescargarExpedienteZipView(generics.GenericAPIView):
    permission_classes = [IsPersonalAdministrativo]

    def get(self, request, *args, **kwargs):
        expediente = get_object_or_404(
            Expediente,
            numero_expediente__iexact=(self.kwargs['numero_expediente'] or '').strip(),
        )
        documentos = list(expediente.documentos.order_by('folio_inicio', 'id'))
        if not documentos:
            respuesta = Response(
                {'detail': 'El expediente no tiene documentos adjuntos para descargar.'},
                status=status.HTTP_404_NOT_FOUND,
            )
            add_never_cache_headers(respuesta)
            return respuesta

        archivo_zip = tempfile.SpooledTemporaryFile(max_size=10 * 1024 * 1024)
        usados: set[str] = set()
        agregados = 0
        try:
            with zipfile.ZipFile(archivo_zip, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
                for indice, documento in enumerate(documentos, start=1):
                    if not documento.archivo:
                        continue
                    try:
                        origen = documento.archivo.open('rb')
                    except FileNotFoundError:
                        continue
                    nombre_entrada = _nombre_archivo_zip(indice, documento, usados)
                    with origen, zf.open(nombre_entrada, mode='w') as destino:
                        shutil.copyfileobj(origen, destino)
                    agregados += 1
        except Exception:
            archivo_zip.close()
            raise

        if agregados == 0:
            archivo_zip.close()
            respuesta = Response(
                {'detail': 'Los archivos adjuntos del expediente no están disponibles.'},
                status=status.HTTP_404_NOT_FOUND,
            )
            add_never_cache_headers(respuesta)
            return respuesta

        archivo_zip.seek(0)
        respuesta = FileResponse(
            archivo_zip,
            as_attachment=True,
            filename=f'{expediente.numero_expediente}_foliado.zip',
            content_type='application/zip',
        )
        respuesta['X-Content-Type-Options'] = 'nosniff'
        add_never_cache_headers(respuesta)
        return respuesta
