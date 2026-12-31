from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import (
    admin_catalogo_views,
    admin_expedientes_views,
    admin_reportes_views,
    auth_views,
    calificacion_views,
    identidad_views,
    solicitudes_views,
    views,
)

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
    path('identidad/reniec/<str:dni>/', identidad_views.ReniecSimuladoView.as_view(), name='reniec-simulado'),
    # Expedientes del ciudadano
    path(
        'solicitudes/consulta-rapida/',
        solicitudes_views.ConsultaRapidaView.as_view(),
        name='expediente-consulta-rapida',
    ),
    path('mis-solicitudes/', solicitudes_views.MisSolicitudesView.as_view(), name='mis-solicitudes'),
    path('solicitudes/', solicitudes_views.SolicitudVirtualView.as_view(), name='solicitud-crear'),
    path(
        'solicitudes/<str:numero_expediente>/',
        solicitudes_views.ExpedienteDetalleView.as_view(),
        name='expediente-detalle',
    ),
    path(
        'solicitudes/<str:numero_expediente>/documentos/<int:documento_id>/',
        solicitudes_views.ExpedienteDocumentoView.as_view(),
        name='expediente-documento',
    ),
    path(
        'solicitudes/<str:numero_expediente>/subsanar/',
        solicitudes_views.SubsanarExpedienteView.as_view(),
        name='expediente-subsanar',
    ),
    # Panel Administrativo (Operativo, Alertas y Ventanilla Presencial)
    path(
        'admin/expedientes/',
        admin_expedientes_views.AdminExpedientesListView.as_view(),
        name='admin-expedientes-list',
    ),
    path(
        'admin/expedientes/presencial/',
        admin_expedientes_views.AdminRegistroPresencialView.as_view(),
        name='admin-expediente-presencial',
    ),
    path(
        'admin/alertas-criticas/',
        admin_expedientes_views.AdminAlertasCriticasView.as_view(),
        name='admin-alertas-criticas',
    ),
    path(
        'admin/sedes/',
        admin_expedientes_views.AdminSedesListView.as_view(),
        name='admin-sedes-list',
    ),
    # Reportes/KPIs, Bitácora de Auditoría y Exportación CSV (Backoffice)
    path(
        'admin/reportes/',
        admin_reportes_views.AdminReportesView.as_view(),
        name='admin-reportes',
    ),
    path(
        'admin/reportes/exportar-csv/',
        admin_reportes_views.AdminReportesExportarCsvView.as_view(),
        name='admin-reportes-exportar-csv',
    ),
    path(
        'admin/auditoria/',
        admin_reportes_views.AdminAuditoriaListView.as_view(),
        name='admin-auditoria-list',
    ),
    # Calificación documental, dictamen y descarga ZIP (Backoffice)
    path(
        'admin/expedientes/<str:numero_expediente>/documentos/<int:documento_id>/calificar/',
        calificacion_views.CalificarDocumentoView.as_view(),
        name='admin-expediente-documento-calificar',
    ),
    path(
        'admin/expedientes/<str:numero_expediente>/marcar-conformes/',
        calificacion_views.MarcarConformesView.as_view(),
        name='admin-expediente-marcar-conformes',
    ),
    path(
        'admin/expedientes/<str:numero_expediente>/restablecer-calificacion/',
        calificacion_views.RestablecerCalificacionView.as_view(),
        name='admin-expediente-restablecer-calificacion',
    ),
    path(
        'admin/expedientes/<str:numero_expediente>/dictamen/',
        calificacion_views.EmitirDictamenView.as_view(),
        name='admin-expediente-dictamen',
    ),
    path(
        'admin/expedientes/<str:numero_expediente>/descargar-zip/',
        calificacion_views.DescargarExpedienteZipView.as_view(),
        name='admin-expediente-descargar-zip',
    ),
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
    # Catálogo administrativo TUPA (CRUD normativo)
    path(
        'admin/catalogo/procedimientos/',
        admin_catalogo_views.AdminProcedimientoListCreateView.as_view(),
        name='admin-catalogo-procedimiento-list',
    ),
    path(
        'admin/catalogo/procedimientos/<str:codigo>/',
        admin_catalogo_views.AdminProcedimientoDetailView.as_view(),
        name='admin-catalogo-procedimiento-detail',
    ),
    path(
        'admin/catalogo/procedimientos/<str:codigo>/requisitos/',
        admin_catalogo_views.AdminProcedimientoRequisitosView.as_view(),
        name='admin-catalogo-requisito-list',
    ),
    path(
        'admin/catalogo/requisitos/<int:requisito_id>/',
        admin_catalogo_views.AdminRequisitoDetailView.as_view(),
        name='admin-catalogo-requisito-detail',
    ),
]
