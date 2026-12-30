from rest_framework import serializers

from .models import Categoria, Procedimiento, UnidadResponsable


class CategoriaResumenSerializer(serializers.ModelSerializer):
    grupo_portal_label = serializers.CharField(source='get_grupo_portal_display', read_only=True)

    class Meta:
        model = Categoria
        fields = ('id', 'nombre', 'slug', 'grupo_portal', 'grupo_portal_label')


class UnidadResponsableResumenSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnidadResponsable
        fields = ('id', 'nombre', 'sigla')


class ProcedimientoListSerializer(serializers.ModelSerializer):
    tipo_label = serializers.CharField(source='get_tipo_display', read_only=True)
    modalidad_label = serializers.CharField(source='get_modalidad_display', read_only=True)
    silencio_administrativo_label = serializers.CharField(
        source='get_silencio_administrativo_display',
        read_only=True,
    )
    categoria = CategoriaResumenSerializer(read_only=True)
    unidad_responsable = UnidadResponsableResumenSerializer(read_only=True)
    monto_principal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
    )
    n_requisitos = serializers.IntegerField(read_only=True)

    class Meta:
        model = Procedimiento
        fields = (
            'id',
            'codigo',
            'tipo',
            'tipo_label',
            'denominacion',
            'categoria',
            'unidad_responsable',
            'monto_principal',
            'es_gratuito',
            'plazo_dias_habiles',
            'canal_virtual',
            'portal_tramite',
            'modalidad',
            'modalidad_label',
            'silencio_administrativo',
            'silencio_administrativo_label',
            'n_requisitos',
        )
