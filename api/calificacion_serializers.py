from rest_framework import serializers

from .models import DocumentoAdjunto

ESTADOS_CON_OBSERVACION = (
    DocumentoAdjunto.EstadoCalificacion.OBSERVADO,
    DocumentoAdjunto.EstadoCalificacion.NO_CUMPLE,
)


class CalificarDocumentoSerializer(serializers.Serializer):
    estado_calificacion = serializers.ChoiceField(
        choices=DocumentoAdjunto.EstadoCalificacion.choices,
    )
    observacion_evaluador = serializers.CharField(
        required=False,
        allow_blank=True,
        default='',
        trim_whitespace=True,
    )

    def validate(self, attrs):
        estado = attrs['estado_calificacion']
        observacion = attrs.get('observacion_evaluador', '').strip()

        if estado in ESTADOS_CON_OBSERVACION:
            if not observacion:
                raise serializers.ValidationError(
                    {
                        'observacion_evaluador': (
                            'La observación del evaluador es obligatoria cuando el '
                            'documento es observado o no cumple.'
                        )
                    }
                )
            attrs['observacion_evaluador'] = observacion
        elif estado == DocumentoAdjunto.EstadoCalificacion.CONFORME:
            attrs['observacion_evaluador'] = ''
        else:
            attrs['observacion_evaluador'] = observacion

        return attrs


class DictamenExpedienteSerializer(serializers.Serializer):
    ACCION_APROBAR = 'APROBAR'
    ACCION_OBSERVAR = 'OBSERVAR'
    ACCION_RECHAZAR = 'RECHAZAR'
    ACCIONES = (
        (ACCION_APROBAR, 'Aprobar'),
        (ACCION_OBSERVAR, 'Observar'),
        (ACCION_RECHAZAR, 'Rechazar'),
    )

    accion = serializers.CharField()
    comentario = serializers.CharField(
        required=False,
        allow_blank=True,
        default='',
        trim_whitespace=True,
    )

    def validate_accion(self, value: str) -> str:
        normalizada = value.strip().upper()
        validas = {codigo for codigo, _ in self.ACCIONES}
        if normalizada not in validas:
            raise serializers.ValidationError(
                'Acción inválida. Valores permitidos: APROBAR, OBSERVAR o RECHAZAR.'
            )
        return normalizada

    def validate(self, attrs):
        comentario = attrs.get('comentario', '').strip()
        attrs['comentario'] = comentario
        if attrs['accion'] == self.ACCION_RECHAZAR and not comentario:
            raise serializers.ValidationError(
                {
                    'comentario': (
                        'El comentario sustentatorio es obligatorio para rechazar '
                        'un expediente.'
                    )
                }
            )
        return attrs
