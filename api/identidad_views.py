import re

from django.utils.cache import add_never_cache_headers
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import PerfilUsuario
from .permissions import es_personal_administrativo

NOMBRES_DEMO = ('Ana', 'Ángel', 'Camila', 'Diego', 'Elena', 'Hugo', 'Lucía', 'Mateo')
APELLIDOS_DEMO = ('Arias', 'Cruz', 'Flores', 'Huamán', 'Mendoza', 'Quispe', 'Rojas', 'Vargas')


class ReniecSimuladoView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, dni):
        if not re.fullmatch(r'[0-9]{8}', dni):
            return Response(
                {'dni': ['El DNI debe contener exactamente 8 dígitos numéricos.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        perfiles = PerfilUsuario.objects.filter(tipo_documento=PerfilUsuario.TipoDocumento.DNI, numero_documento=dni)
        if not es_personal_administrativo(request.user):
            perfiles = perfiles.filter(user=request.user)
        perfil = perfiles.select_related('user').first()

        nombres = NOMBRES_DEMO[int(dni[:4]) % len(NOMBRES_DEMO)]
        apellidos = APELLIDOS_DEMO[int(dni[4:]) % len(APELLIDOS_DEMO)]
        if perfil:
            nombres = perfil.user.first_name or nombres
            apellidos = perfil.user.last_name or apellidos

        respuesta = Response({
            'validado': True, 'modo': 'simulacion', 'dni': dni, 'nombres': nombres, 'apellidos': apellidos,
        })
        add_never_cache_headers(respuesta)
        return respuesta
