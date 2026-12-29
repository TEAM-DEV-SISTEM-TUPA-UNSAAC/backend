from decimal import Decimal

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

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
