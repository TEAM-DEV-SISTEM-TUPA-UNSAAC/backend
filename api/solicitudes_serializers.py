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
