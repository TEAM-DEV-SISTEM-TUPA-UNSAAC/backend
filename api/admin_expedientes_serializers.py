from decimal import Decimal
import re
from uuid import uuid4

from pypdf import PdfReader
from pypdf.errors import PyPdfError
from rest_framework import serializers

from .admin_alertas import evaluar_plazo_expediente
from .models import (
    DocumentoAdjunto,
    Expediente,
    PerfilUsuario,
    Procedimiento,
    Sede,
    TrazabilidadExpediente,
)
from .serializers import SedePresentacionSerializer, UnidadResponsableResumenSerializer
from .solicitudes_archivos import _validar_formato, guardar_adjuntos_atomicamente


class ProcedimientoAdminResumenSerializer(serializers.ModelSerializer):
    silencio_administrativo_label = serializers.CharField(
        source='get_silencio_administrativo_display',
        read_only=True,
    )
    modalidad_label = serializers.CharField(source='get_modalidad_display', read_only=True)

    class Meta:
        model = Procedimiento
        fields = (
            'codigo',
            'denominacion',
            'tipo',
            'plazo_dias_habiles',
            'silencio_administrativo',
            'silencio_administrativo_label',
            'modalidad',
            'modalidad_label',
        )


class FiltrosAdminExpedientesSerializer(serializers.Serializer):
    q = serializers.CharField(required=False, allow_blank=True, max_length=150)
    estado = serializers.ChoiceField(choices=Expediente.EstadoExpediente.choices, required=False)
    unidad = serializers.IntegerField(required=False, min_value=1)
    procedimiento = serializers.CharField(required=False, allow_blank=True, max_length=30)
    canal = serializers.CharField(required=False, allow_blank=True, max_length=20)
    fecha_desde = serializers.DateField(required=False)
    fecha_hasta = serializers.DateField(required=False)
    solo_criticos = serializers.BooleanField(required=False, default=False)

    def validate_canal(self, value):
        limpio = value.strip().upper()
        if not limpio:
            return ''
        validos = {choice[0] for choice in Expediente.CanalIngreso.choices}
        if limpio not in validos:
            raise serializers.ValidationError('Canal inválido. Usa VIRTUAL o PRESENCIAL.')
        return limpio

    def validate(self, attrs):
        desde = attrs.get('fecha_desde')
        hasta = attrs.get('fecha_hasta')
        if desde and hasta and desde > hasta:
            raise serializers.ValidationError(
                {'fecha_hasta': 'La fecha final no puede ser anterior a la fecha inicial.'}
            )
        return attrs


class ExpedienteAdminListSerializer(serializers.ModelSerializer):
    procedimiento = ProcedimientoAdminResumenSerializer(read_only=True)
    unidad_actual = UnidadResponsableResumenSerializer(read_only=True, allow_null=True)
    sede_recepcion = SedePresentacionSerializer(read_only=True, allow_null=True)
    estado_label = serializers.CharField(source='get_estado_display', read_only=True)
    plazo_dias_habiles = serializers.SerializerMethodField()
    dias_transcurridos = serializers.SerializerMethodField()
    dias_restantes = serializers.SerializerMethodField()
    porcentaje_plazo = serializers.SerializerMethodField()
    es_alerta_critica = serializers.SerializerMethodField()
    nivel_urgencia = serializers.SerializerMethodField()
    motivo_alerta = serializers.SerializerMethodField()
    requiere_subsanacion = serializers.SerializerMethodField()

    class Meta:
        model = Expediente
        fields = (
            'numero_expediente',
            'procedimiento',
            'canal_ingreso',
            'sede_recepcion',
            'dni_administrado',
            'nombre_administrado',
            'correo_administrado',
            'telefono_administrado',
            'unidad_actual',
            'estado',
            'estado_label',
            'fecha_ingreso',
            'fecha_limite_legal',
            'fecha_limite_subsanacion',
            'fecha_resolucion',
            'total_folios',
            'monto_pagado',
            'plazo_dias_habiles',
            'dias_transcurridos',
            'dias_restantes',
            'porcentaje_plazo',
            'es_alerta_critica',
            'nivel_urgencia',
            'motivo_alerta',
            'requiere_subsanacion',
        )

    def _evaluacion(self, expediente):
        cache = self.context.setdefault('_evaluaciones_plazo', {})
        if expediente.pk not in cache:
            cache[expediente.pk] = evaluar_plazo_expediente(
                expediente,
                hoy=self.context.get('hoy'),
                feriados=self.context.get('feriados'),
            )
        return cache[expediente.pk]

    def get_plazo_dias_habiles(self, expediente):
        return self._evaluacion(expediente)['plazo_dias_habiles']

    def get_dias_transcurridos(self, expediente):
        return self._evaluacion(expediente)['dias_transcurridos']

    def get_dias_restantes(self, expediente):
        return self._evaluacion(expediente)['dias_restantes']

    def get_porcentaje_plazo(self, expediente):
        return self._evaluacion(expediente)['porcentaje_plazo']

    def get_es_alerta_critica(self, expediente):
        return self._evaluacion(expediente)['es_alerta_critica']

    def get_nivel_urgencia(self, expediente):
        return self._evaluacion(expediente)['nivel_urgencia']

    def get_motivo_alerta(self, expediente):
        return self._evaluacion(expediente)['motivo_alerta']

    def get_requiere_subsanacion(self, expediente):
        return expediente.estado == Expediente.EstadoExpediente.OBSERVADO


def validar_pdf_presencial(archivo):
    extension = _validar_formato(
        'archivo_digitalizado',
        archivo,
        permite_imagen=False,
        limite_mb=25,
        mime_generico=True,
    )
    try:
        with PdfReader(archivo, strict=True) as lector:
            paginas = 0 if lector.is_encrypted else len(lector.pages)
    except (
        PyPdfError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        RecursionError,
        SyntaxError,
    ) as exc:
        raise serializers.ValidationError(
            {'archivo_digitalizado': 'El PDF digitalizado está dañado o no se puede leer.'}
        ) from exc
    finally:
        archivo.seek(0)

    if not paginas:
        raise serializers.ValidationError(
            {'archivo_digitalizado': 'Adjunta un PDF con al menos una página y sin contraseña.'}
        )
    return extension, paginas


class RegistroPresencialSerializer(serializers.Serializer):
    procedimiento_codigo = serializers.CharField(max_length=20)
    dni_administrado = serializers.CharField(max_length=20)
    nombre_administrado = serializers.CharField(max_length=200)
    correo_administrado = serializers.EmailField(required=False, allow_blank=True, default='')
    telefono_administrado = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
        default='',
    )
    carrera_destino = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        default='',
    )
    sede_recepcion_id = serializers.PrimaryKeyRelatedField(
        queryset=Sede.objects.all(),
        source='sede_recepcion',
    )
    total_folios = serializers.IntegerField(min_value=1, max_value=9999)
    numero_operacion_pago = serializers.CharField(
        max_length=60,
        required=False,
        allow_blank=True,
        default='',
    )
    fecha_pago = serializers.DateField(required=False, allow_null=True, default=None)
    monto_pagado = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.00'),
        required=False,
    )
    observaciones_solicitante = serializers.CharField(
        required=False,
        allow_blank=True,
        default='',
    )

    def validate_procedimiento_codigo(self, value):
        codigo = value.strip().upper()
        procedimiento = (
            Procedimiento.objects.select_related('unidad_responsable')
            .filter(codigo=codigo, activo=True)
            .first()
        )
        if procedimiento is None:
            raise serializers.ValidationError('El procedimiento TUPA no existe o está inactivo.')
        return procedimiento

    def validate_dni_administrado(self, value):
        limpio = value.strip().upper()
        if not re.fullmatch(r'[A-Z0-9-]{6,20}', limpio):
            raise serializers.ValidationError(
                'Ingresa un documento de identidad válido (DNI de 8 dígitos o CE/Pasaporte).'
            )
        return limpio

    def validate_nombre_administrado(self, value):
        limpio = value.strip()
        if not limpio:
            raise serializers.ValidationError('Ingresa el nombre completo del administrado.')
        return limpio

    def validate_telefono_administrado(self, value):
        limpio = value.strip()
        if not limpio:
            return ''
        if not re.fullmatch(r'[0-9+\-\s]{6,20}', limpio):
            raise serializers.ValidationError('Ingresa un teléfono de contacto válido.')
        return limpio

    def validate(self, attrs):
        request = self.context['request']
        archivo_info = None

        if 'archivo_digitalizado' in request.FILES or 'archivo_digitalizado' in request.data:
            archivos = request.FILES.getlist('archivo_digitalizado')
            valores_data = (
                request.data.getlist('archivo_digitalizado')
                if hasattr(request.data, 'getlist')
                else [request.data.get('archivo_digitalizado')]
            )
            if not archivos:
                no_vacios = [v for v in valores_data if v not in ('', None)]
                if no_vacios:
                    raise serializers.ValidationError(
                        {'archivo_digitalizado': 'Envía un archivo PDF válido.'}
                    )
            else:
                if len(archivos) != 1 or len(valores_data) != 1:
                    raise serializers.ValidationError(
                        {'archivo_digitalizado': 'Envía un solo archivo PDF digitalizado.'}
                    )
                archivo = archivos[0]
                extension, paginas = validar_pdf_presencial(archivo)
                archivo_info = (archivo, extension, paginas)

        attrs['procedimiento'] = attrs.pop('procedimiento_codigo')
        attrs['archivo_info'] = archivo_info
        return attrs

    def create(self, validated_data):
        procedimiento = validated_data.pop('procedimiento')
        sede = validated_data.pop('sede_recepcion')
        archivo_info = validated_data.pop('archivo_info')
        total_folios = validated_data.pop('total_folios')
        monto_pagado = validated_data.pop('monto_pagado', None)
        operador = self.context['request'].user

        if monto_pagado is None:
            monto_pagado = (
                Decimal('0.00') if procedimiento.es_gratuito else procedimiento.monto_principal
            )

        perfil = (
            PerfilUsuario.objects.select_related('user')
            .filter(numero_documento=validated_data['dni_administrado'])
            .first()
        )
        solicitante = perfil.user if perfil else None
        estado = Expediente.EstadoExpediente

        folios_finales = max(total_folios, archivo_info[2]) if archivo_info is not None else total_folios

        with guardar_adjuntos_atomicamente() as archivos_guardados:
            expediente = Expediente.objects.create(
                procedimiento=procedimiento,
                solicitante=solicitante,
                canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
                sede_recepcion=sede,
                dni_administrado=validated_data['dni_administrado'],
                nombre_administrado=validated_data['nombre_administrado'],
                correo_administrado=validated_data['correo_administrado'].strip().lower(),
                telefono_administrado=validated_data['telefono_administrado'],
                carrera_destino=validated_data['carrera_destino'].strip(),
                monto_pagado=monto_pagado,
                numero_operacion_pago=validated_data['numero_operacion_pago'].strip(),
                fecha_pago=validated_data['fecha_pago'],
                voucher_verificado=bool(validated_data['numero_operacion_pago'].strip()),
                observaciones_solicitante=validated_data['observaciones_solicitante'].strip(),
                declaracion_jurada_aceptada=True,
                estado=estado.EN_CALIFICACION,
                total_folios=folios_finales,
                unidad_actual=procedimiento.unidad_responsable,
                asignado_a=operador,
            )

            if archivo_info is not None:
                archivo, extension, paginas = archivo_info
                documento = DocumentoAdjunto(
                    expediente=expediente,
                    requisito=None,
                    tipo_adjunto=DocumentoAdjunto.TipoAdjunto.ANEXO,
                    nombre_original=archivo.name,
                    tamano_bytes=archivo.size,
                    folio_inicio=1,
                    folio_fin=paginas,
                )
                documento.archivo.save(f'{uuid4().hex}{extension}', archivo, save=False)
                archivos_guardados.append((documento.archivo.storage, documento.archivo.name))
                documento.save()

            TrazabilidadExpediente.objects.create(
                expediente=expediente,
                etapa=1,
                estado_resultante=estado.REGISTRADO,
                titulo='Registro y Recepción Presencial',
                descripcion=(
                    f'Recepcionado en ventanilla ({sede.nombre}) con {folios_finales} '
                    f'{"folio" if folios_finales == 1 else "folios"}.'
                ),
                usuario=operador,
            )
            TrazabilidadExpediente.objects.create(
                expediente=expediente,
                etapa=2,
                estado_resultante=estado.EN_CALIFICACION,
                titulo='En Calificación',
                descripcion=f'Expediente derivado a {procedimiento.unidad_responsable.nombre}.',
                usuario=operador,
            )

        return expediente
