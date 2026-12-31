from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .auth_serializers import (
    LoginCiudadanoSerializer,
    LoginPersonalSerializer,
    RegistroCiudadanoSerializer,
    UsuarioPerfilSerializer,
    emitir_tokens_para_usuario,
)


class RegistroCiudadanoView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegistroCiudadanoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(emitir_tokens_para_usuario(user), status=status.HTTP_201_CREATED)


class LoginCiudadanoView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginCiudadanoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            emitir_tokens_para_usuario(serializer.validated_data['user']),
            status=status.HTTP_200_OK,
        )


class LoginPersonalView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LoginPersonalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get('forbidden_role'):
            return Response(
                {
                    'detail': (
                        'Esta cuenta no tiene permisos de personal administrativo. '
                        'Utilice la pestaña Ciudadanos y Estudiantes.'
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(
            emitir_tokens_para_usuario(serializer.validated_data['user']),
            status=status.HTTP_200_OK,
        )


class AuthMeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UsuarioPerfilSerializer(request.user).data, status=status.HTTP_200_OK)


class AuthLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        return Response(
            {'detail': 'Sesión cerrada correctamente.'},
            status=status.HTTP_200_OK,
        )
