from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import auth_views, views

app_name = 'api'

urlpatterns = [
    path('health/', views.health_check, name='health-check'),
    # Autenticación Dual JWT
    path(
        'auth/ciudadano/registro/',
        auth_views.RegistroCiudadanoView.as_view(),
        name='auth-ciudadano-registro',
    ),
    path(
        'auth/ciudadano/login/',
        auth_views.LoginCiudadanoView.as_view(),
        name='auth-ciudadano-login',
    ),
    path(
        'auth/personal/login/',
        auth_views.LoginPersonalView.as_view(),
        name='auth-personal-login',
    ),
    path('auth/refresh/', TokenRefreshView.as_view(), name='auth-refresh'),
    path('auth/me/', auth_views.AuthMeView.as_view(), name='auth-me'),
    path('auth/logout/', auth_views.AuthLogoutView.as_view(), name='auth-logout'),
    # Catálogo público TUPA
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
