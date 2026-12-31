from csv import DictReader
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import BytesIO, StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
import zipfile

from PIL import Image
from pypdf import PdfWriter

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework_simplejwt.tokens import AccessToken

from config.env import get_bool_env, get_database_config, get_list_env, load_dotenv, parse_database_url

from .admin import (
    DocumentoAdjuntoInline,
    ExpedienteAdmin,
    ProcedimientoAdmin,
    RequisitoInline,
    TrazabilidadExpedienteInline,
)
from .business_days import (
    calcular_plazo_subsanacion,
    contar_dias_habiles_transcurridos,
    es_dia_habil,
    sumar_dias_habiles,
)
from .models import (
    Categoria,
    DocumentoAdjunto,
    Expediente,
    Feriado,
    PerfilUsuario,
    Procedimiento,
    Requisito,
    SecuenciaExpediente,
    Sede,
    TrazabilidadExpediente,
    UnidadResponsable,
)
from .permissions import (
    IsAdminTupa,
    IsCiudadano,
    IsEvaluadorOAdmin,
    IsOwnerExpediente,
    IsPersonalAdministrativo,
)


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


class ProcedimientoListAPITest(TestCase):
    def setUp(self):
        self.url = reverse('api:procedimiento-list')

        self.cat_admision = Categoria.objects.create(
            nombre='Admisión y traslados',
            grupo_portal=Categoria.GrupoPortal.ADMISION,
            orden=1,
        )
        self.cat_grados = Categoria.objects.create(
            nombre='Grados, títulos y tesis',
            grupo_portal=Categoria.GrupoPortal.GRADOS,
            orden=2,
        )
        self.cat_bienestar = Categoria.objects.create(
            nombre='Bienestar, subsidios, renuncia y cese',
            grupo_portal=Categoria.GrupoPortal.ADMINISTRATIVO,
            orden=3,
        )
        self.cat_certificados = Categoria.objects.create(
            nombre='Constancias y acceso a información',
            grupo_portal=Categoria.GrupoPortal.CERTIFICADOS,
            orden=4,
        )

        self.unidad_decanato = UnidadResponsable.objects.create(
            nombre='Decanato de la Facultad',
            sigla='DF',
        )
        self.unidad_rectorado = UnidadResponsable.objects.create(
            nombre='Rectorado',
            sigla='REC',
        )
        self.unidad_vra = UnidadResponsable.objects.create(
            nombre='Vice Rectorado Académico',
            sigla='VRA',
        )

        self.p1 = Procedimiento.objects.create(
            codigo='PA51000A49',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.cat_admision,
            unidad_responsable=self.unidad_decanato,
            denominacion='Admisión de Titulados o Graduados',
            monto_principal=Decimal('453.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
            canal_virtual=False,
            portal_tramite=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
        )
        Requisito.objects.create(procedimiento=self.p1, orden=1, descripcion='Solicitud FUT.')
        Requisito.objects.create(procedimiento=self.p1, orden=2, descripcion='DNI vigente.')

        self.p2 = Procedimiento.objects.create(
            codigo='PA51004007',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.cat_admision,
            unidad_responsable=self.unidad_vra,
            denominacion='Traslado Externo',
            monto_principal=Decimal('450.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
            canal_virtual=True,
            portal_tramite=True,
            modalidad=Procedimiento.ModalidadAtencion.MIXTO,
        )
        Requisito.objects.create(procedimiento=self.p2, orden=1, descripcion='Certificado 72 créditos.')

        self.p3 = Procedimiento.objects.create(
            codigo='PA510077C8',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.cat_bienestar,
            unidad_responsable=self.unidad_rectorado,
            denominacion='Subsidio por Fallecimiento de Estudiante',
            monto_principal=Decimal('0.00'),
            es_gratuito=True,
            plazo_dias_habiles=15,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
            canal_virtual=True,
            portal_tramite=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
        )

        self.p4 = Procedimiento.objects.create(
            codigo='PA5100A9C5',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.cat_certificados,
            unidad_responsable=self.unidad_decanato,
            denominacion='Constancia de Buena Conducta',
            monto_principal=Decimal('15.00'),
            es_gratuito=False,
            plazo_dias_habiles=1,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.AUTOMATICA,
            canal_virtual=True,
            portal_tramite=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
        )

        self.p5 = Procedimiento.objects.create(
            codigo='PE510019B0',
            tipo=Procedimiento.TipoTramite.PE,
            categoria=self.cat_grados,
            unidad_responsable=self.unidad_rectorado,
            denominacion='Autenticación de Diploma de Título Profesional',
            monto_principal=Decimal('80.00'),
            es_gratuito=False,
            plazo_dias_habiles=3,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NO_APLICA,
            canal_virtual=False,
            portal_tramite=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
        )

        # Inactivo: nunca debe aparecer en el catálogo público
        Procedimiento.objects.create(
            codigo='PA5100INAC',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.cat_admision,
            unidad_responsable=self.unidad_decanato,
            denominacion='Procedimiento Derogado',
            monto_principal=Decimal('10.00'),
            plazo_dias_habiles=2,
            activo=False,
        )

    def test_detalle_devuelve_requisitos_ordenados_y_todas_las_sedes(self):
        procedimiento = Procedimiento.objects.create(
            codigo='PA510042A6',
            categoria=Categoria.objects.create(nombre='Matrícula, cursos y reserva'),
            unidad_responsable=self.unidad_decanato,
            denominacion='Subsanación de Asignaturas (para estudiantes por egresar) .',
            conceptos_pago='Derecho de tramitación: S/ 9.00',
            monto_principal=Decimal('9.00'),
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
            canal_virtual=True,
            portal_tramite=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
            pagina_pdf=33,
        )
        requisitos = {
            1: 'Solicitud dirigida al Rector.',
            2: 'Tener condición de egresante con 02 asignaturas desaprobadas a subsanar.',
            3: 'Ficha de seguimiento académico.',
            4: 'Pago por derechos de subsanación.',
        }
        for orden in (3, 1, 4, 2):
            Requisito.objects.create(
                procedimiento=procedimiento,
                orden=orden,
                descripcion=requisitos[orden],
            )

        sede_central = Sede.objects.create(
            unidad_presentacion='Unidad de Trámite Documentario',
            ubicacion='Ciudad Universitaria',
        )
        filiales = ('Sicuani', 'Puerto Maldonado', 'Santo Tomás', 'Espinar', 'Yanaoca', 'Andahuaylas')
        procedimiento.sedes_presentacion.add(sede_central, *[
            Sede.objects.create(
                unidad_presentacion=f'Secretaría de la Sede {filial}',
                ubicacion=f'Filial {filial}',
                es_filial=True,
            )
            for filial in filiales
        ])

        url = reverse('api:procedimiento-detail', kwargs={'codigo': procedimiento.codigo})
        with self.assertNumQueries(3):
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        detalle = response.json()
        self.assertEqual(detalle['codigo'], 'PA510042A6')
        self.assertEqual(detalle['denominacion'], procedimiento.denominacion)
        self.assertEqual(detalle['unidad_responsable']['id'], self.unidad_decanato.pk)
        self.assertEqual(detalle['conceptos_pago'], 'Derecho de tramitación: S/ 9.00')
        self.assertEqual(detalle['monto_principal'], 9.0)
        self.assertFalse(detalle['es_gratuito'])
        self.assertEqual(detalle['plazo_dias_habiles'], 5)
        self.assertEqual(detalle['silencio_administrativo'], 'NEGATIVO')
        self.assertTrue(detalle['canal_virtual'])
        self.assertTrue(detalle['portal_tramite'])
        self.assertEqual(detalle['pagina_pdf'], 33)
        self.assertEqual(detalle['n_requisitos'], 4)
        self.assertEqual(
            [(requisito['orden'], requisito['descripcion']) for requisito in detalle['requisitos']],
            list(requisitos.items()),
        )
        sedes = detalle['sedes_presentacion']
        self.assertEqual(len(sedes), 7)
        self.assertEqual(
            {sede['ubicacion'] for sede in sedes if sede['es_filial']},
            {f'Filial {filial}' for filial in filiales},
        )
        self.assertIn('Ciudad Universitaria', [sede['ubicacion'] for sede in sedes])

    def test_detalle_retorna_404_json_para_codigos_inexistentes_o_inactivos(self):
        for codigo in ('PAINEXISTENTE', 'PA5100INAC'):
            with self.subTest(codigo=codigo):
                url = reverse('api:procedimiento-detail', kwargs={'codigo': codigo})
                response = self.client.get(url, HTTP_ACCEPT='application/json')
                self.assertEqual(response.status_code, 404)
                self.assertEqual(set(response.json()), {'detail'})

    def test_kpis_agregan_datos_activos_y_devuelven_destacados(self):
        Requisito.objects.create(
            procedimiento=Procedimiento.objects.get(codigo='PA5100INAC'),
            orden=1,
            descripcion='Requisito de un trámite derogado.',
        )
        self.cat_bienestar.grupo_portal = Categoria.GrupoPortal.ADMISION
        self.cat_bienestar.save(update_fields=['grupo_portal'])

        response = self.client.get(reverse('api:catalogo-kpis'))
        self.assertEqual(response.status_code, 200)
        datos = response.json()
        esperados = {
            'total_procedimientos': 5,
            'total_requisitos': 3,
            'canal_virtual_count': 3,
            'presencial_count': 2,
            'gratuitos_count': 1,
            'aprobacion_automatica_count': 1,
            'servicios_exclusivos_count': 1,
            'plazo_promedio_dias': 5.8,
        }
        self.assertEqual({campo: datos[campo] for campo in esperados}, esperados)
        grupo = datos['categorias_principales'][0]
        self.assertEqual(grupo['slug'], 'admision')
        self.assertEqual(grupo['count'], 3)
        self.assertEqual(
            {categoria['slug']: categoria['count'] for categoria in grupo['categorias']},
            {self.cat_admision.slug: 2, self.cat_bienestar.slug: 1},
        )
        self.assertEqual(
            [procedimiento['codigo'] for procedimiento in datos['procedimientos_frecuentes']],
            ['PA51000A49', 'PA51004007', 'PA5100A9C5'],
        )

    def test_filtros_listan_opciones_activas_y_conteos_del_catalogo(self):
        categoria_inactiva = Categoria.objects.create(
            nombre='Posgrado retirado',
            grupo_portal=Categoria.GrupoPortal.POSGRADO,
        )
        unidad_inactiva = UnidadResponsable.objects.create(nombre='Unidad fuera de servicio')
        Procedimiento.objects.filter(codigo='PA5100INAC').update(
            categoria=categoria_inactiva,
            unidad_responsable=unidad_inactiva,
        )

        response = self.client.get(reverse('api:catalogo-filtros'))
        self.assertEqual(response.status_code, 200)
        datos = response.json()
        self.assertEqual(
            {categoria['slug']: categoria['count'] for categoria in datos['categorias']},
            {
                self.cat_admision.slug: 2,
                self.cat_grados.slug: 1,
                self.cat_bienestar.slug: 1,
                self.cat_certificados.slug: 1,
            },
        )
        self.assertEqual(
            {grupo['slug']: grupo['count'] for grupo in datos['grupos_portal']},
            {'admision': 2, 'grados': 1, 'administrativo': 1, 'certificados': 1},
        )
        self.assertCountEqual(
            [unidad['id'] for unidad in datos['unidades_responsables']],
            [self.unidad_decanato.pk, self.unidad_rectorado.pk, self.unidad_vra.pk],
        )

    def test_kpis_y_filtros_responden_con_ceros_y_listas_vacias(self):
        Procedimiento.objects.update(activo=False)

        kpis = self.client.get(reverse('api:catalogo-kpis'))
        self.assertEqual(kpis.status_code, 200)
        self.assertEqual(kpis.json(), {
            'total_procedimientos': 0,
            'total_requisitos': 0,
            'canal_virtual_count': 0,
            'presencial_count': 0,
            'gratuitos_count': 0,
            'aprobacion_automatica_count': 0,
            'servicios_exclusivos_count': 0,
            'plazo_promedio_dias': 0.0,
            'categorias_principales': [],
            'procedimientos_frecuentes': [],
        })

        filtros = self.client.get(reverse('api:catalogo-filtros'))
        self.assertEqual(filtros.status_code, 200)
        self.assertEqual(filtros.json(), {
            'categorias': [],
            'grupos_portal': [],
            'unidades_responsables': [],
        })

    def test_listado_paginado_y_estructura_de_respuesta(self):
        response = self.client.get(self.url, {'page_size': 2})
        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data['count'], 5)
        self.assertEqual(data['page'], 1)
        self.assertEqual(data['page_size'], 2)
        self.assertEqual(data['total_pages'], 3)
        self.assertEqual(len(data['results']), 2)

        primero = data['results'][0]
        self.assertEqual(primero['codigo'], 'PA51000A49')
        self.assertEqual(primero['monto_principal'], 453.0)
        self.assertEqual(primero['n_requisitos'], 2)
        self.assertEqual(primero['categoria']['slug'], 'admision-y-traslados')
        self.assertEqual(primero['unidad_responsable']['nombre'], 'Decanato de la Facultad')

    def test_busqueda_textual_sin_tildes_y_por_codigo(self):
        # Búsqueda sin tildes encuentra "Admisión" en denominación y en categoría ("Admisión y traslados")
        res_admision = self.client.get(self.url, {'q': 'admision'})
        self.assertEqual(res_admision.status_code, 200)
        self.assertEqual(
            [r['codigo'] for r in res_admision.json()['results']],
            ['PA51000A49', 'PA51004007'],
        )

        # Búsqueda específica por denominación
        res_titulados = self.client.get(self.url, {'q': 'titulados'})
        self.assertEqual([r['codigo'] for r in res_titulados.json()['results']], ['PA51000A49'])

        # Búsqueda sin tildes encuentra "Título" y "Autenticación"
        res_titulo = self.client.get(self.url, {'q': 'autenticacion titulo'})
        self.assertEqual([r['codigo'] for r in res_titulo.json()['results']], ['PE510019B0'])

        # Búsqueda por código en minúsculas
        res_codigo = self.client.get(self.url, {'q': 'pa51004007'})
        self.assertEqual([r['codigo'] for r in res_codigo.json()['results']], ['PA51004007'])

    def test_filtros_individuales_y_multivalor(self):
        # grupo_portal
        res_grupo = self.client.get(self.url, {'grupo_portal': 'admision,grados'})
        self.assertEqual(
            [r['codigo'] for r in res_grupo.json()['results']],
            ['PA51000A49', 'PA51004007', 'PE510019B0'],
        )

        # categoria por slug
        res_cat = self.client.get(self.url, {'categoria': 'constancias-y-acceso-a-informacion'})
        self.assertEqual([r['codigo'] for r in res_cat.json()['results']], ['PA5100A9C5'])

        # tipo PE
        res_tipo = self.client.get(self.url, {'tipo': 'PE'})
        self.assertEqual([r['codigo'] for r in res_tipo.json()['results']], ['PE510019B0'])

        # canal_virtual
        res_virtual = self.client.get(self.url, {'canal_virtual': 'true'})
        self.assertEqual(
            [r['codigo'] for r in res_virtual.json()['results']],
            ['PA51004007', 'PA510077C8', 'PA5100A9C5'],
        )

        # modalidad
        res_mod = self.client.get(self.url, {'modalidad': 'MIXTO'})
        self.assertEqual([r['codigo'] for r in res_mod.json()['results']], ['PA51004007'])

        # plazo (inmediato + mayor5)
        res_plazo = self.client.get(self.url, {'plazo': 'inmediato,mayor5'})
        self.assertEqual(
            [r['codigo'] for r in res_plazo.json()['results']],
            ['PA510077C8', 'PA5100A9C5'],
        )

        # pago (gratuito y hasta_50)
        res_pago = self.client.get(self.url, {'pago': 'gratuito,hasta_50'})
        self.assertEqual(
            [r['codigo'] for r in res_pago.json()['results']],
            ['PA510077C8', 'PA5100A9C5'],
        )

        # pago mas_100
        res_mas100 = self.client.get(self.url, {'pago': 'mas_100'})
        self.assertEqual(
            [r['codigo'] for r in res_mas100.json()['results']],
            ['PA51000A49', 'PA51004007'],
        )

        # gratuito booleano
        res_grat = self.client.get(self.url, {'gratuito': 'true'})
        self.assertEqual([r['codigo'] for r in res_grat.json()['results']], ['PA510077C8'])

        # silencio y alias ciudadano evaluacion
        res_eval = self.client.get(self.url, {'evaluacion': 'inmediata'})
        self.assertEqual([r['codigo'] for r in res_eval.json()['results']], ['PA5100A9C5'])

        # unidad por ID
        res_unidad = self.client.get(self.url, {'unidad': str(self.unidad_vra.id)})
        self.assertEqual([r['codigo'] for r in res_unidad.json()['results']], ['PA51004007'])

    def test_filtros_combinados_y_sin_resultados(self):
        res = self.client.get(
            self.url,
            {
                'q': 'traslado',
                'canal_virtual': 'true',
                'plazo': '2a5',
                'pago': 'mas_100',
                'tipo': 'PA',
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['count'], 1)
        self.assertEqual(res.json()['results'][0]['codigo'], 'PA51004007')

        res_vacio = self.client.get(self.url, {'q': 'termino_inexistente_xyz'})
        self.assertEqual(res_vacio.status_code, 200)
        self.assertEqual(res_vacio.json()['count'], 0)
        self.assertEqual(res_vacio.json()['results'], [])
        self.assertEqual(res_vacio.json()['total_pages'], 1)

    def test_ordenamiento_valido_e_invalido(self):
        res_desc = self.client.get(self.url, {'ordering': '-monto_principal'})
        codigos = [r['codigo'] for r in res_desc.json()['results']]
        self.assertEqual(
            codigos,
            ['PA51000A49', 'PA51004007', 'PE510019B0', 'PA5100A9C5', 'PA510077C8'],
        )

        # Campo no permitido cae con seguridad en el orden por defecto (codigo)
        res_invalid = self.client.get(self.url, {'ordering': 'campo_no_valido'})
        self.assertEqual(res_invalid.status_code, 200)
        self.assertEqual(
            [r['codigo'] for r in res_invalid.json()['results']],
            ['PA51000A49', 'PA51004007', 'PA510077C8', 'PA5100A9C5', 'PE510019B0'],
        )

    def test_sin_consultas_n_mas_1(self):
        # 1 COUNT para paginación + 1 SELECT con JOIN (select_related) y annotate
        with self.assertNumQueries(2):
            res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['count'], 5)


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
        Categoria.objects.update(grupo_portal=Categoria.GrupoPortal.ADMINISTRATIVO)
        sede_fuera_del_csv = Sede.objects.get(ubicacion='Filial Sicuani')
        admision.sedes_presentacion.set([sede_fuera_del_csv])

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
        self.assertEqual(admision.categoria.grupo_portal, Categoria.GrupoPortal.ADMISION)
        self.assertEqual(
            list(admision.sedes_presentacion.values_list('ubicacion', flat=True)),
            ['Ciudad Universitaria'],
        )
        self.assertTrue(Sede.objects.filter(pk=sede_fuera_del_csv.pk).exists())

        conteos_por_grupo = {
            Categoria.GrupoPortal.ADMISION: 40,
            Categoria.GrupoPortal.GRADOS: 16,
            Categoria.GrupoPortal.CERTIFICADOS: 23,
            Categoria.GrupoPortal.POSGRADO: 19,
            Categoria.GrupoPortal.ADMINISTRATIVO: 17,
        }
        url_listado = reverse('api:procedimiento-list')
        for grupo, total in conteos_por_grupo.items():
            with self.subTest(grupo=grupo):
                respuesta = self.client.get(url_listado, {'grupo_portal': grupo})
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.json()['count'], total)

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


class BusinessDaysTest(TestCase):
    def setUp(self):
        # Feriado local Cusco (Inti Raymi: miércoles 24 de junio de 2026)
        Feriado.objects.create(
            fecha=date(2026, 6, 24),
            descripcion='Día del Cusco / Inti Raymi',
            es_local_cusco=True,
        )
        # Fiestas Patrias (martes 28 y miércoles 29 de julio de 2026)
        Feriado.objects.create(
            fecha=date(2026, 7, 28),
            descripcion='Fiestas Patrias',
            es_local_cusco=False,
        )
        Feriado.objects.create(
            fecha=date(2026, 7, 29),
            descripcion='Fiestas Patrias',
            es_local_cusco=False,
        )

    def test_es_dia_habil_excluye_fines_de_semana_y_feriados(self):
        self.assertTrue(es_dia_habil(date(2026, 6, 23)))   # Martes hábil
        self.assertFalse(es_dia_habil(date(2026, 6, 24)))  # Feriado Cusco
        self.assertFalse(es_dia_habil(date(2026, 6, 27)))  # Sábado
        self.assertFalse(es_dia_habil(date(2026, 6, 28)))  # Domingo

    def test_sumar_dias_habiles_salta_finde_y_feriados(self):
        # Martes 23 Jun + 5 días hábiles:
        # Mié 24 (feriado), Jue 25 (1), Vie 26 (2), Sáb 27/Dom 28, Lun 29 (3), Mar 30 (4), Mié 1 Jul (5)
        self.assertEqual(sumar_dias_habiles(date(2026, 6, 23), 5), date(2026, 7, 1))

        # Lunes 27 Jul + 2 días hábiles (salta Mar 28 y Mié 29) -> Jue 30 (1), Vie 31 (2)
        self.assertEqual(sumar_dias_habiles(date(2026, 7, 27), 2), date(2026, 7, 31))

    def test_contar_dias_habiles_transcurridos(self):
        # De Lun 27 Jul a Vie 31 Jul hay 2 días hábiles (Jue 30 y Vie 31)
        self.assertEqual(
            contar_dias_habiles_transcurridos(date(2026, 7, 27), date(2026, 7, 31)),
            2,
        )
        # Fecha anterior o igual devuelve 0
        self.assertEqual(
            contar_dias_habiles_transcurridos(date(2026, 7, 27), date(2026, 7, 27)),
            0,
        )

    def test_calcular_plazo_subsanacion_48h_habiles(self):
        # Viernes 19 Jun 2026 10:30 America/Lima (15:30 UTC) + 48h hábiles (2 días hábiles)
        # Salta Sáb 20 y Dom 21 -> Lun 22 (1), Mar 23 (2) a las 10:30 hora local
        inicio = datetime(2026, 6, 19, 15, 30, tzinfo=dt_timezone.utc)
        limite = calcular_plazo_subsanacion(inicio, horas_habiles=48)
        limite_local = timezone.localtime(limite)
        self.assertEqual(limite_local.date(), date(2026, 6, 23))
        self.assertEqual((limite_local.hour, limite_local.minute), (10, 30))


class ExpedienteModelsTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.ciudadano = User.objects.create_user(
            username='72938471',
            email='m.quispe.m@gmail.com',
            password='password123!',
        )
        self.categoria = Categoria.objects.create(
            nombre='Admisión y traslados',
            grupo_portal=Categoria.GrupoPortal.ADMISION,
        )
        self.unidad = UnidadResponsable.objects.create(nombre='Decanato de la Facultad')
        self.sede = Sede.objects.create(
            unidad_presentacion='Unidad de Trámite Documentario',
            ubicacion='Ciudad Universitaria',
        )
        self.procedimiento = Procedimiento.objects.create(
            codigo='PA51000A49',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=self.categoria,
            unidad_responsable=self.unidad,
            denominacion='Admisión de Titulados o Graduados',
            monto_principal=Decimal('453.00'),
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
            canal_virtual=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
        )
        self.requisito = Requisito.objects.create(
            procedimiento=self.procedimiento,
            orden=1,
            descripcion='Solicitud dirigida al Rector (FUT).',
        )

    def test_expediente_genera_codigo_secuencial_clave_y_fecha_limite(self):
        Feriado.objects.create(
            fecha=date(2026, 6, 24),
            descripcion='Día del Cusco',
            es_local_cusco=True,
        )
        fecha_ingreso = datetime(2026, 6, 23, 15, 0, tzinfo=dt_timezone.utc)

        exp1 = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            sede_recepcion=self.sede,
            dni_administrado='72938471',
            nombre_administrado='Marco Antonio Quispe Mendoza',
            correo_administrado='m.quispe.m@gmail.com',
            monto_pagado=Decimal('453.00'),
            fecha_ingreso=fecha_ingreso,
            declaracion_jurada_aceptada=True,
        )
        exp2 = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='72938471',
            nombre_administrado='Marco Antonio Quispe Mendoza',
            fecha_ingreso=fecha_ingreso,
        )

        self.assertEqual(exp1.numero_expediente, 'EXP-2026-000001')
        self.assertEqual(exp2.numero_expediente, 'EXP-2026-000002')
        self.assertEqual(SecuenciaExpediente.objects.get(anio=2026).ultimo_correlativo, 2)
        self.assertRegex(exp1.clave_seguridad, r'^UNS-[A-Z2-9]{4}-SEC$')
        self.assertNotEqual(exp1.clave_seguridad, exp2.clave_seguridad)
        self.assertEqual(exp1.unidad_actual, self.unidad)
        self.assertEqual(exp1.fecha_limite_legal, date(2026, 7, 1))
        self.assertEqual(exp1.etapa_actual, 1)

    def test_documento_adjunto_subida_folios_validacion_y_cascada(self):
        with TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                exp = Expediente.objects.create(
                    procedimiento=self.procedimiento,
                    solicitante=self.ciudadano,
                    dni_administrado='72938471',
                    nombre_administrado='Marco Antonio Quispe Mendoza',
                    fecha_ingreso=datetime(2026, 6, 23, 15, 0, tzinfo=dt_timezone.utc),
                )
                pdf_file = SimpleUploadedFile(
                    'fut_firmado.pdf',
                    b'%PDF-1.4 contenido prueba',
                    content_type='application/pdf',
                )
                doc = DocumentoAdjunto.objects.create(
                    expediente=exp,
                    requisito=self.requisito,
                    archivo=pdf_file,
                    folio_inicio=1,
                    folio_fin=3,
                )

                self.assertIn(f'expedientes/2026/{exp.numero_expediente}/', doc.archivo.name)
                self.assertEqual(doc.nombre_original, 'fut_firmado.pdf')
                self.assertEqual(doc.tamano_bytes, len(b'%PDF-1.4 contenido prueba'))
                self.assertEqual(doc.rango_folios, 'Folios 001 al 003')

                doc_folio_unico = DocumentoAdjunto(
                    expediente=exp,
                    archivo=pdf_file,
                    folio_inicio=4,
                    folio_fin=4,
                )
                self.assertEqual(doc_folio_unico.rango_folios, 'Folio 004')

                doc_invalido = DocumentoAdjunto(
                    expediente=exp,
                    archivo=pdf_file,
                    folio_inicio=5,
                    folio_fin=2,
                )
                with self.assertRaises(ValidationError):
                    doc_invalido.full_clean()

                # Borrado en cascada al eliminar expediente
                exp.delete()
                self.assertEqual(DocumentoAdjunto.objects.count(), 0)

    def test_trazabilidad_orden_y_validacion_etapa(self):
        exp = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='72938471',
            nombre_administrado='Marco Antonio Quispe Mendoza',
        )
        t1 = TrazabilidadExpediente.objects.create(
            expediente=exp,
            etapa=1,
            estado_resultante=Expediente.EstadoExpediente.REGISTRADO,
            titulo='Registro y Recepción Digital',
            usuario=self.ciudadano,
        )
        t2 = TrazabilidadExpediente.objects.create(
            expediente=exp,
            etapa=2,
            estado_resultante=Expediente.EstadoExpediente.EN_CALIFICACION,
            titulo='Revisión Documental y Foliación',
        )
        self.assertEqual(list(exp.trazabilidad.all()), [t1, t2])

        traza_invalida = TrazabilidadExpediente(
            expediente=exp,
            etapa=6,
            estado_resultante=Expediente.EstadoExpediente.APROBADO,
            titulo='Etapa fuera de rango',
        )
        with self.assertRaises(ValidationError):
            traza_invalida.full_clean()

        exp.delete()
        self.assertEqual(TrazabilidadExpediente.objects.count(), 0)


class ExpedienteAdminTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.superuser = User.objects.create_superuser(
            username='admin_exp',
            email='admin@unsaac.edu.pe',
            password='password123!',
        )
        self.client.force_login(self.superuser)
        self.categoria = Categoria.objects.create(nombre='Admisión y traslados')
        self.unidad = UnidadResponsable.objects.create(nombre='Decanato de la Facultad')
        self.procedimiento = Procedimiento.objects.create(
            codigo='PA51000A49',
            categoria=self.categoria,
            unidad_responsable=self.unidad,
            denominacion='Admisión de Titulados o Graduados',
            monto_principal=Decimal('453.00'),
            plazo_dias_habiles=5,
        )
        self.expediente = Expediente.objects.create(
            procedimiento=self.procedimiento,
            dni_administrado='72938471',
            nombre_administrado='Marco Antonio Quispe Mendoza',
        )
        Feriado.objects.create(fecha=date(2026, 6, 24), descripcion='Día del Cusco', es_local_cusco=True)

    def test_modelos_expediente_registrados_y_vistas_admin_200(self):
        for model in (Feriado, Expediente, DocumentoAdjunto, TrazabilidadExpediente):
            self.assertIn(model, admin.site._registry)

        self.assertIsInstance(admin.site._registry[Expediente], ExpedienteAdmin)
        self.assertIn(DocumentoAdjuntoInline, ExpedienteAdmin.inlines)
        self.assertIn(TrazabilidadExpedienteInline, ExpedienteAdmin.inlines)

        urls = [
            reverse('admin:api_feriado_changelist'),
            reverse('admin:api_expediente_changelist'),
            reverse('admin:api_expediente_change', args=[self.expediente.pk]),
            reverse('admin:api_documentoadjunto_changelist'),
            reverse('admin:api_trazabilidadexpediente_changelist'),
        ]
        for url in urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200, f'Falló vista Admin: {url}')


class AuthDualJWTAndRBACTest(TestCase):
    def setUp(self):
        self.url_registro = reverse('api:auth-ciudadano-registro')
        self.url_login_ciudadano = reverse('api:auth-ciudadano-login')
        self.url_login_personal = reverse('api:auth-personal-login')
        self.url_refresh = reverse('api:auth-refresh')
        self.url_me = reverse('api:auth-me')
        self.url_logout = reverse('api:auth-logout')

        self.unidad_decanato = UnidadResponsable.objects.create(nombre='Decanato de la Facultad')
        self.categoria = Categoria.objects.create(nombre='Admisión y traslados')
        self.procedimiento = Procedimiento.objects.create(
            codigo='PA51000A49',
            categoria=self.categoria,
            unidad_responsable=self.unidad_decanato,
            denominacion='Admisión de Titulados o Graduados',
            monto_principal=Decimal('453.00'),
            plazo_dias_habiles=5,
            canal_virtual=True,
        )

    def test_registro_y_login_ciudadano_con_jwt_y_me(self):
        payload = {
            'tipo_documento': 'D.N.I.',
            'numero_documento': '70123456',
            'nombres': 'Lucía',
            'apellidos': 'Torres Huamán',
            'email': 'lucia.torres@gmail.com',
            'telefono': '984111222',
            'password': 'MiPasswordSegura2026!',
        }
        res_reg = self.client.post(self.url_registro, payload, content_type='application/json')
        self.assertEqual(res_reg.status_code, 201)
        data = res_reg.json()
        self.assertIn('access', data)
        self.assertIn('refresh', data)
        self.assertEqual(data['user']['rol'], 'CIUDADANO')
        self.assertEqual(data['user']['numero_documento'], '70123456')
        self.assertFalse(data['user']['es_personal'])

        # DNI duplicado rechazado
        res_dup = self.client.post(self.url_registro, payload, content_type='application/json')
        self.assertEqual(res_dup.status_code, 400)

        # Login ciudadano con DNI válido
        res_login = self.client.post(
            self.url_login_ciudadano,
            {
                'tipo_documento': 'DNI',
                'numero_documento': '70123456',
                'password': 'MiPasswordSegura2026!',
            },
            content_type='application/json',
        )
        self.assertEqual(res_login.status_code, 200)
        access = res_login.json()['access']
        refresh = res_login.json()['refresh']

        # GET /auth/me sin token -> 401
        self.assertEqual(self.client.get(self.url_me).status_code, 401)

        # GET /auth/me con Bearer token -> 200
        res_me = self.client.get(self.url_me, HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(res_me.status_code, 200)
        self.assertEqual(res_me.json()['nombre_completo'], 'Lucía Torres Huamán')

        # Refresh token -> 200 con nuevo access
        res_ref = self.client.post(
            self.url_refresh,
            {'refresh': refresh},
            content_type='application/json',
        )
        self.assertEqual(res_ref.status_code, 200)
        self.assertIn('access', res_ref.json())

        # Logout autenticado -> 200
        res_out = self.client.post(self.url_logout, HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(res_out.status_code, 200)

    def test_seed_demo_users_idempotente_y_login_personal_vs_ciudadano(self):
        salida = StringIO()
        call_command('seed_demo_users', stdout=salida)
        call_command('seed_demo_users', stdout=salida)

        self.assertEqual(PerfilUsuario.objects.count(), 4)
        evaluador = PerfilUsuario.objects.get(rol=PerfilUsuario.RolUsuario.EVALUADOR)
        self.assertEqual(evaluador.unidad_responsable, self.unidad_decanato)

        # Login ciudadano demo
        res_ciud = self.client.post(
            self.url_login_ciudadano,
            {'numero_documento': '72938471', 'password': 'Ciudadano2026!'},
            content_type='application/json',
        )
        self.assertEqual(res_ciud.status_code, 200)
        self.assertEqual(res_ciud.json()['user']['rol'], 'CIUDADANO')

        # Login operador demo por correo institucional
        res_op = self.client.post(
            self.url_login_personal,
            {'email': 'c.delgado@unsaac.edu.pe', 'password': 'Operador2026!'},
            content_type='application/json',
        )
        self.assertEqual(res_op.status_code, 200)
        self.assertEqual(res_op.json()['user']['rol'], 'OPERADOR')
        self.assertTrue(res_op.json()['user']['es_personal'])

        # Correo no institucional rechazado en login personal
        res_no_inst = self.client.post(
            self.url_login_personal,
            {'email': 'm.quispe.m@gmail.com', 'password': 'Ciudadano2026!'},
            content_type='application/json',
        )
        self.assertEqual(res_no_inst.status_code, 400)

        # Un estudiante/ciudadano con correo @unsaac.edu.pe recibe 403 en portal de personal
        User = get_user_model()
        est_user = User.objects.create_user(
            username='est_unsaac',
            email='231449@unsaac.edu.pe',
            password='Estudiante2026!',
        )
        PerfilUsuario.objects.create(
            user=est_user,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            numero_documento='74556677',
        )
        res_forb = self.client.post(
            self.url_login_personal,
            {'email': '231449@unsaac.edu.pe', 'password': 'Estudiante2026!'},
            content_type='application/json',
        )
        self.assertEqual(res_forb.status_code, 403)

    def test_permisos_rbac_y_propietario_de_expediente(self):
        call_command('seed_demo_users', stdout=StringIO())
        User = get_user_model()
        ciudadano_a = User.objects.get(username='72938471')
        operador = User.objects.get(username='operador_tupa')
        evaluador = User.objects.get(username='evaluador_tupa')
        admin_user = User.objects.get(username='admin_tupa')

        ciudadano_b = User.objects.create_user(username='79998888', password='Password2026!')
        PerfilUsuario.objects.create(
            user=ciudadano_b,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            numero_documento='79998888',
        )

        exp = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=ciudadano_a,
            dni_administrado='72938471',
            nombre_administrado='Marco Antonio Quispe Mendoza',
        )

        req_a = mock.Mock(user=ciudadano_a)
        req_b = mock.Mock(user=ciudadano_b)
        req_op = mock.Mock(user=operador)
        req_ev = mock.Mock(user=evaluador)
        req_adm = mock.Mock(user=admin_user)

        self.assertTrue(IsCiudadano().has_permission(req_a, None))
        self.assertFalse(IsCiudadano().has_permission(req_op, None))

        self.assertFalse(IsPersonalAdministrativo().has_permission(req_a, None))
        self.assertTrue(IsPersonalAdministrativo().has_permission(req_op, None))
        self.assertTrue(IsPersonalAdministrativo().has_permission(req_ev, None))
        self.assertTrue(IsPersonalAdministrativo().has_permission(req_adm, None))

        self.assertFalse(IsEvaluadorOAdmin().has_permission(req_op, None))
        self.assertTrue(IsEvaluadorOAdmin().has_permission(req_ev, None))
        self.assertTrue(IsEvaluadorOAdmin().has_permission(req_adm, None))

        self.assertFalse(IsAdminTupa().has_permission(req_ev, None))
        self.assertTrue(IsAdminTupa().has_permission(req_adm, None))

        owner_perm = IsOwnerExpediente()
        self.assertTrue(owner_perm.has_object_permission(req_a, None, exp))
        self.assertFalse(owner_perm.has_object_permission(req_b, None, exp))
        self.assertTrue(owner_perm.has_object_permission(req_op, None, exp))

        # Admin changelist de PerfilUsuario responde 200
        self.client.force_login(admin_user)
        res_admin = self.client.get(reverse('admin:api_perfilusuario_changelist'))
        self.assertEqual(res_admin.status_code, 200)


class ExpedientesCiudadanosAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        usuarios = get_user_model()
        cls.titular = usuarios.objects.create_user(username='ciudadano-titular')
        cls.otro = usuarios.objects.create_user(username='ciudadano-otro')
        cls.operador = usuarios.objects.create_user(username='operador-expedientes')
        PerfilUsuario.objects.create(user=cls.titular, numero_documento='70000001')
        PerfilUsuario.objects.create(user=cls.otro, numero_documento='70000002')
        PerfilUsuario.objects.create(
            user=cls.operador, numero_documento='70000003', rol=PerfilUsuario.RolUsuario.OPERADOR,
        )
        cls.unidad = UnidadResponsable.objects.create(nombre='Mesa de Partes')
        cls.procedimiento = Procedimiento.objects.create(
            codigo='PA51004007',
            denominacion='Traslado externo',
            categoria=Categoria.objects.create(nombre='Admisión y traslados'),
            unidad_responsable=cls.unidad,
            plazo_dias_habiles=5,
            canal_virtual=True,
        )
        Feriado.objects.create(fecha=date(2026, 12, 21), descripcion='Feriado de prueba')
        cls.observado = Expediente.objects.create(
            solicitante=cls.titular,
            procedimiento=cls.procedimiento,
            dni_administrado='70000001',
            nombre_administrado='Ciudadano Titular',
            correo_administrado='titular@example.com',
            monto_pagado=Decimal('120.00'),
            estado=Expediente.EstadoExpediente.OBSERVADO,
            fecha_ingreso=datetime(2026, 12, 22, 15, tzinfo=dt_timezone.utc),
            fecha_limite_subsanacion=timezone.now() + timedelta(hours=48),
        )
        cls.resuelto = Expediente.objects.create(
            solicitante=cls.titular,
            procedimiento=cls.procedimiento,
            dni_administrado='70000001',
            nombre_administrado='Ciudadano Titular',
            estado=Expediente.EstadoExpediente.APROBADO,
            fecha_ingreso=datetime(2026, 12, 18, 15, tzinfo=dt_timezone.utc),
            fecha_resolucion=datetime(2026, 12, 23, 15, tzinfo=dt_timezone.utc),
        )
        cls.ajeno = Expediente.objects.create(
            solicitante=cls.otro,
            procedimiento=cls.procedimiento,
            dni_administrado='70000002',
            nombre_administrado='Ciudadano Otro',
            estado=Expediente.EstadoExpediente.OBSERVADO,
        )

    def setUp(self):
        self.media = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        cache.clear()
        self.titular_jwt = self._credenciales(self.titular)
        self.otro_jwt = self._credenciales(self.otro)
        self.operador_jwt = self._credenciales(self.operador)
        self.lista_url = reverse('api:mis-solicitudes')
        self.detalle_url = self._detalle(self.observado)
        self.subsanar_url = reverse('api:expediente-subsanar', args=[self.observado.numero_expediente])

    @staticmethod
    def _credenciales(usuario):
        return {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(usuario)}'}

    @staticmethod
    def _detalle(expediente):
        return reverse('api:expediente-detalle', args=[expediente.numero_expediente])

    @staticmethod
    def _pdf(nombre='subsanado.pdf', contenido=b'%PDF-1.7\nDocumento de prueba\n'):
        return SimpleUploadedFile(nombre, contenido, content_type='application/pdf')

    def _documento(self, expediente=None, estado=DocumentoAdjunto.EstadoCalificacion.OBSERVADO):
        return DocumentoAdjunto.objects.create(
            expediente=expediente or self.observado,
            archivo=self._pdf('original.pdf'),
            folio_inicio=1,
            folio_fin=2,
            estado_calificacion=estado,
            observacion_evaluador='Adjunta una copia legible.',
        )

    @staticmethod
    def _url_documento(expediente, documento):
        return reverse('api:expediente-documento', args=[expediente.numero_expediente, documento.pk])

    def test_listado_filtra_titular_grupo_estado_y_mantiene_orden(self):
        self._documento()
        self.assertEqual(self.client.get(self.lista_url).status_code, 401)
        respuesta = self.client.get(self.lista_url, **self.titular_jwt)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('no-store', respuesta.headers['Cache-Control'])
        self.assertEqual(respuesta.json()['count'], 2)
        observado, resuelto = respuesta.json()['results']
        self.assertEqual(observado['numero_expediente'], self.observado.numero_expediente)
        self.assertEqual(observado['procedimiento'], {'codigo': 'PA51004007', 'denominacion': 'Traslado externo'})
        self.assertTrue(observado['requiere_subsanacion'])
        self.assertEqual(observado['resumen_observacion'], 'Adjunta una copia legible.')
        self.assertEqual(observado['plazo_dias_habiles'], 5)
        self.assertEqual(resuelto['numero_expediente'], self.resuelto.numero_expediente)
        self.assertEqual(resuelto['dias_transcurridos'], 2)
        self.assertIsNotNone(resuelto['fecha_resolucion'])
        self.assertFalse(resuelto['requiere_subsanacion'])

        consultas = (
            ({'grupo': 'en_curso'}, self.observado.numero_expediente),
            ({'grupo': 'historial', 'estado': 'APROBADO'}, self.resuelto.numero_expediente),
            ({'estado': 'OBSERVADO'}, self.observado.numero_expediente),
        )
        for parametros, codigo in consultas:
            with self.subTest(parametros=parametros):
                datos = self.client.get(self.lista_url, parametros, **self.titular_jwt).json()
                self.assertEqual([item['numero_expediente'] for item in datos['results']], [codigo])
        for parametros in ({'grupo': 'desconocido'}, {'estado': 'INEXISTENTE'}):
            self.assertEqual(self.client.get(self.lista_url, parametros, **self.titular_jwt).status_code, 400)

        respuesta = self.client.get(self.lista_url, {'grupo': 'historial', 'estado': 'OBSERVADO'}, **self.titular_jwt)
        self.assertEqual(respuesta.json()['results'], [])
        respuesta = self.client.get(self.lista_url, **self.otro_jwt)
        self.assertEqual([item['numero_expediente'] for item in respuesta.json()['results']], [self.ajeno.numero_expediente])
        self.assertEqual(self.client.get(self.lista_url, **self.operador_jwt).json()['results'], [])

    def test_detalle_autoriza_titular_personal_y_consulta_anonima_con_clave(self):
        documento = self._documento()
        TrazabilidadExpediente.objects.create(
            expediente=self.observado,
            etapa=3,
            estado_resultante=Expediente.EstadoExpediente.OBSERVADO,
            titulo='Revisión observada',
            creado_en=self.observado.fecha_ingreso + timedelta(days=1),
        )
        TrazabilidadExpediente.objects.create(
            expediente=self.observado,
            etapa=1,
            estado_resultante=Expediente.EstadoExpediente.REGISTRADO,
            titulo='Registro',
            creado_en=self.observado.fecha_ingreso,
        )
        respuesta = self.client.get(self.detalle_url, **self.titular_jwt)
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertEqual(datos['etapa_actual'], 3)
        self.assertEqual(datos['correo_administrado'], 'titular@example.com')
        self.assertEqual(datos['monto_pagado'], '120.00')
        self.assertEqual(datos['unidad_actual']['nombre'], 'Mesa de Partes')
        self.assertEqual(datos['clave_seguridad'], self.observado.clave_seguridad)
        self.assertEqual([evento['etapa'] for evento in datos['trazabilidad']], [1, 3])
        self.assertTrue(datos['documentos'][0]['url_descarga'].endswith(self._url_documento(self.observado, documento)))
        self.assertNotIn('archivo', datos['documentos'][0])
        self.assertNotContains(respuesta, documento.archivo.name)
        self.assertEqual(self.client.get(self.detalle_url, **self.operador_jwt).status_code, 200)
        self.assertEqual(self.client.get(self.detalle_url, **self.otro_jwt).status_code, 403)
        self.assertEqual(self.client.get(self.detalle_url).status_code, 401)

        consulta = {'clave': f' {self.observado.clave_seguridad.lower()} '}
        self.assertEqual(self.client.get(self.detalle_url, consulta, **self.otro_jwt).status_code, 403)
        respuesta = self.client.get(self.detalle_url, consulta)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIsNone(respuesta.json()['clave_seguridad'])
        self.assertNotIn('?clave=', respuesta.json()['documentos'][0]['url_descarga'])
        self.assertIn('no-store', respuesta.headers['Cache-Control'])
        incorrecta = self.client.get(self.detalle_url, {'clave': 'incorrecta'})
        inexistente = self.client.get('/api/v1/solicitudes/EXP-2026-999999/', {'clave': 'incorrecta'})
        self.assertEqual(incorrecta.status_code, 404)
        self.assertEqual(inexistente.status_code, 404)
        self.assertEqual(incorrecta.json(), inexistente.json())

    def test_consulta_por_clave_limita_intentos_por_expediente(self):
        with mock.patch('api.solicitudes_views.ConsultaPorClaveThrottle.rate', '2/minute'):
            for _ in range(2):
                self.assertEqual(self.client.get(self.detalle_url, {'clave': 'incorrecta'}).status_code, 404)
            self.assertEqual(
                self.client.get(self.detalle_url, {'clave': self.observado.clave_seguridad}).status_code,
                429,
            )
            self.assertEqual(self.client.get(self.detalle_url, **self.titular_jwt).status_code, 200)

    def test_descarga_aplica_el_permiso_al_expediente_y_documento(self):
        documento = self._documento()
        ajeno = self._documento(self.ajeno)
        url = self._url_documento(self.observado, documento)
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, **self.otro_jwt).status_code, 403)
        self.assertEqual(
            self.client.get(self._url_documento(self.observado, ajeno), **self.titular_jwt).status_code,
            404,
        )
        for parametros, cabeceras in (
            ({}, self.titular_jwt),
            ({}, self.operador_jwt),
            ({'clave': self.observado.clave_seguridad}, {}),
        ):
            with self.subTest(parametros=parametros, autenticado=bool(cabeceras)):
                respuesta = self.client.get(url, parametros, **cabeceras)
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn('attachment', respuesta.headers['Content-Disposition'])
                self.assertEqual(respuesta.headers['X-Content-Type-Options'], 'nosniff')
                self.assertIn('no-store', respuesta.headers['Cache-Control'])
                self.assertTrue(b''.join(respuesta.streaming_content).startswith(b'%PDF-'))
        self.assertEqual(self.client.get(f'{settings.MEDIA_URL}{documento.archivo.name}').status_code, 404)

    def test_servicio_media_privado_conserva_acceso_del_admin_autorizado(self):
        from django.contrib.auth.models import AnonymousUser, Permission
        from django.http import Http404
        from django.test import RequestFactory

        from config.urls import descargar_media

        documento = self._documento()
        ruta = documento.archivo.name
        solicitud = RequestFactory().get(f'{settings.MEDIA_URL}{ruta}')
        for usuario in (AnonymousUser(), self.titular):
            solicitud.user = usuario
            with self.assertRaises(Http404):
                descargar_media(solicitud, ruta, self.media)

        administrador = get_user_model().objects.create_user(username='gestor-media', is_staff=True)
        administrador.user_permissions.add(
            Permission.objects.get(content_type__app_label='api', codename='view_documentoadjunto'),
        )
        solicitud.user = administrador
        respuesta = descargar_media(solicitud, ruta, self.media)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('attachment', respuesta.headers['Content-Disposition'])
        respuesta.file_to_stream.close()

        (Path(self.media) / 'archivo-publico.txt').write_text('Contenido público', encoding='utf-8')
        solicitud.user = AnonymousUser()
        respuesta = descargar_media(solicitud, 'archivo-publico.txt', self.media)
        self.assertEqual(b''.join(respuesta.streaming_content), b'Contenido p\xc3\xbablico')
        respuesta.file_to_stream.close()

    def test_solo_titular_puede_subsanar_aun_con_clave(self):
        documento = self._documento()
        self.assertEqual(self.client.post(self.subsanar_url).status_code, 401)
        for actor in (self.otro_jwt, self.operador_jwt):
            respuesta = self.client.post(
                f'{self.subsanar_url}?clave={self.observado.clave_seguridad}',
                {f'documento_{documento.pk}': self._pdf()}, **actor,
            )
            self.assertEqual(respuesta.status_code, 403)
        documento.refresh_from_db()
        self.assertEqual(documento.version, 1)

    def test_subsanar_reemplaza_observado_conserva_conforme_y_registra_evento(self):
        observado = self._documento()
        original = observado.archivo.name
        conforme = self._documento(estado=DocumentoAdjunto.EstadoCalificacion.CONFORME)
        archivo_conforme = conforme.archivo.name
        TrazabilidadExpediente.objects.create(
            expediente=self.observado,
            etapa=3,
            estado_resultante=Expediente.EstadoExpediente.OBSERVADO,
            titulo='Observación técnica',
        )
        respuesta = self.client.post(
            self.subsanar_url,
            {f'documento_{observado.pk}': self._pdf(), 'aclaracion_ciudadano': 'Adjunto copia legible.'},
            **self.titular_jwt,
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        self.assertEqual(respuesta.json()['estado'], Expediente.EstadoExpediente.SUBSANADO)
        self.assertEqual(respuesta.json()['etapa_actual'], 3)
        self.observado.refresh_from_db()
        observado.refresh_from_db()
        conforme.refresh_from_db()
        self.assertEqual(self.observado.aclaracion_ciudadano, 'Adjunto copia legible.')
        self.assertEqual(observado.estado_calificacion, DocumentoAdjunto.EstadoCalificacion.PENDIENTE)
        self.assertEqual(observado.version, 2)
        self.assertNotEqual(observado.archivo.name, original)
        self.assertEqual(observado.nombre_original, 'subsanado.pdf')
        self.assertEqual(observado.tamano_bytes, len(b'%PDF-1.7\nDocumento de prueba\n'))
        self.assertEqual((observado.folio_inicio, observado.folio_fin), (1, 2))
        self.assertTrue(observado.archivo.storage.exists(original))
        self.assertEqual(conforme.estado_calificacion, DocumentoAdjunto.EstadoCalificacion.CONFORME)
        self.assertEqual(conforme.version, 1)
        self.assertEqual(conforme.archivo.name, archivo_conforme)
        evento = self.observado.trazabilidad.last()
        self.assertEqual(evento.estado_resultante, Expediente.EstadoExpediente.SUBSANADO)
        self.assertEqual(evento.usuario, self.titular)
        self.assertEqual(evento.etapa, 3)

        reintento = self.client.post(
            self.subsanar_url, {f'documento_{observado.pk}': self._pdf()}, **self.titular_jwt,
        )
        self.assertEqual(reintento.status_code, 400)
        observado.refresh_from_db()
        self.assertEqual(observado.version, 2)
        self.assertEqual(self.observado.trazabilidad.count(), 2)

    def test_subsanar_rechaza_documentos_ajenos_conformes_y_archivos_invalidos(self):
        observado = self._documento()
        conforme = self._documento(estado=DocumentoAdjunto.EstadoCalificacion.CONFORME)
        ajeno = self._documento(self.ajeno)
        for documento in (ajeno, conforme):
            with self.subTest(documento=documento.pk):
                resultado = self.client.post(
                    self.subsanar_url,
                    {f'documento_{observado.pk}': self._pdf(), f'documento_{documento.pk}': self._pdf()},
                    **self.titular_jwt,
                )
                self.assertEqual(resultado.status_code, 400)
                self.assertIn(f'documento_{documento.pk}', resultado.json())

        campo = f'documento_{observado.pk}'
        valores_invalidos = (
            {},
            {campo: self._pdf('texto.txt')},
            {campo: self._pdf(contenido=b'No es un PDF')},
            {campo: self._pdf(contenido=b'%PDF-' + b'0' * (15 * 1024 * 1024))},
            {campo: [self._pdf(), self._pdf()]},
            {'documento_1234567890123456789': self._pdf()},
        )
        for datos in valores_invalidos:
            self.assertEqual(self.client.post(self.subsanar_url, datos, **self.titular_jwt).status_code, 400)

        observado.refresh_from_db()
        self.observado.refresh_from_db()
        self.assertEqual(observado.version, 1)
        self.assertEqual(self.observado.estado, Expediente.EstadoExpediente.OBSERVADO)
        self.assertEqual(self.observado.trazabilidad.count(), 0)

    def test_subsanar_rechaza_al_vencer_y_si_no_hay_plazo(self):
        documento = self._documento()
        vencimiento = self.observado.fecha_limite_subsanacion
        with mock.patch('api.solicitudes_views.timezone.now', return_value=vencimiento):
            respuesta = self.client.post(
                self.subsanar_url, {f'documento_{documento.pk}': self._pdf()}, **self.titular_jwt,
            )
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('fecha_limite_subsanacion', respuesta.json())

        Expediente.objects.filter(pk=self.observado.pk).update(fecha_limite_subsanacion=None)
        respuesta = self.client.post(
            self.subsanar_url, {f'documento_{documento.pk}': self._pdf()}, **self.titular_jwt,
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertIn('fecha_limite_subsanacion', respuesta.json())

    def test_subsanar_revierte_estado_y_limpia_archivo_si_falla_trazabilidad(self):
        documento = self._documento()
        archivo_original = documento.archivo.name
        ruta = Path(self.media)
        archivos_antes = {archivo.relative_to(ruta) for archivo in ruta.rglob('*') if archivo.is_file()}
        with mock.patch('api.solicitudes_views.TrazabilidadExpediente.objects.create', side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.client.post(
                    self.subsanar_url, {f'documento_{documento.pk}': self._pdf()}, **self.titular_jwt,
                )

        self.observado.refresh_from_db()
        documento.refresh_from_db()
        self.assertEqual(documento.archivo.name, archivo_original)
        self.assertEqual(documento.version, 1)
        self.assertEqual(self.observado.estado, Expediente.EstadoExpediente.OBSERVADO)
        self.assertEqual(
            {archivo.relative_to(ruta) for archivo in ruta.rglob('*') if archivo.is_file()},
            archivos_antes,
        )


class SolicitudVirtualAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('import_tupa', stdout=StringIO())
        cls.usuario = get_user_model().objects.create_user(
            username='ciudadano-solicitante', first_name='María', last_name='Quispe',
        )
        PerfilUsuario.objects.create(user=cls.usuario, numero_documento='70000001')
        cls.pagado = Procedimiento.objects.get(codigo='PA51004007')
        cls.gratuito = Procedimiento.objects.get(codigo='PA510077C8')
        cls.requisitos = list(cls.pagado.requisitos.order_by('orden'))
        cls.primer_campo = f'requisito_{cls.requisitos[0].pk}'
        cls.campo_dni = f'requisito_{cls.requisitos[1].pk}'
        cls.campo_silabos = f'requisito_{cls.requisitos[4].pk}'

    def setUp(self):
        self.media = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.url = reverse('api:solicitud-crear')
        self.jwt = {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(self.usuario)}'}

    @staticmethod
    def _pdf(nombre='requisito.pdf', *, paginas=1, adjunto_bytes=0):
        buffer = BytesIO()
        with PdfWriter() as escritor:
            for _ in range(paginas):
                escritor.add_blank_page(width=100, height=100)
            if adjunto_bytes:
                escritor.add_attachment('anexo.txt', b'0' * adjunto_bytes)
            escritor.write(buffer)
        return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='application/pdf')

    @staticmethod
    def _imagen(nombre='voucher.png', *, formato='PNG', mime='image/png'):
        buffer = BytesIO()
        with Image.new('RGB', (10, 10)) as imagen:
            imagen.save(buffer, format=formato)
        return SimpleUploadedFile(nombre, buffer.getvalue(), content_type=mime)

    def _datos(self, procedimiento=None):
        procedimiento = procedimiento or self.pagado
        datos = {
            'procedimiento_codigo': procedimiento.codigo,
            'dni_administrado': '70000001',
            'nombre_administrado': 'María Quispe',
            'correo_administrado': 'maria@example.com',
            'telefono_administrado': '987654321',
            'carrera_destino': 'Ingeniería Informática',
            'observaciones_solicitante': 'Presentación en línea',
            'declaracion_jurada_aceptada': 'true',
            'firma_simulada_en': timezone.now().isoformat(),
        }
        for requisito in procedimiento.requisitos.order_by('-orden'):
            datos[f'requisito_{requisito.pk}'] = self._pdf()
        if not procedimiento.es_gratuito:
            datos.update(numero_operacion_pago='000125', fecha_pago='2026-12-28', voucher=self._imagen())
        return datos

    def _sin_registros_ni_archivos(self):
        self.assertFalse(Expediente.objects.exists())
        self.assertFalse(DocumentoAdjunto.objects.exists())
        self.assertFalse(TrazabilidadExpediente.objects.exists())
        self.assertFalse(SecuenciaExpediente.objects.exists())
        self.assertFalse(any(ruta.is_file() for ruta in self.media.rglob('*')))

    def _rechaza(self, datos, campo):
        respuesta = self.client.post(self.url, datos, **self.jwt)
        self.assertEqual(respuesta.status_code, 400, respuesta.content)
        self.assertIn(campo, respuesta.json())
        self._sin_registros_ni_archivos()

    def test_registra_traslado_con_pago_folios_y_trazabilidad(self):
        datos = self._datos()
        datos[self.primer_campo] = self._pdf('solicitud.pdf', paginas=3)
        datos[self.campo_dni] = self._imagen('dni.jpg', formato='JPEG', mime='image/jpeg')
        respuesta = self.client.post(self.url, datos, **self.jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)
        self.assertIn('no-store', respuesta['Cache-Control'])
        detalle = respuesta.json()
        expediente = Expediente.objects.get()
        self.assertRegex(detalle['numero_expediente'], r'^EXP-[0-9]{4}-000001$')
        self.assertRegex(detalle['clave_seguridad'], r'^UNS-[A-Z2-9]{4}-SEC$')
        self.assertEqual(expediente.solicitante, self.usuario)
        self.assertEqual(expediente.monto_pagado, self.pagado.monto_principal)
        self.assertEqual(expediente.numero_operacion_pago, '000125')
        self.assertFalse(expediente.voucher_verificado)
        self.assertTrue(expediente.declaracion_jurada_aceptada)
        self.assertIsNotNone(expediente.firma_simulada_en)
        self.assertEqual(expediente.unidad_actual, self.pagado.unidad_responsable)
        limite = sumar_dias_habiles(expediente.fecha_ingreso, self.pagado.plazo_dias_habiles)
        self.assertEqual(detalle['fecha_limite_legal'], limite.isoformat())
        self.assertEqual(detalle['estado'], 'EN_CALIFICACION')
        self.assertEqual(detalle['etapa_actual'], 2)
        self.assertEqual(detalle['total_folios'], 11)
        self.assertEqual(
            [(item['etapa'], item['estado_resultante']) for item in detalle['trazabilidad']],
            [(1, 'REGISTRADO'), (2, 'EN_CALIFICACION')],
        )
        documentos = detalle['documentos']
        self.assertEqual([doc['requisito_id'] for doc in documentos], [r.pk for r in self.requisitos] + [None])
        self.assertEqual(
            [(doc['folio_inicio'], doc['folio_fin']) for doc in documentos],
            [(1, 3)] + [(folio, folio) for folio in range(4, 12)],
        )
        self.assertEqual(documentos[-1]['tipo_adjunto'], 'VOUCHER')
        self.assertEqual(sum(ruta.is_file() for ruta in self.media.rglob('*')), 9)
        descarga = self.client.get(documentos[0]['url_descarga'], **self.jwt)
        self.assertEqual(descarga.status_code, 200)
        self.assertTrue(b''.join(descarga.streaming_content).startswith(b'%PDF-'))
        bandeja = self.client.get(reverse('api:mis-solicitudes'), **self.jwt).json()
        self.assertEqual(bandeja['results'][0]['numero_expediente'], expediente.numero_expediente)

    def test_crea_tramite_gratuito_sin_voucher_y_admite_omitir_requisito_opcional(self):
        requisito = self.gratuito.requisitos.first()
        Requisito.objects.filter(pk=requisito.pk).update(es_obligatorio=False)
        datos = self._datos(self.gratuito)
        datos.pop(f'requisito_{requisito.pk}')
        respuesta = self.client.post(self.url, datos, **self.jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)
        self.assertEqual(respuesta.json()['monto_pagado'], '0.00')
        self.assertEqual(len(respuesta.json()['documentos']), 4)
        self.assertFalse(DocumentoAdjunto.objects.filter(tipo_adjunto='VOUCHER').exists())

    def test_requiere_jwt_y_multipart(self):
        self.assertEqual(self.client.post(self.url, self._datos()).status_code, 401)
        self.assertEqual(self.client.post(self.url, {}, content_type='application/json', **self.jwt).status_code, 415)
        self._sin_registros_ni_archivos()

    def test_rechaza_tramite_presencial_inactivo_o_inexistente(self):
        for codigo in ('PA51000A49', 'INEXISTENTE', self.pagado.codigo):
            with self.subTest(codigo=codigo):
                datos = self._datos()
                datos['procedimiento_codigo'] = codigo
                if codigo == self.pagado.codigo:
                    Procedimiento.objects.filter(pk=self.pagado.pk).update(activo=False)
                self._rechaza(datos, 'procedimiento_codigo')

    def test_exige_declaracion_aceptada_y_valida_contacto_e_identidad(self):
        for campo, valor in (
            ('declaracion_jurada_aceptada', None), ('declaracion_jurada_aceptada', 'false'),
            ('correo_administrado', 'correo-inválido'), ('telefono_administrado', '98765432'),
            ('dni_administrado', '70000002'),
        ):
            with self.subTest(campo=campo, valor=valor):
                datos = self._datos()
                if valor is None:
                    datos.pop(campo)
                else:
                    datos[campo] = valor
                self._rechaza(datos, campo)

    def test_exige_pago_completo_y_archivo_por_requisito_obligatorio(self):
        for campo in ('numero_operacion_pago', 'fecha_pago', 'voucher', self.primer_campo):
            with self.subTest(campo=campo):
                datos = self._datos()
                datos.pop(campo)
                self._rechaza(datos, campo)

    def test_rechaza_archivo_ajeno_duplicado_o_texto_en_lugar_de_archivo(self):
        campo_ajeno = f'requisito_{self.gratuito.requisitos.first().pk}'
        for campo, valor in (
            (campo_ajeno, self._pdf()), (self.primer_campo, [self._pdf(), self._pdf()]),
            (self.primer_campo, 'ruta/al/archivo.pdf'),
        ):
            with self.subTest(campo=campo):
                datos = self._datos()
                datos[campo] = valor
                self._rechaza(datos, campo)

    def test_rechaza_extensiones_mime_y_contenido_invalidos_antes_de_guardar(self):
        casos = (
            (self.campo_dni, self._pdf('documento.txt')),
            (self.campo_dni, self._pdf('documento.exe')),
            (self.primer_campo, self._imagen()),
            (self.campo_dni, SimpleUploadedFile('falso.pdf', b'%PDF-1.7\nFalso', 'application/pdf')),
            (self.campo_dni, SimpleUploadedFile('falso.pdf', b'%PDF-1.7', 'text/plain')),
            (self.campo_dni, self._pdf(paginas=0)),
            ('voucher', SimpleUploadedFile('falso.png', b'\x89PNG\r\n\x1a\nFalso', 'image/png')),
        )
        for campo, archivo in casos:
            with self.subTest(campo=campo, archivo=archivo.name, mime=archivo.content_type):
                datos = self._datos()
                datos[campo] = archivo
                self._rechaza(datos, campo)

    def test_limite_de_15_mb_25_mb_para_silabos_y_10_mb_para_voucher(self):
        for campo, limite in ((self.primer_campo, 15), (self.campo_silabos, 25), ('voucher', 10)):
            with self.subTest(campo=campo):
                datos = self._datos()
                datos[campo] = SimpleUploadedFile('grande.pdf', b'%PDF-' + b'0' * (limite * 1024**2), 'application/pdf')
                self._rechaza(datos, campo)
        datos = self._datos()
        datos[self.campo_silabos] = self._pdf('silabos.pdf', adjunto_bytes=16 * 1024**2)
        respuesta = self.client.post(self.url, datos, **self.jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)

    def test_revierte_base_archivos_y_correlativo_si_falla_el_segundo_evento(self):
        crear_evento = TrazabilidadExpediente.objects.create

        def falla_al_derivar(**datos):
            if datos['etapa'] == 2:
                raise IntegrityError('No se pudo guardar la derivación')
            return crear_evento(**datos)

        with mock.patch.object(TrazabilidadExpediente.objects, 'create', side_effect=falla_al_derivar):
            with self.assertRaises(IntegrityError):
                self.client.post(self.url, self._datos(), **self.jwt)

        self._sin_registros_ni_archivos()
        respuesta = self.client.post(self.url, self._datos(), **self.jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)
        self.assertTrue(respuesta.json()['numero_expediente'].endswith('-000001'))


class CalificacionDictamenZipAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.ciudadano = User.objects.create_user(username='calif-ciudadano')
        cls.operador = User.objects.create_user(username='calif-operador')
        cls.evaluador = User.objects.create_user(username='calif-evaluador')
        cls.admin = User.objects.create_user(username='calif-admin')
        PerfilUsuario.objects.create(
            user=cls.ciudadano,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            numero_documento='73000001',
        )
        PerfilUsuario.objects.create(
            user=cls.operador,
            rol=PerfilUsuario.RolUsuario.OPERADOR,
            numero_documento='73000002',
        )
        PerfilUsuario.objects.create(
            user=cls.evaluador,
            rol=PerfilUsuario.RolUsuario.EVALUADOR,
            numero_documento='73000003',
        )
        PerfilUsuario.objects.create(
            user=cls.admin,
            rol=PerfilUsuario.RolUsuario.ADMIN,
            numero_documento='73000004',
        )
        cls.categoria = Categoria.objects.create(
            nombre='Admisión calificación',
            grupo_portal=Categoria.GrupoPortal.ADMISION,
        )
        cls.unidad = UnidadResponsable.objects.create(
            nombre='Dirección de Admisión',
            sigla='DA',
        )
        cls.procedimiento = Procedimiento.objects.create(
            codigo='PA5100CAL1',
            categoria=cls.categoria,
            unidad_responsable=cls.unidad,
            denominacion='Traslado Externo de Prueba',
            monto_principal=Decimal('120.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            canal_virtual=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
        )
        cls.req_solicitud = Requisito.objects.create(
            procedimiento=cls.procedimiento,
            orden=1,
            descripcion='Solicitud dirigida al Rector.',
        )

    def setUp(self):
        self._media_tmp = TemporaryDirectory()
        self.addCleanup(self._media_tmp.cleanup)
        self._override = override_settings(MEDIA_ROOT=self._media_tmp.name)
        self._override.enable()
        self.addCleanup(self._override.disable)

        self.expediente = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='73000001',
            nombre_administrado='Ciudadano Calificación',
            correo_administrado='ciudadano@unsaac.edu.pe',
            monto_pagado=Decimal('120.00'),
            estado=Expediente.EstadoExpediente.EN_CALIFICACION,
            total_folios=3,
        )
        TrazabilidadExpediente.objects.create(
            expediente=self.expediente,
            etapa=1,
            estado_resultante=Expediente.EstadoExpediente.REGISTRADO,
            titulo='Registro y Recepción Digital',
            usuario=self.ciudadano,
        )
        TrazabilidadExpediente.objects.create(
            expediente=self.expediente,
            etapa=2,
            estado_resultante=Expediente.EstadoExpediente.EN_CALIFICACION,
            titulo='En Calificación',
        )

        self.pdf_bytes = self._crear_pdf_bytes(paginas=2)
        self.png_bytes = self._crear_png_bytes()

        self.doc_req = DocumentoAdjunto.objects.create(
            expediente=self.expediente,
            requisito=self.req_solicitud,
            tipo_adjunto=DocumentoAdjunto.TipoAdjunto.REQUISITO,
            archivo=SimpleUploadedFile('solicitud_traslado.pdf', self.pdf_bytes, 'application/pdf'),
            nombre_original='Solicitud Traslado.pdf',
            tamano_bytes=len(self.pdf_bytes),
            folio_inicio=1,
            folio_fin=2,
        )
        self.doc_voucher = DocumentoAdjunto.objects.create(
            expediente=self.expediente,
            tipo_adjunto=DocumentoAdjunto.TipoAdjunto.VOUCHER,
            archivo=SimpleUploadedFile('voucher_pago.png', self.png_bytes, 'image/png'),
            nombre_original='Voucher Pago.png',
            tamano_bytes=len(self.png_bytes),
            folio_inicio=3,
            folio_fin=3,
        )

    @staticmethod
    def _crear_pdf_bytes(paginas=1):
        salida = BytesIO()
        escritor = PdfWriter()
        for _ in range(paginas):
            escritor.add_blank_page(width=200, height=200)
        escritor.write(salida)
        return salida.getvalue()

    @staticmethod
    def _crear_png_bytes():
        salida = BytesIO()
        Image.new('RGB', (4, 4), color='navy').save(salida, format='PNG')
        return salida.getvalue()

    def _auth(self, user):
        return {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(user)}'}

    def _url_calificar(self, expediente=None, documento=None):
        exp = expediente or self.expediente
        doc = documento or self.doc_req
        return reverse(
            'api:admin-expediente-documento-calificar',
            args=[exp.numero_expediente, doc.pk],
        )

    def _url_marcar(self, expediente=None):
        exp = expediente or self.expediente
        return reverse('api:admin-expediente-marcar-conformes', args=[exp.numero_expediente])

    def _url_restablecer(self, expediente=None):
        exp = expediente or self.expediente
        return reverse('api:admin-expediente-restablecer-calificacion', args=[exp.numero_expediente])

    def _url_dictamen(self, expediente=None):
        exp = expediente or self.expediente
        return reverse('api:admin-expediente-dictamen', args=[exp.numero_expediente])

    def _url_zip(self, expediente=None):
        exp = expediente or self.expediente
        return reverse('api:admin-expediente-descargar-zip', args=[exp.numero_expediente])

    def test_aislamiento_rbac_en_endpoints_de_calificacion_y_zip(self):
        # Anónimo → 401
        self.assertEqual(
            self.client.patch(
                self._url_calificar(),
                {'estado_calificacion': 'CONFORME'},
                content_type='application/json',
            ).status_code,
            401,
        )
        self.assertEqual(self.client.post(self._url_marcar()).status_code, 401)
        self.assertEqual(self.client.post(self._url_restablecer()).status_code, 401)
        self.assertEqual(
            self.client.post(
                self._url_dictamen(),
                {'accion': 'APROBAR'},
                content_type='application/json',
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get(self._url_zip()).status_code, 401)

        # Ciudadano (titular del expediente) → 403 en todos los endpoints admin
        auth_ciu = self._auth(self.ciudadano)
        self.assertEqual(
            self.client.patch(
                self._url_calificar(),
                {'estado_calificacion': 'CONFORME'},
                content_type='application/json',
                **auth_ciu,
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post(self._url_marcar(), **auth_ciu).status_code, 403)
        self.assertEqual(self.client.post(self._url_restablecer(), **auth_ciu).status_code, 403)
        self.assertEqual(
            self.client.post(
                self._url_dictamen(),
                {'accion': 'APROBAR'},
                content_type='application/json',
                **auth_ciu,
            ).status_code,
            403,
        )
        self.assertEqual(self.client.get(self._url_zip(), **auth_ciu).status_code, 403)

        # Personal administrativo (OPERADOR, EVALUADOR, ADMIN) tiene acceso
        for user in (self.operador, self.evaluador, self.admin):
            with self.subTest(rol=user.username):
                res = self.client.patch(
                    self._url_calificar(),
                    {'estado_calificacion': 'CONFORME'},
                    content_type='application/json',
                    **self._auth(user),
                )
                self.assertEqual(res.status_code, 200, res.content)

    def test_calificacion_individual_y_masiva_y_restablecimiento(self):
        auth = self._auth(self.evaluador)

        # OBSERVADO y NO_CUMPLE exigen observacion_evaluador
        for estado in ('OBSERVADO', 'NO_CUMPLE'):
            res_err = self.client.patch(
                self._url_calificar(),
                {'estado_calificacion': estado, 'observacion_evaluador': '   '},
                content_type='application/json',
                **auth,
            )
            self.assertEqual(res_err.status_code, 400)
            self.assertIn('observacion_evaluador', res_err.json())

        # Observar documento con motivo técnico válido
        res_obs = self.client.patch(
            self._url_calificar(),
            {
                'estado_calificacion': 'OBSERVADO',
                'observacion_evaluador': 'Firma ilegible en el folio 2.',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_obs.status_code, 200, res_obs.content)
        self.assertIn('no-store', res_obs['Cache-Control'])
        self.assertEqual(res_obs.json()['estado_calificacion'], 'OBSERVADO')
        self.assertEqual(res_obs.json()['observacion_evaluador'], 'Firma ilegible en el folio 2.')

        # Pasar a CONFORME limpia automáticamente observacion_evaluador
        res_conf = self.client.patch(
            self._url_calificar(),
            {
                'estado_calificacion': 'CONFORME',
                'observacion_evaluador': 'Texto residual que debe limpiarse',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_conf.status_code, 200)
        self.assertEqual(res_conf.json()['estado_calificacion'], 'CONFORME')
        self.assertEqual(res_conf.json()['observacion_evaluador'], '')

        # Documento de otro expediente devuelve 404
        otro_exp = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='73000001',
            nombre_administrado='Otro Expediente',
        )
        self.assertEqual(
            self.client.patch(
                self._url_calificar(expediente=otro_exp, documento=self.doc_req),
                {'estado_calificacion': 'CONFORME'},
                content_type='application/json',
                **auth,
            ).status_code,
            404,
        )

        # Marcar todos conformes en bloque limpia observaciones y registra trazabilidad
        self.client.patch(
            self._url_calificar(documento=self.doc_voucher),
            {'estado_calificacion': 'OBSERVADO', 'observacion_evaluador': 'Número borroso.'},
            content_type='application/json',
            **auth,
        )
        traza_antes = self.expediente.trazabilidad.count()
        res_bloque = self.client.post(self._url_marcar(), **auth)
        self.assertEqual(res_bloque.status_code, 200, res_bloque.content)
        detalle = res_bloque.json()
        self.assertTrue(
            all(
                doc['estado_calificacion'] == 'CONFORME' and doc['observacion_evaluador'] == ''
                for doc in detalle['documentos']
            )
        )
        self.assertTrue(detalle['voucher_verificado'])
        self.assertEqual(self.expediente.trazabilidad.count(), traza_antes + 1)

        # Restablecer calificación vuelve todos los documentos a PENDIENTE
        res_reset = self.client.post(self._url_restablecer(), **auth)
        self.assertEqual(res_reset.status_code, 200, res_reset.content)
        detalle_reset = res_reset.json()
        self.assertTrue(
            all(
                doc['estado_calificacion'] == 'PENDIENTE' and doc['observacion_evaluador'] == ''
                for doc in detalle_reset['documentos']
            )
        )
        self.assertFalse(detalle_reset['voucher_verificado'])

    def test_dictamen_observar_calcula_48h_habiles_y_habilita_subsanacion(self):
        auth_eval = self._auth(self.evaluador)
        auth_ciu = self._auth(self.ciudadano)

        # No permite OBSERVAR si no existe al menos 1 documento OBSERVADO
        res_sin_obs = self.client.post(
            self._url_dictamen(),
            {'accion': 'OBSERVAR'},
            content_type='application/json',
            **auth_eval,
        )
        self.assertEqual(res_sin_obs.status_code, 400)
        self.assertIn('documentos', res_sin_obs.json())

        # Observar 1 documento y emitir dictamen OBSERVAR
        self.client.patch(
            self._url_calificar(documento=self.doc_req),
            {'estado_calificacion': 'OBSERVADO', 'observacion_evaluador': 'Falta firma del decano.'},
            content_type='application/json',
            **auth_eval,
        )
        # Feriado el lunes siguiente para comprobar cálculo de 48h hábiles
        viernes = datetime(2026, 12, 4, 15, 30, tzinfo=dt_timezone.utc)
        Feriado.objects.create(fecha=date(2026, 12, 7), descripcion='Feriado prueba')
        esperado_limite = calcular_plazo_subsanacion(viernes, horas_habiles=48)

        with mock.patch('api.calificacion_views.timezone.now', return_value=viernes):
            res_obs = self.client.post(
                self._url_dictamen(),
                {'accion': 'OBSERVAR', 'comentario': 'Subsanar documento observado en 48h.'},
                content_type='application/json',
                **auth_eval,
            )
        self.assertEqual(res_obs.status_code, 200, res_obs.content)
        datos = res_obs.json()
        self.assertEqual(datos['estado'], 'OBSERVADO')
        self.assertTrue(datos['requiere_subsanacion'])
        self.assertEqual(datos['dictamen_tecnico'], 'Subsanar documento observado en 48h.')

        self.expediente.refresh_from_db()
        self.assertEqual(self.expediente.fecha_limite_subsanacion, esperado_limite)
        self.assertEqual(
            timezone.localtime(self.expediente.fecha_limite_subsanacion).date(),
            date(2026, 12, 9),
        )

        # Con fecha real vigente (ahora), habilitar subsanación inmediata del ciudadano
        self.expediente.estado = Expediente.EstadoExpediente.EN_CALIFICACION
        self.expediente.fecha_limite_subsanacion = None
        self.expediente.save(update_fields=('estado', 'fecha_limite_subsanacion'))

        res_obs_ahora = self.client.post(
            self._url_dictamen(),
            {'accion': 'OBSERVAR'},
            content_type='application/json',
            **auth_eval,
        )
        self.assertEqual(res_obs_ahora.status_code, 200)

        url_subsanar = reverse('api:expediente-subsanar', args=[self.expediente.numero_expediente])
        res_sub = self.client.post(
            url_subsanar,
            {
                f'documento_{self.doc_req.pk}': SimpleUploadedFile(
                    'corregido.pdf',
                    self._crear_pdf_bytes(paginas=1),
                    'application/pdf',
                ),
                'aclaracion_ciudadano': 'Adjunto documento firmado.',
            },
            **auth_ciu,
        )
        self.assertEqual(res_sub.status_code, 200, res_sub.content)
        self.assertEqual(res_sub.json()['estado'], 'SUBSANADO')

    def test_dictamen_aprobar_bloquea_con_documentos_no_conformes_y_finaliza_en_etapa_5(self):
        auth = self._auth(self.evaluador)

        # Pendientes bloquean aprobación
        res_pend = self.client.post(
            self._url_dictamen(),
            {'accion': 'APROBAR'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_pend.status_code, 400)
        self.assertIn('documentos', res_pend.json())

        # Documento OBSERVADO o NO_CUMPLE bloquea aprobación
        self.client.patch(
            self._url_calificar(documento=self.doc_req),
            {'estado_calificacion': 'OBSERVADO', 'observacion_evaluador': 'Incompleto.'},
            content_type='application/json',
            **auth,
        )
        self.client.patch(
            self._url_calificar(documento=self.doc_voucher),
            {'estado_calificacion': 'NO_CUMPLE', 'observacion_evaluador': 'Monto insuficiente.'},
            content_type='application/json',
            **auth,
        )
        res_obs_block = self.client.post(
            self._url_dictamen(),
            {'accion': 'APROBAR'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_obs_block.status_code, 400)

        # Marcar todos conformes y aprobar
        self.expediente.fecha_limite_subsanacion = timezone.now() + timedelta(hours=24)
        self.expediente.save(update_fields=('fecha_limite_subsanacion',))
        self.assertEqual(self.client.post(self._url_marcar(), **auth).status_code, 200)

        res_ok = self.client.post(
            self._url_dictamen(),
            {'accion': 'APROBAR', 'comentario': 'Cumple todos los requisitos del TUPA.'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_ok.status_code, 200, res_ok.content)
        detalle = res_ok.json()
        self.assertEqual(detalle['estado'], 'APROBADO')
        self.assertEqual(detalle['etapa_actual'], 5)
        self.assertIsNotNone(detalle['fecha_resolucion'])
        self.assertIsNone(detalle['fecha_limite_subsanacion'])
        self.assertEqual(detalle['dictamen_tecnico'], 'Cumple todos los requisitos del TUPA.')
        self.assertEqual(detalle['trazabilidad'][-1]['etapa'], 5)
        self.assertEqual(detalle['trazabilidad'][-1]['estado_resultante'], 'APROBADO')

        # Expediente finalizado bloquea cualquier cambio posterior
        self.assertEqual(
            self.client.patch(
                self._url_calificar(),
                {'estado_calificacion': 'PENDIENTE'},
                content_type='application/json',
                **auth,
            ).status_code,
            400,
        )
        self.assertEqual(self.client.post(self._url_marcar(), **auth).status_code, 400)
        self.assertEqual(self.client.post(self._url_restablecer(), **auth).status_code, 400)
        self.assertEqual(
            self.client.post(
                self._url_dictamen(),
                {'accion': 'RECHAZAR', 'comentario': 'Intento posterior'},
                content_type='application/json',
                **auth,
            ).status_code,
            400,
        )

    def test_dictamen_rechazar_exige_comentario_y_registra_etapa_5(self):
        auth = self._auth(self.evaluador)

        res_sin_com = self.client.post(
            self._url_dictamen(),
            {'accion': 'RECHAZAR', 'comentario': '   '},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_sin_com.status_code, 400)
        self.assertIn('comentario', res_sin_com.json())

        res_ok = self.client.post(
            self._url_dictamen(),
            {'accion': 'RECHAZAR', 'comentario': 'No acredita mínimo de 72 créditos aprobados.'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_ok.status_code, 200, res_ok.content)
        detalle = res_ok.json()
        self.assertEqual(detalle['estado'], 'RECHAZADO')
        self.assertEqual(detalle['etapa_actual'], 5)
        self.assertIsNotNone(detalle['fecha_resolucion'])
        self.assertIsNone(detalle['fecha_limite_subsanacion'])
        self.assertEqual(
            detalle['dictamen_tecnico'],
            'No acredita mínimo de 72 créditos aprobados.',
        )
        self.assertEqual(detalle['trazabilidad'][-1]['etapa'], 5)
        self.assertEqual(detalle['trazabilidad'][-1]['estado_resultante'], 'RECHAZADO')

        # Bloquea modificaciones tras rechazo
        self.assertEqual(
            self.client.patch(
                self._url_calificar(),
                {'estado_calificacion': 'CONFORME'},
                content_type='application/json',
                **auth,
            ).status_code,
            400,
        )

    def test_descargar_zip_foliado_aislado_por_expediente(self):
        auth = self._auth(self.operador)

        # Crear otro expediente con otro documento para verificar aislamiento
        otro_exp = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='73000001',
            nombre_administrado='Expediente Ajeno',
        )
        DocumentoAdjunto.objects.create(
            expediente=otro_exp,
            tipo_adjunto=DocumentoAdjunto.TipoAdjunto.ANEXO,
            archivo=SimpleUploadedFile('secreto_ajeno.pdf', b'%PDF-1.4\najeno', 'application/pdf'),
            nombre_original='Secreto Ajeno.pdf',
            tamano_bytes=14,
            folio_inicio=1,
            folio_fin=1,
        )

        res = self.client.get(self._url_zip(), **auth)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/zip')
        self.assertIn('attachment;', res['Content-Disposition'])
        self.assertIn(f'{self.expediente.numero_expediente}_foliado.zip', res['Content-Disposition'])
        self.assertIn('no-store', res['Cache-Control'])

        contenido = b''.join(res.streaming_content)
        with zipfile.ZipFile(BytesIO(contenido), 'r') as zf:
            nombres = zf.namelist()
            self.assertEqual(
                nombres,
                [
                    '01_folios_1-2_solicitud_traslado.pdf',
                    '02_folio_3_voucher_pago.png',
                ],
            )
            self.assertEqual(zf.read(nombres[0]), self.pdf_bytes)
            self.assertEqual(zf.read(nombres[1]), self.png_bytes)

        # Expediente sin documentos adjuntos devuelve 404
        exp_vacio = Expediente.objects.create(
            procedimiento=self.procedimiento,
            solicitante=self.ciudadano,
            dni_administrado='73000001',
            nombre_administrado='Expediente Sin Adjuntos',
        )
        res_vacio = self.client.get(self._url_zip(expediente=exp_vacio), **auth)
        self.assertEqual(res_vacio.status_code, 404)

