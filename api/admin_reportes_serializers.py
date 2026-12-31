from rest_framework import serializers

from .models import Expediente, TrazabilidadExpediente
from .permissions import obtener_perfil


class FiltrosAdminReportesSerializer(serializers.Serializer):
    fecha_desde = serializers.DateField(required=False)
    fecha_hasta = serializers.DateField(required=False)
    unidad = serializers.IntegerField(required=False, min_value=1)

    def validate(self, attrs):
        desde = attrs.get('fecha_desde')
        hasta = attrs.get('fecha_hasta')
        if desde and hasta and desde > hasta:
            raise serializers.ValidationError(
                {'fecha_hasta': 'La fecha final no puede ser anterior a la fecha inicial.'}
            )
        return attrs


class FiltrosAdminExportarCsvSerializer(FiltrosAdminReportesSerializer):
    estado = serializers.ChoiceField(choices=Expediente.EstadoExpediente.choices, required=False)
    canal = serializers.CharField(required=False, allow_blank=True, max_length=20)

    def validate_canal(self, value):
        limpio = value.strip().upper()
        if not limpio:
            return ''
        validos = {choice[0] for choice in Expediente.CanalIngreso.choices}
        if limpio not in validos:
            raise serializers.ValidationError('Canal inválido. Usa VIRTUAL o PRESENCIAL.')
        return limpio


class FiltrosAdminAuditoriaSerializer(serializers.Serializer):
    q = serializers.CharField(required=False, allow_blank=True, max_length=150)
    numero_expediente = serializers.CharField(required=False, allow_blank=True, max_length=30)
    estado_resultante = serializers.ChoiceField(
        choices=Expediente.EstadoExpediente.choices,
        required=False,
    )
    unidad = serializers.IntegerField(required=False, min_value=1)
    fecha_desde = serializers.DateField(required=False)
    fecha_hasta = serializers.DateField(required=False)

    def validate(self, attrs):
        desde = attrs.get('fecha_desde')
        hasta = attrs.get('fecha_hasta')
        if desde and hasta and desde > hasta:
            raise serializers.ValidationError(
                {'fecha_hasta': 'La fecha final no puede ser anterior a la fecha inicial.'}
            )
        return attrs


class AuditoriaEventoSerializer(serializers.ModelSerializer):
    expediente_numero = serializers.CharField(
        source='expediente.numero_expediente',
        read_only=True,
    )
    procedimiento_codigo = serializers.CharField(
        source='expediente.procedimiento.codigo',
        read_only=True,
    )
    procedimiento_denominacion = serializers.CharField(
        source='expediente.procedimiento.denominacion',
        read_only=True,
    )
    unidad_nombre = serializers.SerializerMethodField()
    unidad_sigla = serializers.SerializerMethodField()
    estado_resultante_label = serializers.CharField(
        source='get_estado_resultante_display',
        read_only=True,
    )
    operador_nombre = serializers.SerializerMethodField()
    operador_rol = serializers.SerializerMethodField()
    operador = serializers.SerializerMethodField()

    class Meta:
        model = TrazabilidadExpediente
        fields = (
            'id',
            'expediente_numero',
            'procedimiento_codigo',
            'procedimiento_denominacion',
            'unidad_nombre',
            'unidad_sigla',
            'etapa',
            'estado_resultante',
            'estado_resultante_label',
            'titulo',
            'descripcion',
            'operador_nombre',
            'operador_rol',
            'operador',
            'creado_en',
        )

    def _unidad_evento(self, evento):
        return evento.expediente.unidad_actual or evento.expediente.procedimiento.unidad_responsable

    def get_unidad_nombre(self, evento):
        unidad = self._unidad_evento(evento)
        return unidad.nombre if unidad else ''

    def get_unidad_sigla(self, evento):
        unidad = self._unidad_evento(evento)
        return unidad.sigla if unidad else ''

    def _info_operador(self, evento):
        usuario = evento.usuario
        if usuario is None:
            return None

        perfil = obtener_perfil(usuario)
        if perfil is not None:
            nombre_completo = perfil.nombre_completo
            rol = perfil.rol
            rol_label = perfil.get_rol_display()
        else:
            nombre_completo = usuario.get_full_name().strip() or usuario.username
            rol = 'ADMIN' if usuario.is_superuser else 'PERSONAL'
            rol_label = 'Administrador del Sistema' if usuario.is_superuser else 'Personal'

        return {
            'id': usuario.pk,
            'username': usuario.username,
            'nombre_completo': nombre_completo,
            'rol': rol,
            'rol_label': rol_label,
        }

    def get_operador_nombre(self, evento):
        info = self._info_operador(evento)
        return info['nombre_completo'] if info else 'Sistema TUPA'

    def get_operador_rol(self, evento):
        info = self._info_operador(evento)
        return info['rol'] if info else 'SISTEMA'

    def get_operador(self, evento):
        return self._info_operador(evento)
