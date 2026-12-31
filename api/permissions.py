from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import PerfilUsuario

ROLES_ADMINISTRATIVOS = {
    PerfilUsuario.RolUsuario.OPERADOR,
    PerfilUsuario.RolUsuario.EVALUADOR,
    PerfilUsuario.RolUsuario.ADMIN,
}


def obtener_perfil(user):
    if not user or not user.is_authenticated:
        return None
    try:
        return user.perfil
    except PerfilUsuario.DoesNotExist:
        return None


def es_personal_administrativo(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    perfil = obtener_perfil(user)
    return perfil is not None and perfil.rol in ROLES_ADMINISTRATIVOS


def es_admin_tupa(user) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    perfil = obtener_perfil(user)
    return perfil is not None and perfil.rol == PerfilUsuario.RolUsuario.ADMIN


class IsCiudadano(BasePermission):
    message = 'Esta acción está reservada para cuentas de ciudadanos o estudiantes.'

    def has_permission(self, request, view):
        perfil = obtener_perfil(request.user)
        return perfil is not None and perfil.rol == PerfilUsuario.RolUsuario.CIUDADANO


class IsPersonalAdministrativo(BasePermission):
    message = 'Se requiere una cuenta de personal administrativo autorizado.'

    def has_permission(self, request, view):
        return es_personal_administrativo(request.user)


class IsEvaluadorOAdmin(BasePermission):
    message = 'Se requiere rol de evaluador o administrador para esta operación.'

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_superuser:
            return True
        perfil = obtener_perfil(request.user)
        return perfil is not None and perfil.rol in (
            PerfilUsuario.RolUsuario.EVALUADOR,
            PerfilUsuario.RolUsuario.ADMIN,
        )


class IsAdminTupa(BasePermission):
    message = 'Se requiere rol de administrador TUPA para esta operación.'

    def has_permission(self, request, view):
        return es_admin_tupa(request.user)


class IsAdminTupaOrPersonalReadOnly(BasePermission):
    """Lectura para personal administrativo; escrituras exclusivas para ADMIN o superusuario."""

    message = IsAdminTupa.message

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            if es_personal_administrativo(request.user):
                return True
            self.message = IsPersonalAdministrativo.message
            return False
        if es_admin_tupa(request.user):
            return True
        self.message = IsAdminTupa.message
        return False


class IsOwnerExpediente(BasePermission):
    message = 'No tiene permiso para acceder o modificar este expediente.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if es_personal_administrativo(request.user):
            return True
        return getattr(obj, 'solicitante_id', None) == request.user.id


class IsSolicitanteExpediente(IsOwnerExpediente):
    """Restringe los cambios del ciudadano al titular del expediente."""

    def has_object_permission(self, request, view, obj):
        return obj.solicitante_id == request.user.pk


class ConsultaAnonimaPorClave(BasePermission):
    """El lookup de la vista valida la clave contra el expediente solicitado."""

    def has_permission(self, request, view):
        return not request.user.is_authenticated and bool(
            request.query_params.get('clave', '').strip()
        )
