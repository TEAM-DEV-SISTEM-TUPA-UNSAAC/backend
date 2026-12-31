from django.urls import path

from . import views

app_name = 'api'

urlpatterns = [
    path('health/', views.health_check, name='health-check'),
    path(
        'catalogo/procedimientos/',
        views.ProcedimientoListView.as_view(),
        name='procedimiento-list',
    ),
    path(
        'catalogo/procedimientos/<str:codigo>/',
        views.ProcedimientoDetailView.as_view(),
        name='procedimiento-detail',
    ),
    path('catalogo/kpis/', views.catalogo_kpis, name='catalogo-kpis'),
    path('catalogo/filtros/', views.catalogo_filtros, name='catalogo-filtros'),
]
