from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from api.models import PerfilUsuario, UnidadResponsable

User = get_user_model()

DEMO_USERS = [
    {
        'username': '72938471',
        'email': 'm.quispe.m@gmail.com',
        'first_name': 'Marco Antonio',
        'last_name': 'Quispe Mendoza',
        'password': 'Ciudadano2026!',
        'rol': PerfilUsuario.RolUsuario.CIUDADANO,
        'tipo_documento': PerfilUsuario.TipoDocumento.DNI,
        'numero_documento': '72938471',
        'telefono': '+51 984 123 456',
        'unidad_nombre': None,
        'is_staff': False,
        'is_superuser': False,
    },
    {
        'username': 'operador_tupa',
        'email': 'c.delgado@unsaac.edu.pe',
        'first_name': 'Carmen',
        'last_name': 'Delgado Rojas',
        'password': 'Operador2026!',
        'rol': PerfilUsuario.RolUsuario.OPERADOR,
        'tipo_documento': PerfilUsuario.TipoDocumento.DNI,
        'numero_documento': '41258963',
        'telefono': '+51 984 200 101',
        'unidad_nombre': 'Rectorado',
        'is_staff': True,
        'is_superuser': False,
    },
    {
        'username': 'evaluador_tupa',
        'email': 'm.carrion@unsaac.edu.pe',
        'first_name': 'María',
        'last_name': 'Carrión Quispe',
        'password': 'Evaluador2026!',
        'rol': PerfilUsuario.RolUsuario.EVALUADOR,
        'tipo_documento': PerfilUsuario.TipoDocumento.DNI,
        'numero_documento': '31984512',
        'telefono': '+51 984 200 202',
        'unidad_nombre': 'Decanato de la Facultad',
        'is_staff': True,
        'is_superuser': False,
    },
    {
        'username': 'admin_tupa',
        'email': 'admin.tupa@unsaac.edu.pe',
        'first_name': 'Administrador',
        'last_name': 'TUPA UNSAAC',
        'password': 'AdminTupa2026!',
        'rol': PerfilUsuario.RolUsuario.ADMIN,
        'tipo_documento': PerfilUsuario.TipoDocumento.DNI,
        'numero_documento': '10203040',
        'telefono': '+51 984 200 000',
        'unidad_nombre': None,
        'is_staff': True,
        'is_superuser': True,
    },
]


class Command(BaseCommand):
    help = 'Crea o actualiza de forma idempotente las 4 cuentas demo (ciudadano, operador, evaluador y admin).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset-passwords',
            action='store_true',
            help='Restablece también las contraseñas de las cuentas demo existentes.',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        reset_passwords = options['reset_passwords']
        creados = 0
        actualizados = 0

        for item in DEMO_USERS:
            user, created = User.objects.get_or_create(
                username=item['username'],
                defaults={
                    'email': item['email'],
                    'first_name': item['first_name'],
                    'last_name': item['last_name'],
                    'is_staff': item['is_staff'],
                    'is_superuser': item['is_superuser'],
                    'is_active': True,
                },
            )
            if created:
                user.set_password(item['password'])
                user.save()
                creados += 1
            else:
                user.email = item['email']
                user.first_name = item['first_name']
                user.last_name = item['last_name']
                user.is_staff = item['is_staff']
                user.is_superuser = item['is_superuser']
                user.is_active = True
                if reset_passwords:
                    user.set_password(item['password'])
                user.save()
                actualizados += 1

            unidad = None
            if item['unidad_nombre']:
                unidad = UnidadResponsable.objects.filter(nombre=item['unidad_nombre']).first()

            PerfilUsuario.objects.update_or_create(
                user=user,
                defaults={
                    'rol': item['rol'],
                    'tipo_documento': item['tipo_documento'],
                    'numero_documento': item['numero_documento'],
                    'telefono': item['telefono'],
                    'unidad_responsable': unidad,
                },
            )

        self.stdout.write(
            self.style.SUCCESS(
                f'Cuentas demo listas: {creados} creadas, {actualizados} actualizadas '
                f'(total {len(DEMO_USERS)} roles).'
            )
        )
