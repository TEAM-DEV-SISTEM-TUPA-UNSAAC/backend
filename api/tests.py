import os
from csv import DictReader
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from config.env import get_bool_env, get_database_config, get_list_env, load_dotenv, parse_database_url

from .admin import ProcedimientoAdmin, RequisitoInline
from .models import Categoria, Procedimiento, Requisito, Sede, UnidadResponsable


class CatalogoModelsTest(TestCase):
    def setUp(self):
        self.categoria = Categoria.objects.create(
            nombre='Admisión y traslados',
            grupo_portal=Categoria.GrupoPortal.ADMISION,
            orden=1,
        )
        self.unidad = UnidadResponsable.objects.create(
            nombre='Decanato de la Facultad',
            sigla='DF',
        )
        self.sede_central = Sede.objects.create(
            unidad_presentacion='Unidad de Trámite Documentario',
            ubicacion='Ciudad Universitaria',
        )
        self.sede_sicuani = Sede.objects.create(
            unidad_presentacion='Secretaría de la Sede Sicuani',
            ubicacion='Filial Sicuani',
            es_filial=True,
        )
        self.procedimiento = Procedimiento.objects.create(
            codigo='PA51000A49',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.categoria,
            unidad_responsable=self.unidad,
            denominacion='Admisión de Titulados o Graduados',
            monto_principal=Decimal('453.00'),
            es_gratuito=False,
            conceptos_pago='Derecho de tramitación: S/ 453.00',
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
            canal_virtual=False,
            portal_tramite=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            pagina_pdf=7,
        )
        self.procedimiento.sedes_presentacion.add(self.sede_central, self.sede_sicuani)

    def test_categoria_autogenera_slug(self):
        self.assertEqual(self.categoria.slug, 'admision-y-traslados')

    def test_sede_autogenera_nombre_y_respeta_unicidad(self):
        self.assertEqual(
            self.sede_central.nombre,
            'Unidad de Trámite Documentario : Ciudad Universitaria',
        )
        with self.assertRaises(IntegrityError):
            Sede.objects.create(
                unidad_presentacion='Unidad de Trámite Documentario',
                ubicacion='Ciudad Universitaria',
            )

    def test_procedimiento_relaciones_y_sedes_m2m(self):
        self.assertEqual(self.procedimiento.categoria, self.categoria)
        self.assertEqual(self.procedimiento.unidad_responsable, self.unidad)
        self.assertEqual(self.procedimiento.sedes_presentacion.count(), 2)

    def test_procedimiento_gratuito_no_permite_monto_mayor_a_cero(self):
        proc_invalido = Procedimiento(
            codigo='PA510077C8',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.categoria,
            unidad_responsable=self.unidad,
            denominacion='Subsidio por Fallecimiento de Estudiante',
            monto_principal=Decimal('10.00'),
            es_gratuito=True,
            plazo_dias_habiles=15,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
        )
        with self.assertRaises(ValidationError):
            proc_invalido.full_clean()

    def test_requisitos_ordenados_y_unicidad_por_orden(self):
        req2 = Requisito.objects.create(
            procedimiento=self.procedimiento,
            orden=2,
            descripcion='Presentar Documento Nacional de Identidad (DNI)',
        )
        req1 = Requisito.objects.create(
            procedimiento=self.procedimiento,
            orden=1,
            descripcion='Solicitud dirigida al Rector.',
        )
        self.assertEqual(list(self.procedimiento.requisitos.all()), [req1, req2])

        with self.assertRaises(IntegrityError):
            Requisito.objects.create(
                procedimiento=self.procedimiento,
                orden=1,
                descripcion='Duplicado en el mismo orden',
            )

    def test_proteccion_borrado_categoria_y_unidad_en_uso(self):
        with self.assertRaises(ProtectedError):
            self.categoria.delete()
        with self.assertRaises(ProtectedError):
            self.unidad.delete()

    def test_borrado_en_cascada_de_requisitos(self):
        Requisito.objects.create(
            procedimiento=self.procedimiento,
            orden=1,
            descripcion='Solicitud dirigida al Rector.',
        )
        self.assertEqual(Requisito.objects.count(), 1)
        self.procedimiento.delete()
        self.assertEqual(Requisito.objects.count(), 0)


class CatalogoAdminTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.superuser = User.objects.create_superuser(
            username='admin_tupa',
            email='admin@unsaac.edu.pe',
            password='password123!',
        )
        self.client.force_login(self.superuser)
        self.categoria = Categoria.objects.create(
            nombre='Constancias y acceso a información',
            grupo_portal=Categoria.GrupoPortal.CERTIFICADOS,
        )
        self.unidad = UnidadResponsable.objects.create(nombre='Decanato de la Facultad')
        self.procedimiento = Procedimiento.objects.create(
            codigo='PA5100A9C5',
            categoria=self.categoria,
            unidad_responsable=self.unidad,
            denominacion='Constancia de Buena Conducta',
            monto_principal=Decimal('15.00'),
            plazo_dias_habiles=1,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
        )
        Requisito.objects.create(
            procedimiento=self.procedimiento,
            orden=1,
            descripcion='Solicitud dirigida al Decano.',
        )

    def test_modelos_registrados_en_admin(self):
        for model in (Categoria, UnidadResponsable, Sede, Procedimiento, Requisito):
            self.assertIn(model, admin.site._registry)
        self.assertIsInstance(admin.site._registry[Procedimiento], ProcedimientoAdmin)
        self.assertIn(RequisitoInline, ProcedimientoAdmin.inlines)

    def test_vistas_admin_responden_200(self):
        urls = [
            reverse('admin:api_categoria_changelist'),
            reverse('admin:api_unidadresponsable_changelist'),
            reverse('admin:api_sede_changelist'),
            reverse('admin:api_procedimiento_changelist'),
            reverse('admin:api_procedimiento_change', args=[self.procedimiento.pk]),
            reverse('admin:api_requisito_changelist'),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, f'Falló vista Admin: {url}')


class BaseConfigAndHealthTest(TestCase):
    def test_apps_middleware_e_internacionalizacion(self):
        self.assertIn('corsheaders', settings.INSTALLED_APPS)
        self.assertIn('rest_framework', settings.INSTALLED_APPS)
        self.assertIn('api.apps.ApiConfig', settings.INSTALLED_APPS)

        cors_idx = settings.MIDDLEWARE.index('corsheaders.middleware.CorsMiddleware')
        common_idx = settings.MIDDLEWARE.index('django.middleware.common.CommonMiddleware')
        self.assertLess(cors_idx, common_idx)

        self.assertEqual(settings.LANGUAGE_CODE, 'es-pe')
        self.assertEqual(settings.TIME_ZONE, 'America/Lima')
        self.assertIn('http://localhost:3000', settings.CORS_ALLOWED_ORIGINS)

    def test_health_endpoint_retorna_ok_json(self):
        url = reverse('api:health-check')
        self.assertEqual(url, '/api/v1/health/')

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {'status': 'ok', 'service': 'tupa-backend'},
        )

    def test_cors_headers_para_origen_permitido_y_rechazado(self):
        url = reverse('api:health-check')

        allowed_get = self.client.get(url, HTTP_ORIGIN='http://localhost:3000')
        self.assertEqual(allowed_get.status_code, 200)
        self.assertEqual(
            allowed_get.headers.get('Access-Control-Allow-Origin'),
            'http://localhost:3000',
        )

        preflight = self.client.options(
            url,
            HTTP_ORIGIN='http://localhost:3000',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET',
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(
            preflight.headers.get('Access-Control-Allow-Origin'),
            'http://localhost:3000',
        )

        blocked_get = self.client.get(url, HTTP_ORIGIN='https://malicious.example.com')
        self.assertEqual(blocked_get.status_code, 200)
        self.assertIsNone(blocked_get.headers.get('Access-Control-Allow-Origin'))


class EnvLoaderTest(SimpleTestCase):
    def test_load_dotenv_y_helpers(self):
        with TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text(
                '# comentario\n'
                'TUPA_TEST_BOOL="true"\n'
                "TUPA_TEST_LIST='http://localhost:3000, https://tupa.unsaac.edu.pe'\n",
                encoding='utf-8',
            )
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('TUPA_TEST_BOOL', None)
                os.environ.pop('TUPA_TEST_LIST', None)
                load_dotenv(env_file)
                self.assertTrue(get_bool_env('TUPA_TEST_BOOL', default=False))
                self.assertEqual(
                    get_list_env('TUPA_TEST_LIST'),
                    ['http://localhost:3000', 'https://tupa.unsaac.edu.pe'],
                )

    def test_parse_database_url_postgres_y_sqlite(self):
        pg = parse_database_url(
            'postgresql://tupa_user:s3cr3t@db.local:5433/tupa_db',
            Path('/tmp'),
        )
        self.assertEqual(pg['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(pg['NAME'], 'tupa_db')
        self.assertEqual(pg['USER'], 'tupa_user')
        self.assertEqual(pg['PASSWORD'], 's3cr3t')
        self.assertEqual(pg['HOST'], 'db.local')
        self.assertEqual(pg['PORT'], '5433')

        sq = parse_database_url('sqlite:///custom.sqlite3', Path('/tmp/project'))
        self.assertEqual(sq['ENGINE'], 'django.db.backends.sqlite3')
        self.assertEqual(sq['NAME'], Path('/tmp/project/custom.sqlite3'))

    def test_get_database_config_con_variables_individuales_postgres(self):
        env = {
            'DATABASE_URL': '',
            'DB_ENGINE': 'postgresql',
            'DB_NAME': 'tupa_prod',
            'DB_USER': 'tupa',
            'DB_PASSWORD': 'pwd',
            'DB_HOST': 'postgres',
            'DB_PORT': '5432',
        }
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = get_database_config(Path('/tmp'))
            self.assertEqual(cfg['ENGINE'], 'django.db.backends.postgresql')
            self.assertEqual(cfg['NAME'], 'tupa_prod')
            self.assertEqual(cfg['HOST'], 'postgres')


class ImportTupaTest(TestCase):
    def test_importa_csv_oficiales_y_actualiza_sin_duplicar(self):
        salida = StringIO()
        call_command('import_tupa', stdout=salida)
        self.assertEqual(Procedimiento.objects.count(), 115)
        self.assertEqual(Requisito.objects.count(), 439)

        admision = Procedimiento.objects.get(codigo='PA51000A49')
        requisito_dni = admision.requisitos.get(orden=2)
        Procedimiento.objects.filter(pk=admision.pk).update(denominacion='Nombre anterior')
        Requisito.objects.filter(pk=requisito_dni.pk).update(descripcion='Texto anterior')

        call_command('import_tupa', stdout=salida)
        self.assertEqual(Procedimiento.objects.count(), 115)
        self.assertEqual(Requisito.objects.count(), 439)
        self.assertEqual(Categoria.objects.count(), 20)
        self.assertEqual(UnidadResponsable.objects.count(), 13)
        self.assertEqual(Sede.objects.count(), 15)
        self.assertEqual(Procedimiento.sedes_presentacion.through.objects.count(), 559)
        self.assertEqual(Procedimiento.objects.filter(canal_virtual=True).count(), 64)
        self.assertEqual(Procedimiento.objects.filter(canal_virtual=False).count(), 51)
        self.assertEqual(Procedimiento.objects.filter(modalidad='VIRTUAL').count(), 64)
        self.assertEqual(Procedimiento.objects.filter(modalidad='PRESENCIAL').count(), 51)
        self.assertEqual(Procedimiento.objects.filter(portal_tramite=True).count(), 25)
        self.assertEqual(Procedimiento.objects.filter(es_gratuito=True, monto_principal=0).count(), 17)
        self.assertEqual(Procedimiento.objects.filter(tipo='PE').count(), 76)

        admision.refresh_from_db()
        requisito_dni.refresh_from_db()
        self.assertEqual(admision.denominacion, 'Admisión de Titulados o Graduados')
        self.assertEqual(admision.monto_principal, Decimal('453.00'))
        self.assertEqual(admision.conceptos_pago, 'Derecho de tramitación: S/ 453.00')
        self.assertEqual(requisito_dni.descripcion, 'Presentar Documento Nacional de Identidad (DNI) (*)')

        servicio = Procedimiento.objects.get(codigo='SE51009AF8')
        self.assertEqual(servicio.tipo, Procedimiento.TipoTramite.PE)
        self.assertEqual(servicio.silencio_administrativo, Procedimiento.SilencioAdministrativo.NO_APLICA)
        self.assertEqual(servicio.monto_principal, Decimal('0.00'))
        rectificacion = Procedimiento.objects.get(codigo='PA510004B3')
        self.assertEqual(rectificacion.silencio_administrativo, Procedimiento.SilencioAdministrativo.AUTOMATICA)

        procedimiento_multisede = Procedimiento.objects.get(codigo='PA510056B1')
        self.assertSetEqual(
            set(procedimiento_multisede.sedes_presentacion.values_list('ubicacion', flat=True)),
            {
                'Ciudad Universitaria', 'Filial Andahuaylas', 'Filial Espinar',
                'Filial Puerto Maldonado', 'Filial Santo Tomás', 'Filial Sicuani',
                'Filial Yanaoca', 'Paraninfo Universitario',
            },
        )
        self.assertEqual(Sede.objects.filter(es_filial=True).count(), 6)

        csv_requisitos = Path(__file__).parent / 'data' / 'tupa_requisitos.csv'
        with csv_requisitos.open(encoding='utf-8-sig', newline='') as archivo:
            esperados = {
                (fila['codigo'], int(fila['orden'])): fila['requisito']
                for fila in DictReader(archivo, delimiter=';')
            }
        guardados = {
            (codigo, orden): descripcion
            for codigo, orden, descripcion in Requisito.objects.values_list(
                'procedimiento__codigo', 'orden', 'descripcion',
            )
        }
        self.assertDictEqual(guardados, esperados)

    def test_dry_run_valida_y_muestra_conteos_sin_escribir(self):
        salida = StringIO()
        with self.assertNumQueries(0):
            call_command('import_tupa', dry_run=True, stdout=salida)

        self.assertIn('Sin cambios en la base de datos', salida.getvalue())
        self.assertIn('115 procedimientos, 439 requisitos', salida.getvalue())
        self.assertIn('64 virtuales, 51 presenciales y 17 gratuitos', salida.getvalue())
