import re
from decimal import Decimal
from uuid import uuid4

from django.utils import timezone
from rest_framework import serializers
from rest_framework.reverse import reverse

from .business_days import contar_dias_habiles_transcurridos
from .models import DocumentoAdjunto, Expediente, Procedimiento, TrazabilidadExpediente
from .permissions import obtener_perfil
from .serializers import UnidadResponsableResumenSerializer
from .solicitudes_archivos import guardar_adjuntos_atomicamente, validar_archivo_solicitud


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
            'dictamen_tecnico',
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


class SolicitudVirtualSerializer(serializers.ModelSerializer):
    procedimiento_codigo = serializers.CharField(max_length=20, write_only=True)
    telefono_administrado = serializers.RegexField(
        regex=r'\A[0-9]{9}\Z', error_messages={'invalid': 'Ingresa los 9 dígitos de tu celular.'},
    )
    declaracion_jurada_aceptada = serializers.BooleanField(required=True)

    class Meta:
        model = Expediente
        fields = (
            'procedimiento_codigo', 'dni_administrado', 'nombre_administrado', 'correo_administrado',
            'telefono_administrado', 'carrera_destino', 'observaciones_solicitante',
            'declaracion_jurada_aceptada', 'firma_simulada_en', 'numero_operacion_pago', 'fecha_pago',
        )
        extra_kwargs = {
            'dni_administrado': {'required': False},
            'nombre_administrado': {'required': False},
            'correo_administrado': {'required': True, 'allow_blank': False},
        }

    def validate_declaracion_jurada_aceptada(self, aceptada):
        if not aceptada:
            raise serializers.ValidationError('Debes aceptar la declaración jurada.')
        return aceptada

    def validate(self, attrs):
        codigo = attrs.pop('procedimiento_codigo').upper()
        procedimiento = Procedimiento.objects.filter(codigo=codigo, activo=True).first()
        if procedimiento is None:
            raise serializers.ValidationError({'procedimiento_codigo': 'El trámite no existe o está inactivo.'})
        if not procedimiento.canal_virtual:
            raise serializers.ValidationError({'procedimiento_codigo': 'El trámite requiere atención presencial.'})

        usuario = self.context['request'].user
        perfil = obtener_perfil(usuario)
        dni = attrs.get('dni_administrado')
        if perfil:
            if dni and dni != perfil.numero_documento:
                raise serializers.ValidationError({'dni_administrado': 'El documento debe coincidir con tu perfil.'})
            dni = perfil.numero_documento
        elif not dni or not re.fullmatch(r'[0-9]{8}', dni):
            raise serializers.ValidationError({'dni_administrado': 'Ingresa un DNI de 8 dígitos.'})

        nombre = usuario.get_full_name().strip() or attrs.get('nombre_administrado')
        if not nombre:
            raise serializers.ValidationError({'nombre_administrado': 'Ingresa el nombre del solicitante.'})
        if len(nombre) > self.fields['nombre_administrado'].max_length:
            raise serializers.ValidationError({'nombre_administrado': 'El nombre registrado es demasiado largo.'})
        attrs.update(
            procedimiento=procedimiento, solicitante=usuario,
            dni_administrado=dni, nombre_administrado=nombre,
        )

        if procedimiento.es_gratuito:
            if attrs.get('numero_operacion_pago') or attrs.get('fecha_pago'):
                raise serializers.ValidationError({'voucher': 'El trámite gratuito no requiere comprobante de pago.'})
        else:
            errores = {}
            if not attrs.get('numero_operacion_pago'):
                errores['numero_operacion_pago'] = 'Ingresa el número de operación del pago.'
            if not attrs.get('fecha_pago'):
                errores['fecha_pago'] = 'Ingresa la fecha del pago.'
            if errores:
                raise serializers.ValidationError(errores)

        attrs['adjuntos'] = self._validar_adjuntos(procedimiento)
        return attrs

    def _validar_adjuntos(self, procedimiento):
        request = self.context['request']
        requisitos = {f'requisito_{item.pk}': item for item in procedimiento.requisitos.order_by('orden')}
        archivos = list(requisitos.items())
        if not procedimiento.es_gratuito:
            archivos.append(('voucher', None))
        permitidos = {campo for campo, _ in archivos}
        enviados = set(request.FILES) | {
            campo for campo in request.data if campo.startswith('requisito_') or campo == 'voucher'
        }
        if enviados - permitidos:
            raise serializers.ValidationError({
                campo: 'Este archivo no corresponde al trámite.' for campo in sorted(enviados - permitidos)
            })

        adjuntos = []
        for campo, requisito in archivos:
            valores = request.FILES.getlist(campo)
            if campo not in enviados:
                if requisito is None or requisito.es_obligatorio:
                    raise serializers.ValidationError({campo: 'Adjunta el archivo requerido.'})
                continue
            if len(valores) != 1 or len(request.data.getlist(campo)) != 1:
                raise serializers.ValidationError({campo: 'Envía un solo archivo por campo.'})

            archivo = valores[0]
            extension, folios = validar_archivo_solicitud(campo, archivo, requisito)
            adjuntos.append((requisito, archivo, extension, folios))
        return adjuntos

    def create(self, validated_data):
        adjuntos = validated_data.pop('adjuntos')
        procedimiento = validated_data['procedimiento']
        estado = Expediente.EstadoExpediente
        tipo = DocumentoAdjunto.TipoAdjunto

        with guardar_adjuntos_atomicamente() as archivos_guardados:
            expediente = Expediente.objects.create(
                **validated_data,
                canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
                estado=estado.EN_CALIFICACION,
                monto_pagado=Decimal('0.00') if procedimiento.es_gratuito else procedimiento.monto_principal,
                total_folios=sum(folios for _, _, _, folios in adjuntos),
            )
            inicio = 1
            for requisito, archivo, extension, folios in adjuntos:
                documento = DocumentoAdjunto(
                    expediente=expediente,
                    requisito=requisito,
                    tipo_adjunto=tipo.REQUISITO if requisito else tipo.VOUCHER,
                    nombre_original=archivo.name,
                    tamano_bytes=archivo.size,
                    folio_inicio=inicio,
                    folio_fin=inicio + folios - 1,
                )
                documento.archivo.save(f'{uuid4().hex}{extension}', archivo, save=False)
                archivos_guardados.append((documento.archivo.storage, documento.archivo.name))
                documento.save()
                inicio += folios

            TrazabilidadExpediente.objects.create(
                expediente=expediente, etapa=1, estado_resultante=estado.REGISTRADO,
                titulo='Registro y Recepción Digital', descripcion='Solicitud virtual recibida.',
                usuario=expediente.solicitante,
            )
            TrazabilidadExpediente.objects.create(
                expediente=expediente, etapa=2, estado_resultante=expediente.estado,
                titulo='En Calificación', descripcion='Expediente derivado a la unidad responsable.',
            )
        return expediente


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
