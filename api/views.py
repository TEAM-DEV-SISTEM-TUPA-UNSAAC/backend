from django.db.models import Count
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .filters import filtrar_procedimientos, ordenar_procedimientos
from .models import Procedimiento
from .pagination import StandardResultsSetPagination
from .serializers import ProcedimientoListSerializer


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
        queryset = (
            Procedimiento.objects.filter(activo=True)
            .select_related('categoria', 'unidad_responsable')
            .annotate(n_requisitos=Count('requisitos', distinct=True))
        )
        queryset = filtrar_procedimientos(queryset, self.request.query_params)
        return ordenar_procedimientos(queryset, self.request.query_params.get('ordering'))
