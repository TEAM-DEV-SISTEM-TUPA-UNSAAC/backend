from django.db.models import Avg, Count, Prefetch, Q
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .filters import filtrar_procedimientos, ordenar_procedimientos
from .models import Categoria, Procedimiento, Requisito, UnidadResponsable
from .pagination import StandardResultsSetPagination
from .serializers import (
    CategoriaConConteoSerializer,
    ProcedimientoDetailSerializer,
    ProcedimientoListSerializer,
    UnidadResponsableResumenSerializer,
)


CODIGOS_DESTACADOS = ('PA51000A49', 'PA51004007', 'PA5100A9C5')


def _procedimientos_con_resumen():
    return (
        Procedimiento.objects.filter(activo=True)
        .select_related('categoria', 'unidad_responsable')
        .annotate(n_requisitos=Count('requisitos', distinct=True))
    )


def _categorias_con_conteo():
    categorias = (
        Categoria.objects.annotate(
            count=Count('procedimientos', filter=Q(procedimientos__activo=True))
        )
        .filter(count__gt=0)
        .order_by('orden', 'nombre')
    )
    return CategoriaConConteoSerializer(categorias, many=True).data


def _grupos_portal(categorias):
    grupos = {}
    for categoria in categorias:
        slug = categoria['grupo_portal']
        grupo = grupos.setdefault(slug, {
            'slug': slug,
            'nombre': categoria['grupo_portal_label'],
            'count': 0,
            'categorias': [],
        })
        grupo['count'] += categoria['count']
        grupo['categorias'].append(categoria)
    return sorted(grupos.values(), key=lambda grupo: (-grupo['count'], grupo['slug']))


@api_view(['GET'])
@permission_classes([AllowAny])
def health_check(request):
    return Response(
        {
            'status': 'ok',
            'service': 'tupa-backend',
        },
        status=status.HTTP_200_OK,
    )


class ProcedimientoListView(generics.ListAPIView):
    serializer_class = ProcedimientoListSerializer
    pagination_class = StandardResultsSetPagination
    permission_classes = [AllowAny]

    def get_queryset(self):
        queryset = filtrar_procedimientos(_procedimientos_con_resumen(), self.request.query_params)
        return ordenar_procedimientos(queryset, self.request.query_params.get('ordering'))


class ProcedimientoDetailView(generics.RetrieveAPIView):
    serializer_class = ProcedimientoDetailSerializer
    permission_classes = [AllowAny]
    lookup_field = 'codigo'

    def get_queryset(self):
        return _procedimientos_con_resumen().prefetch_related(
            Prefetch('requisitos', queryset=Requisito.objects.order_by('orden')),
            'sedes_presentacion',
        )


@api_view(['GET'])
@permission_classes([AllowAny])
def catalogo_kpis(request):
    indicadores = Procedimiento.objects.filter(activo=True).aggregate(
        total_procedimientos=Count('pk'),
        canal_virtual_count=Count('pk', filter=Q(canal_virtual=True)),
        presencial_count=Count('pk', filter=Q(canal_virtual=False)),
        gratuitos_count=Count('pk', filter=Q(es_gratuito=True)),
        aprobacion_automatica_count=Count(
            'pk',
            filter=Q(silencio_administrativo=Procedimiento.SilencioAdministrativo.AUTOMATICA),
        ),
        servicios_exclusivos_count=Count('pk', filter=Q(tipo=Procedimiento.TipoTramite.PE)),
        plazo_promedio_dias=Avg('plazo_dias_habiles', default=0.0),
    )
    indicadores['plazo_promedio_dias'] = round(indicadores['plazo_promedio_dias'], 2)
    indicadores['total_requisitos'] = Requisito.objects.filter(procedimiento__activo=True).count()
    indicadores['categorias_principales'] = _grupos_portal(_categorias_con_conteo())

    destacados_por_codigo = _procedimientos_con_resumen().in_bulk(
        CODIGOS_DESTACADOS,
        field_name='codigo',
    )
    destacados = [
        destacados_por_codigo[codigo]
        for codigo in CODIGOS_DESTACADOS
        if codigo in destacados_por_codigo
    ]
    indicadores['procedimientos_frecuentes'] = ProcedimientoListSerializer(destacados, many=True).data
    return Response(indicadores)


@api_view(['GET'])
@permission_classes([AllowAny])
def catalogo_filtros(request):
    categorias = _categorias_con_conteo()
    unidades = UnidadResponsable.objects.filter(procedimientos__activo=True).distinct()
    return Response({
        'categorias': categorias,
        'grupos_portal': [
            {'slug': grupo['slug'], 'nombre': grupo['nombre'], 'count': grupo['count']}
            for grupo in _grupos_portal(categorias)
        ],
        'unidades_responsables': UnidadResponsableResumenSerializer(unidades, many=True).data,
    })
