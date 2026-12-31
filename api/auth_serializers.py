import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from .models import PerfilUsuario
from .permissions import obtener_perfil
from .serializers import UnidadResponsableResumenSerializer

User = get_user_model()

TIPO_DOC_ALIASES = {
    'dni': PerfilUsuario.TipoDocumento.DNI,
    'd.n.i.': PerfilUsuario.TipoDocumento.DNI,
    'd.n.i': PerfilUsuario.TipoDocumento.DNI,
    'ce': PerfilUsuario.TipoDocumento.CE,
    'c.e.': PerfilUsuario.TipoDocumento.CE,
    'carne de extranjeria': PerfilUsuario.TipoDocumento.CE,
    'carné de extranjería': PerfilUsuario.TipoDocumento.CE,
    'pasaporte': PerfilUsuario.TipoDocumento.PASAPORTE,
}


def normalizar_tipo_documento(valor: str) -> str:
    limpio = (valor or 'DNI').strip().lower()
    if limpio in TIPO_DOC_ALIASES:
        return TIPO_DOC_ALIASES[limpio]
    upper = limpio.upper()
    if upper in PerfilUsuario.TipoDocumento.values:
        return upper
    raise serializers.ValidationError('Tipo de documento no válido. Use DNI, CE o PASAPORTE.')


def emitir_tokens_para_usuario(user) -> dict:
    refresh = RefreshToken.for_user(user)
    perfil = obtener_perfil(user)
    if perfil is not None:
        refresh['rol'] = perfil.rol
        refresh['numero_documento'] = perfil.numero_documento
        refresh['nombre_completo'] = perfil.nombre_completo
    else:
        refresh['rol'] = (
            PerfilUsuario.RolUsuario.ADMIN if user.is_superuser else PerfilUsuario.RolUsuario.CIUDADANO
        )
        refresh['numero_documento'] = ''
        refresh['nombre_completo'] = user.get_full_name().strip() or user.username

    return {
        'access': str(refresh.access_token),
        'refresh': str(refresh),
        'user': UsuarioPerfilSerializer(user).data,
    }


class UsuarioPerfilSerializer(serializers.ModelSerializer):
    nombre_completo = serializers.SerializerMethodField()
    rol = serializers.SerializerMethodField()
    rol_label = serializers.SerializerMethodField()
    tipo_documento = serializers.SerializerMethodField()
    numero_documento = serializers.SerializerMethodField()
    telefono = serializers.SerializerMethodField()
    unidad_responsable = serializers.SerializerMethodField()
    es_personal = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'username',
            'email',
            'first_name',
            'last_name',
            'nombre_completo',
            'rol',
            'rol_label',
            'tipo_documento',
            'numero_documento',
            'telefono',
            'unidad_responsable',
            'es_personal',
        )

    def _perfil(self, obj):
        return obtener_perfil(obj)

    def get_nombre_completo(self, obj) -> str:
        full_name = obj.get_full_name().strip()
        return full_name or obj.username

    def get_rol(self, obj) -> str:
        perfil = self._perfil(obj)
        if perfil is not None:
            return perfil.rol
        return PerfilUsuario.RolUsuario.ADMIN if obj.is_superuser else PerfilUsuario.RolUsuario.CIUDADANO

    def get_rol_label(self, obj) -> str:
        perfil = self._perfil(obj)
        if perfil is not None:
            return perfil.get_rol_display()
        if obj.is_superuser:
            return PerfilUsuario.RolUsuario.ADMIN.label
        return PerfilUsuario.RolUsuario.CIUDADANO.label

    def get_tipo_documento(self, obj) -> str:
        perfil = self._perfil(obj)
        return perfil.tipo_documento if perfil is not None else PerfilUsuario.TipoDocumento.DNI

    def get_numero_documento(self, obj) -> str:
        perfil = self._perfil(obj)
        return perfil.numero_documento if perfil is not None else ''

    def get_telefono(self, obj) -> str:
        perfil = self._perfil(obj)
        return perfil.telefono if perfil is not None else ''

    def get_unidad_responsable(self, obj):
        perfil = self._perfil(obj)
        if perfil is None or perfil.unidad_responsable is None:
            return None
        return UnidadResponsableResumenSerializer(perfil.unidad_responsable).data

    def get_es_personal(self, obj) -> bool:
        if obj.is_superuser:
            return True
        perfil = self._perfil(obj)
        return perfil.es_personal_administrativo if perfil is not None else False


class RegistroCiudadanoSerializer(serializers.Serializer):
    tipo_documento = serializers.CharField(default=PerfilUsuario.TipoDocumento.DNI)
    numero_documento = serializers.CharField(max_length=20)
    nombres = serializers.CharField(max_length=150)
    apellidos = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    telefono = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    password = serializers.CharField(write_only=True, min_length=8)

    def validate_tipo_documento(self, value: str) -> str:
        return normalizar_tipo_documento(value)

    def validate_email(self, value: str) -> str:
        normalizado = value.strip().lower()
        if User.objects.filter(email__iexact=normalizado).exists():
            raise serializers.ValidationError('Ya existe una cuenta registrada con este correo electrónico.')
        return normalizado

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate(self, attrs):
        tipo = attrs['tipo_documento']
        numero = attrs['numero_documento'].strip().upper()
        attrs['numero_documento'] = numero

        if tipo == PerfilUsuario.TipoDocumento.DNI:
            if not re.fullmatch(r'\d{8}', numero):
                raise serializers.ValidationError(
                    {'numero_documento': 'El DNI debe contener exactamente 8 dígitos numéricos.'}
                )
        else:
            if not re.fullmatch(r'[A-Z0-9-]{6,20}', numero):
                raise serializers.ValidationError(
                    {'numero_documento': 'Ingrese un número de documento válido (6 a 20 caracteres).'}
                )

        if PerfilUsuario.objects.filter(numero_documento=numero).exists():
            raise serializers.ValidationError(
                {'numero_documento': 'Ya existe un ciudadano registrado con este número de documento.'}
            )

        attrs['nombres'] = attrs['nombres'].strip()
        attrs['apellidos'] = attrs['apellidos'].strip()
        attrs['telefono'] = attrs.get('telefono', '').strip()
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        numero = validated_data['numero_documento']
        username = numero
        if User.objects.filter(username=username).exists():
            username = f"{validated_data['tipo_documento'].lower()}_{numero}"

        user = User.objects.create_user(
            username=username,
            email=validated_data['email'],
            password=validated_data['password'],
            first_name=validated_data['nombres'],
            last_name=validated_data['apellidos'],
        )
        PerfilUsuario.objects.create(
            user=user,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            tipo_documento=validated_data['tipo_documento'],
            numero_documento=numero,
            telefono=validated_data['telefono'],
        )
        return user


class LoginCiudadanoSerializer(serializers.Serializer):
    tipo_documento = serializers.CharField(default=PerfilUsuario.TipoDocumento.DNI)
    numero_documento = serializers.CharField(max_length=20)
    password = serializers.CharField(write_only=True)

    def validate_tipo_documento(self, value: str) -> str:
        return normalizar_tipo_documento(value)

    def validate(self, attrs):
        tipo = attrs['tipo_documento']
        numero = attrs['numero_documento'].strip().upper()
        password = attrs['password']

        perfil = (
            PerfilUsuario.objects.select_related('user', 'unidad_responsable')
            .filter(tipo_documento=tipo, numero_documento=numero)
            .first()
        )
        if perfil is None or not perfil.user.is_active or not perfil.user.check_password(password):
            raise serializers.ValidationError('Credenciales inválidas. Verifique su documento y contraseña.')

        attrs['user'] = perfil.user
        return attrs


class LoginPersonalSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        email = attrs['email'].strip().lower()
        password = attrs['password']

        if not email.endswith('@unsaac.edu.pe'):
            raise serializers.ValidationError(
                {'email': 'Debe ingresar con su correo institucional (@unsaac.edu.pe).'}
            )

        user = (
            User.objects.select_related('perfil', 'perfil__unidad_responsable')
            .filter(email__iexact=email)
            .first()
        )
        if user is None or not user.is_active or not user.check_password(password):
            raise serializers.ValidationError('Credenciales institucionales inválidas.')

        perfil = obtener_perfil(user)
        es_admin = user.is_superuser or (perfil is not None and perfil.es_personal_administrativo)
        if not es_admin:
            attrs['forbidden_role'] = True
            return attrs

        attrs['user'] = user
        attrs['forbidden_role'] = False
        return attrs
