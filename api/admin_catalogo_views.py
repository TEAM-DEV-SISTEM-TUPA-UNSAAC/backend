from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils.cache import add_never_cache_headers
from rest_framework import generics, status
from rest_framework.response import Response

from .admin_catalogo_serializers import (
    AdminProcedimientoDetailSerializer,
    AdminProcedimientoListSerializer,
    AdminProcedimientoWriteSerializer,
    AdminRequisitoSerializer,
)
from .filters import filtrar_procedimientos, ordenar_procedimientos
from .models import Procedimiento, Requisito
from .pagination import StandardResultsSetPagination
from .permissions import IsAdminTupaOrPersonalReadOnly


def _admin_procedimientos_queryset():
    return (
        Procedimiento.objects.select_related('categoria', 'unidad_responsable')
        .annotate(n_requisitos=Count('requisitos', distinct=True))
    )


def _admin_procedimiento_detail_queryset():
    return _admin_procedimientos_queryset().prefetch_related(
        Prefetch('requisitos', queryset=Requisito.objects.order_by('orden')),
        'sedes_presentacion',
    )


def _obtener_procedimiento_por_codigo(codigo: str) -> Procedimiento:
    return get_object_or_404(
        _admin_procedimiento_detail_queryset(),
        codigo__iexact=(codigo or '').strip(),
    )


def _calcular_kpis_normativos() -> dict[str, int]:
    resumen = Procedimiento.objects.aggregate(
        total_count=Count('pk'),
        activos_count=Count('pk', filter=Q(activo=True)),
        canal_virtual_count=Count('pk', filter=Q(canal_virtual=True)),
        presenciales_count=Count('pk', filter=Q(canal_virtual=False)),
        gratuitos_count=Count('pk', filter=Q(es_gratuito=True)),
        en_borrador_count=Count('pk', filter=Q(activo=False)),
    )
    return {
        'total': resumen['total_count'],
        'activos': resumen['activos_count'],
        'canal_virtual': resumen['canal_virtual_count'],
        'presenciales': resumen['presenciales_count'],
        'gratuitos': resumen['gratuitos_count'],
        'en_borrador': resumen['en_borrador_count'],
    }


class AdminProcedimientoListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAdminTupaOrPersonalReadOnly]
    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return AdminProcedimientoWriteSerializer
        return AdminProcedimientoListSerializer

    def get_queryset(self):
        queryset = filtrar_procedimientos(
            _admin_procedimientos_queryset(),
            self.request.query_params,
            permitir_filtro_activo=True,
        )
        return ordenar_procedimientos(queryset, self.request.query_params.get('ordering'))

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        pagina = self.paginate_queryset(queryset)
        serializer = self.get_serializer(pagina, many=True)
        respuesta = self.get_paginated_response(serializer.data)
        respuesta.data['kpis'] = _calcular_kpis_normativos()
        add_never_cache_headers(respuesta)
        return respuesta

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        procedimiento = serializer.save()
        detalle = _admin_procedimiento_detail_queryset().get(pk=procedimiento.pk)
        respuesta = Response(
            AdminProcedimientoDetailSerializer(detalle, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )
        add_never_cache_headers(respuesta)
        return respuesta


class AdminProcedimientoDetailView(generics.GenericAPIView):
    permission_classes = [IsAdminTupaOrPersonalReadOnly]

    def get_serializer_class(self):
        if self.request.method == 'PATCH':
            return AdminProcedimientoWriteSerializer
        return AdminProcedimientoDetailSerializer

    def get_object(self):
        return _obtener_procedimiento_por_codigo(self.kwargs['codigo'])

    def get(self, request, *args, **kwargs):
        procedimiento = self.get_object()
        respuesta = Response(
            AdminProcedimientoDetailSerializer(
                procedimiento,
                context=self.get_serializer_context(),
            ).data
        )
        add_never_cache_headers(respuesta)
        return respuesta

    def patch(self, request, *args, **kwargs):
        procedimiento = self.get_object()
        serializer = AdminProcedimientoWriteSerializer(
            procedimiento,
            data=request.data,
            partial=True,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        actualizado = serializer.save()
        detalle = _admin_procedimiento_detail_queryset().get(pk=actualizado.pk)
        respuesta = Response(
            AdminProcedimientoDetailSerializer(detalle, context=self.get_serializer_context()).data
        )
        add_never_cache_headers(respuesta)
        return respuesta


class AdminProcedimientoRequisitosView(generics.GenericAPIView):
    permission_classes = [IsAdminTupaOrPersonalReadOnly]
    serializer_class = AdminRequisitoSerializer

    def _obtener_procedimiento(self) -> Procedimiento:
        return get_object_or_404(
            Procedimiento,
            codigo__iexact=(self.kwargs['codigo'] or '').strip(),
        )

    def get(self, request, *args, **kwargs):
        procedimiento = self._obtener_procedimiento()
        requisitos = procedimiento.requisitos.select_related('procedimiento').order_by('orden')
        respuesta = Response(AdminRequisitoSerializer(requisitos, many=True).data)
        add_never_cache_headers(respuesta)
        return respuesta

    def post(self, request, *args, **kwargs):
        procedimiento = self._obtener_procedimiento()
        contexto = {**self.get_serializer_context(), 'procedimiento': procedimiento}
        serializer = AdminRequisitoSerializer(data=request.data, context=contexto)
        serializer.is_valid(raise_exception=True)
        requisito = serializer.save()
        respuesta = Response(
            AdminRequisitoSerializer(requisito).data,
            status=status.HTTP_201_CREATED,
        )
        add_never_cache_headers(respuesta)
        return respuesta


class AdminRequisitoDetailView(generics.GenericAPIView):
    permission_classes = [IsAdminTupaOrPersonalReadOnly]
    serializer_class = AdminRequisitoSerializer

    def get_object(self):
        return get_object_or_404(
            Requisito.objects.select_related('procedimiento'),
            pk=self.kwargs['requisito_id'],
        )

    def get(self, request, *args, **kwargs):
        requisito = self.get_object()
        respuesta = Response(AdminRequisitoSerializer(requisito).data)
        add_never_cache_headers(respuesta)
        return respuesta

    def patch(self, request, *args, **kwargs):
        requisito = self.get_object()
        serializer = AdminRequisitoSerializer(
            requisito,
            data=request.data,
            partial=True,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        actualizado = serializer.save()
        respuesta = Response(AdminRequisitoSerializer(actualizado).data)
        add_never_cache_headers(respuesta)
        return respuesta

    def delete(self, request, *args, **kwargs):
        with transaction.atomic():
            requisito = get_object_or_404(
                Requisito.objects.select_for_update(),
                pk=self.kwargs['requisito_id'],
            )
            if requisito.documentos_adjuntos.exists():
                respuesta = Response(
                    {
                        'detail': (
                            'No se puede eliminar este requisito porque está vinculado a '
                            'documentos de expedientes registrados. Puede editarlo o marcarlo '
                            'como opcional.'
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
                add_never_cache_headers(respuesta)
                return respuesta
            requisito.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
