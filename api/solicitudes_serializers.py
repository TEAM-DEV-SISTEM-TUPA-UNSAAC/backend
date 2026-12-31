from django.utils import timezone
from rest_framework import serializers
from rest_framework.reverse import reverse

from .business_days import contar_dias_habiles_transcurridos
from .models import DocumentoAdjunto, Expediente, Procedimiento, TrazabilidadExpediente
from .serializers import UnidadResponsableResumenSerializer


class ProcedimientoExpedienteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Procedimiento
        fields = ('codigo', 'denominacion')


class FiltrosMisSolicitudesSerializer(serializers.Serializer):
    grupo = serializers.ChoiceField(choices=('en_curso', 'historial'), required=False)
    estado = serializers.ChoiceField(choices=Expediente.EstadoExpediente.choices, required=False)


class ExpedienteResumenSerializer(serializers.ModelSerializer):
    procedimiento = ProcedimientoExpedienteSerializer(read_only=True)
    plazo_dias_habiles = serializers.IntegerField(source='procedimiento.plazo_dias_habiles')
    dias_transcurridos = serializers.SerializerMethodField()
    requiere_subsanacion = serializers.SerializerMethodField()
    resumen_observacion = serializers.SerializerMethodField()

    class Meta:
        model = Expediente
        fields = (
            'numero_expediente',
            'procedimiento',
            'estado',
            'fecha_ingreso',
            'fecha_limite_legal',
            'fecha_resolucion',
            'plazo_dias_habiles',
            'dias_transcurridos',
            'requiere_subsanacion',
            'fecha_limite_subsanacion',
            'resumen_observacion',
        )

    def get_dias_transcurridos(self, expediente):
        hasta = expediente.fecha_resolucion or self.context.get('hoy') or timezone.localdate()
        return contar_dias_habiles_transcurridos(
            expediente.fecha_ingreso, hasta, feriados=self.context.get('feriados'),
        )

    def get_requiere_subsanacion(self, expediente):
        return expediente.estado == Expediente.EstadoExpediente.OBSERVADO

    def get_resumen_observacion(self, expediente):
        if not self.get_requiere_subsanacion(expediente):
            return ''

        for documento in expediente.documentos.all():
            observacion = documento.observacion_evaluador.strip()
            if documento.estado_calificacion == DocumentoAdjunto.EstadoCalificacion.OBSERVADO and observacion:
                return observacion if len(observacion) <= 240 else f'{observacion[:239].rstrip()}…'
        return ''


class DocumentoExpedienteSerializer(serializers.ModelSerializer):
    url_descarga = serializers.SerializerMethodField()
    requisito_id = serializers.IntegerField(read_only=True, allow_null=True)
    rango_folios = serializers.CharField(read_only=True)

    class Meta:
        model = DocumentoAdjunto
        fields = (
            'id', 'requisito_id', 'tipo_adjunto', 'nombre_original', 'tamano_bytes',
            'folio_inicio', 'folio_fin', 'rango_folios', 'estado_calificacion',
            'observacion_evaluador', 'version', 'url_descarga',
        )

    def get_url_descarga(self, documento):
        if not documento.archivo:
            return None
        return reverse(
            'api:expediente-documento',
            kwargs={
                'numero_expediente': documento.expediente.numero_expediente,
                'documento_id': documento.pk,
            },
            request=self.context.get('request'),
        )


class TrazabilidadExpedienteSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrazabilidadExpediente
        fields = ('id', 'etapa', 'estado_resultante', 'titulo', 'descripcion', 'creado_en')


class ExpedienteDetalleSerializer(ExpedienteResumenSerializer):
    clave_seguridad = serializers.SerializerMethodField()
    unidad_actual = UnidadResponsableResumenSerializer(read_only=True, allow_null=True)
    etapa_actual = serializers.SerializerMethodField()
    documentos = DocumentoExpedienteSerializer(many=True, read_only=True)
    trazabilidad = TrazabilidadExpedienteSerializer(many=True, read_only=True)

    class Meta(ExpedienteResumenSerializer.Meta):
        fields = ExpedienteResumenSerializer.Meta.fields + (
            'clave_seguridad',
            'canal_ingreso',
            'dni_administrado',
            'nombre_administrado',
            'correo_administrado',
            'telefono_administrado',
            'carrera_destino',
            'monto_pagado',
            'numero_operacion_pago',
            'fecha_pago',
            'voucher_verificado',
            'observaciones_solicitante',
            'aclaracion_ciudadano',
            'unidad_actual',
            'total_folios',
            'etapa_actual',
            'documentos',
            'trazabilidad',
        )

    def get_clave_seguridad(self, expediente):
        request = self.context.get('request')
        return expediente.clave_seguridad if request and request.user.is_authenticated else None

    def get_etapa_actual(self, expediente):
        eventos = list(expediente.trazabilidad.all())
        return expediente.etapa_segun_trazabilidad(eventos[-1] if eventos else None)


class SubsanacionSerializer(serializers.Serializer):
    aclaracion_ciudadano = serializers.CharField(required=False, allow_blank=True, default='')


def normalizar_credencial_expediente(valor):
    return ''.join(valor.split()).upper()


class ConsultaRapidaCredencialesSerializer(serializers.Serializer):
    numero_expediente = serializers.CharField(max_length=100)
    clave_seguridad = serializers.CharField(max_length=100)

    def validate(self, attrs):
        valores = {campo: normalizar_credencial_expediente(valor) for campo, valor in attrs.items()}
        if len(valores['numero_expediente']) > 25 or len(valores['clave_seguridad']) > 20:
            raise serializers.ValidationError('Las credenciales superan la longitud admitida.')
        return valores


class DocumentoFoliadoSerializer(DocumentoExpedienteSerializer):
    class Meta(DocumentoExpedienteSerializer.Meta):
        fields = (
            'id', 'requisito_id', 'tipo_adjunto', 'nombre_original', 'tamano_bytes',
            'folio_inicio', 'folio_fin', 'rango_folios', 'estado_calificacion', 'url_descarga',
        )


class ConsultaRapidaSeguimientoSerializer(ExpedienteDetalleSerializer):
    documentos = DocumentoFoliadoSerializer(many=True, read_only=True)
    timeline = serializers.SerializerMethodField()

    class Meta(ExpedienteDetalleSerializer.Meta):
        fields = (
            'numero_expediente', 'procedimiento', 'estado', 'fecha_ingreso', 'fecha_resolucion',
            'plazo_dias_habiles', 'dias_transcurridos', 'fecha_limite_legal', 'unidad_actual',
            'etapa_actual', 'total_folios', 'documentos', 'timeline',
        )

    def get_timeline(self, expediente):
        etapas = (
            'Registro y Recepción Digital',
            'Revisión Documental y Foliación',
            'Evaluación de Idoneidad',
            'Emisión de Dictamen o Resolución',
            'Notificación y Resultados',
        )
        actual = self.get_etapa_actual(expediente)
        resuelto = expediente.estado in (Expediente.EstadoExpediente.APROBADO, Expediente.EstadoExpediente.RECHAZADO)
        fechas = {1: expediente.fecha_ingreso, 5: expediente.fecha_resolucion}
        fechas.update({evento.etapa: evento.creado_en for evento in expediente.trazabilidad.all()})
        fecha_iso = serializers.DateTimeField()
        resultado = []
        for etapa, titulo in enumerate(etapas, start=1):
            if etapa < actual or resuelto:
                estado = 'COMPLETADA'
            elif etapa == actual:
                estado = 'ACTUAL'
            else:
                estado = 'PENDIENTE'
            resultado.append({
                'etapa': etapa,
                'titulo': titulo,
                'estado': estado,
                'fecha': fecha_iso.to_representation(fechas.get(etapa)) if etapa <= actual else None,
            })
        return resultado
