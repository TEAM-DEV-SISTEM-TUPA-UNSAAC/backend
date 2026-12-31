"""
URL configuration for config project.
"""
import posixpath
import re

from django.conf import settings
from django.contrib import admin
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import include, path, re_path
from django.views.static import serve as serve_media

from api.models import DocumentoAdjunto
from api.solicitudes_archivos import respuesta_documento


def descargar_media(request, path, document_root):
    ruta = posixpath.normpath('/' + path.replace('\\', '/').lstrip('/')).lstrip('/')
    prefijo = ruta.partition('/')[0].rstrip(' .').casefold()
    if prefijo != 'expedientes':
        return serve_media(request, path, document_root=document_root)

    usuario = request.user
    if not usuario.is_active or not usuario.is_staff:
        raise Http404
    if not (usuario.has_perm('api.view_documentoadjunto') or usuario.has_perm('api.change_documentoadjunto')):
        raise Http404
    documento = get_object_or_404(DocumentoAdjunto, archivo=ruta)
    return respuesta_documento(documento)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/', include('api.urls')),
]

# En desarrollo se sirve MEDIA públicamente por conveniencia. En Staging/Producción
# los adjuntos (media/expedientes/) deben descargarse solo por endpoints autenticados;
# con S3 se usan URLs firmadas y con disco el backend entrega FileResponse autenticado.
if settings.DEBUG:
    media_prefix = re.escape(settings.MEDIA_URL.lstrip('/'))
    urlpatterns += [
        re_path(
            rf'^{media_prefix}(?P<path>.*)$',
            serve_media,
            {'document_root': settings.MEDIA_ROOT},
        ),
    ]
