from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from pypdf import PdfWriter
from rest_framework_simplejwt.tokens import AccessToken

from .models import (
    Categoria,
    DocumentoAdjunto,
    Expediente,
    Feriado,
    PerfilUsuario,
    Procedimiento,
    Sede,
    TrazabilidadExpediente,
    UnidadResponsable,
)


class AdminExpedientesAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        usuarios = get_user_model()
        cls.ciudadano = usuarios.objects.create_user(
            username='ciudadano-admin-test',
            first_name='Lucía',
            last_name='Torres Huamán',
        )
        cls.operador = usuarios.objects.create_user(
            username='operador-admin-test',
            email='operador@unsaac.edu.pe',
            first_name='Carmen',
            last_name='Delgado',
        )
        cls.evaluador = usuarios.objects.create_user(
            username='evaluador-admin-test',
            email='evaluador@unsaac.edu.pe',
            first_name='Luis',
            last_name='Paredes',
        )
        cls.admin = usuarios.objects.create_user(
            username='admin-tupa-test',
            email='admin@unsaac.edu.pe',
            first_name='Sofía',
            last_name='Quispe',
        )

        PerfilUsuario.objects.create(
            user=cls.ciudadano,
            numero_documento='72938471',
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
        )
        PerfilUsuario.objects.create(
            user=cls.operador,
            numero_documento='40000001',
            rol=PerfilUsuario.RolUsuario.OPERADOR,
        )
        PerfilUsuario.objects.create(
            user=cls.evaluador,
            numero_documento='40000002',
            rol=PerfilUsuario.RolUsuario.EVALUADOR,
        )
        PerfilUsuario.objects.create(
            user=cls.admin,
            numero_documento='40000003',
            rol=PerfilUsuario.RolUsuario.ADMIN,
        )

        cls.categoria = Categoria.objects.create(nombre='Admisión y Traslados')
        cls.unidad_admision = UnidadResponsable.objects.create(
            nombre='Dirección General de Admisión',
            sigla='DGA',
        )
        cls.unidad_grados = UnidadResponsable.objects.create(
            nombre='Unidad de Grados y Títulos',
            sigla='UGT',
        )

        cls.sede_central = Sede.objects.create(
            unidad_presentacion='Mesa de Partes Central',
            ubicacion='Ciudad Universitaria Perayoc - Cusco',
            direccion='Av. de la Cultura 733',
            es_filial=False,
        )
        cls.sede_filial = Sede.objects.create(
            unidad_presentacion='Filial Sicuani',
            ubicacion='Sicuani - Canchis',
            direccion='Av. Confederación s/n',
            es_filial=True,
        )

        # Trámite con Silencio Positivo (10 días hábiles)
        cls.proc_positivo = Procedimiento.objects.create(
            codigo='PA51004007',
            denominacion='Traslado Externo Nacional',
            categoria=cls.categoria,
            unidad_responsable=cls.unidad_admision,
            monto_principal=Decimal('450.00'),
            es_gratuito=False,
            plazo_dias_habiles=10,
            canal_virtual=True,
            modalidad=Procedimiento.ModalidadAtencion.MIXTO,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
        )
        # Trámite exclusivamente presencial (Silencio Negativo, 5 días hábiles)
        cls.proc_presencial = Procedimiento.objects.create(
            codigo='PA51000A49',
            denominacion='Autenticación de Certificados Originales',
            categoria=cls.categoria,
            unidad_responsable=cls.unidad_grados,
            monto_principal=Decimal('35.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            canal_virtual=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
        )
        # Trámite gratuito presencial
        cls.proc_gratuito = Procedimiento.objects.create(
            codigo='PE5100FREE',
            denominacion='Constancia Gratuita de Trámite',
            categoria=cls.categoria,
            unidad_responsable=cls.unidad_grados,
            monto_principal=Decimal('0.00'),
            es_gratuito=True,
            plazo_dias_habiles=3,
            canal_virtual=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NO_APLICA,
        )

        # Feriado el miércoles 2026-07-08 para validar cálculo con feriados
        Feriado.objects.create(fecha=date(2026, 7, 8), descripcion='Feriado institucional')

        # Fecha de referencia para tests de alertas: 2026-07-16 (jueves)
        # 1) Positivo crítico al 90% (ingresado el 2026-07-02 -> 9 días hábiles al 2026-07-16, vence 2026-07-17)
        cls.exp_critico_90 = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            solicitante=cls.ciudadano,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='72938471',
            nombre_administrado='Sofía Valderrama Ochoa',
            correo_administrado='sofia@example.com',
            estado=Expediente.EstadoExpediente.EN_CALIFICACION,
            fecha_ingreso=datetime(2026, 7, 2, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 17),
            unidad_actual=cls.unidad_admision,
            total_folios=6,
        )
        # 2) Positivo ya vencido (ingresado 2026-06-29, venció 2026-07-14)
        cls.exp_critico_vencido = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
            sede_recepcion=cls.sede_filial,
            dni_administrado='70112233',
            nombre_administrado='Renato Páucar Alarcón',
            estado=Expediente.EstadoExpediente.OBSERVADO,
            fecha_ingreso=datetime(2026, 6, 29, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 14),
            unidad_actual=cls.unidad_admision,
            total_folios=4,
        )
        # 3) Positivo holgado (ingresado 2026-07-13 -> 3 días hábiles al 2026-07-16, 30%, vence 2026-07-27)
        cls.exp_positivo_normal = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='70445566',
            nombre_administrado='Marco Quispe Mendoza',
            estado=Expediente.EstadoExpediente.EN_CALIFICACION,
            fecha_ingreso=datetime(2026, 7, 13, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 27),
            unidad_actual=cls.unidad_admision,
            total_folios=5,
        )
        # 4) Positivo ya APROBADO (no debe aparecer en alertas críticas aunque fecha_limite haya pasado)
        cls.exp_positivo_aprobado = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='70998877',
            nombre_administrado='Karina Tapayuri Sullca',
            estado=Expediente.EstadoExpediente.APROBADO,
            fecha_ingreso=datetime(2026, 6, 25, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 10),
            fecha_resolucion=datetime(2026, 7, 9, 16, 0, tzinfo=dt_timezone.utc),
            unidad_actual=cls.unidad_admision,
            total_folios=5,
        )
        # 5) Negativo vencido (NO es Silencio Positivo -> no debe disparar alerta crítica de S.P.)
        cls.exp_negativo_vencido = Expediente.objects.create(
            procedimiento=cls.proc_presencial,
            canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
            sede_recepcion=cls.sede_central,
            dni_administrado='70778899',
            nombre_administrado='Elena Bustamante Paredes',
            estado=Expediente.EstadoExpediente.EN_CALIFICACION,
            fecha_ingreso=datetime(2026, 7, 1, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 9),
            unidad_actual=cls.unidad_grados,
            total_folios=3,
        )

    def setUp(self):
        self.media = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.ciudadano_jwt = self._auth(self.ciudadano)
        self.operador_jwt = self._auth(self.operador)
        self.evaluador_jwt = self._auth(self.evaluador)
        self.admin_jwt = self._auth(self.admin)

        self.list_url = reverse('api:admin-expedientes-list')
        self.alertas_url = reverse('api:admin-alertas-criticas')
        self.sedes_url = reverse('api:admin-sedes-list')
        self.presencial_url = reverse('api:admin-expediente-presencial')

    @staticmethod
    def _auth(usuario):
        return {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(usuario)}'}

    @staticmethod
    def _pdf(nombre='digitalizado.pdf', paginas=2):
        buffer = BytesIO()
        with PdfWriter() as writer:
            for _ in range(paginas):
                writer.add_blank_page(width=200, height=200)
            writer.write(buffer)
        return SimpleUploadedFile(nombre, buffer.getvalue(), content_type='application/pdf')

    def test_rbac_restringe_endpoints_admin_a_personal_autorizado(self):
        rutas_get = (self.list_url, self.alertas_url, self.sedes_url)
        for url in rutas_get:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 401)
                self.assertEqual(self.client.get(url, **self.ciudadano_jwt).status_code, 403)
                for actor in (self.operador_jwt, self.evaluador_jwt, self.admin_jwt):
                    self.assertEqual(self.client.get(url, **actor).status_code, 200)

        self.assertEqual(self.client.post(self.presencial_url, {}).status_code, 401)
        self.assertEqual(
            self.client.post(self.presencial_url, {}, **self.ciudadano_jwt).status_code,
            403,
        )

    @mock.patch('api.admin_expedientes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_bandeja_admin_soporta_busqueda_sin_tildes_y_filtros_combinados(self, _mock_hoy):
        # Búsqueda sin tildes por nombre del administrado
        res_q = self.client.get(self.list_url, {'q': 'sofia valderrama'}, **self.operador_jwt)
        self.assertEqual(res_q.status_code, 200)
        self.assertIn('no-store', res_q['Cache-Control'])
        self.assertEqual(
            [item['numero_expediente'] for item in res_q.json()['results']],
            [self.exp_critico_90.numero_expediente],
        )

        # Búsqueda por DNI y por código de procedimiento
        res_dni = self.client.get(self.list_url, {'q': '70112233'}, **self.operador_jwt)
        self.assertEqual(
            [item['numero_expediente'] for item in res_dni.json()['results']],
            [self.exp_critico_vencido.numero_expediente],
        )

        # Filtro por unidad + canal + estado
        res_combo = self.client.get(
            self.list_url,
            {
                'unidad': self.unidad_grados.pk,
                'canal': 'presencial',
                'estado': 'EN_CALIFICACION',
            },
            **self.operador_jwt,
        )
        self.assertEqual(res_combo.status_code, 200)
        self.assertEqual(
            [item['numero_expediente'] for item in res_combo.json()['results']],
            [self.exp_negativo_vencido.numero_expediente],
        )

        # Filtro por código de procedimiento y rango de fechas
        res_fechas = self.client.get(
            self.list_url,
            {
                'procedimiento': 'pa51004007',
                'fecha_desde': '2026-07-10',
                'fecha_hasta': '2026-07-15',
            },
            **self.operador_jwt,
        )
        self.assertEqual(res_fechas.status_code, 200)
        self.assertEqual(
            [item['numero_expediente'] for item in res_fechas.json()['results']],
            [self.exp_positivo_normal.numero_expediente],
        )

        # Filtro solo_criticos=true devuelve únicamente los críticos ordenados por urgencia
        res_criticos = self.client.get(
            self.list_url,
            {'solo_criticos': 'true'},
            **self.operador_jwt,
        )
        self.assertEqual(res_criticos.status_code, 200)
        codigos_criticos = [item['numero_expediente'] for item in res_criticos.json()['results']]
        self.assertEqual(
            codigos_criticos,
            [self.exp_critico_vencido.numero_expediente, self.exp_critico_90.numero_expediente],
        )

        # Rango de fechas inválido y estado inválido -> 400
        self.assertEqual(
            self.client.get(
                self.list_url,
                {'fecha_desde': '2026-07-20', 'fecha_hasta': '2026-07-10'},
                **self.operador_jwt,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(self.list_url, {'canal': 'TELEFONO'}, **self.operador_jwt).status_code,
            400,
        )

    @mock.patch('api.admin_expedientes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_alertas_criticas_detecta_solo_silencio_positivo_en_riesgo(self, _mock_hoy):
        respuesta = self.client.get(self.alertas_url, **self.evaluador_jwt)
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('no-store', respuesta['Cache-Control'])
        datos = respuesta.json()

        self.assertEqual(datos['count'], 2)
        self.assertEqual(datos['proximo_vencimiento'], '2026-07-14')
        self.assertEqual(
            [item['numero_expediente'] for item in datos['results']],
            [self.exp_critico_vencido.numero_expediente, self.exp_critico_90.numero_expediente],
        )

        vencido, en_riesgo = datos['results']
        self.assertTrue(vencido['es_alerta_critica'])
        self.assertEqual(vencido['nivel_urgencia'], 'VENCIDO')
        self.assertLess(vencido['dias_restantes'], 0)
        self.assertIn('Plazo vencido', vencido['motivo_alerta'])

        self.assertTrue(en_riesgo['es_alerta_critica'])
        self.assertEqual(en_riesgo['nivel_urgencia'], 'CRITICO')
        self.assertEqual(en_riesgo['dias_transcurridos'], 9)
        self.assertEqual(en_riesgo['porcentaje_plazo'], 90)
        self.assertEqual(en_riesgo['dias_restantes'], 1)
        self.assertTrue(en_riesgo['motivo_alerta'])

    def test_listado_sedes_ordena_sede_central_antes_que_filiales(self):
        respuesta = self.client.get(self.sedes_url, **self.operador_jwt)
        self.assertEqual(respuesta.status_code, 200)
        sedes = respuesta.json()
        self.assertEqual(len(sedes), 2)
        self.assertFalse(sedes[0]['es_filial'])
        self.assertEqual(sedes[0]['id'], self.sede_central.pk)
        self.assertTrue(sedes[1]['es_filial'])
        self.assertEqual(sedes[1]['id'], self.sede_filial.pk)

    def test_registro_presencial_crea_expediente_con_pdf_vincula_perfil_y_habilita_consulta_rapida(self):
        payload = {
            'procedimiento_codigo': self.proc_presencial.codigo,
            'dni_administrado': '72938471',
            'nombre_administrado': 'Lucía Torres Huamán',
            'correo_administrado': 'lucia@example.com',
            'telefono_administrado': '984112233',
            'sede_recepcion_id': self.sede_filial.pk,
            'total_folios': 12,
            'numero_operacion_pago': 'BN-990123',
            'fecha_pago': '2026-07-16',
            'archivo_digitalizado': self._pdf('solicitud_y_anexos.pdf', paginas=3),
        }
        respuesta = self.client.post(self.presencial_url, payload, **self.operador_jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)
        self.assertIn('no-store', respuesta['Cache-Control'])
        datos = respuesta.json()

        self.assertEqual(datos['canal_ingreso'], 'PRESENCIAL')
        self.assertEqual(datos['estado'], 'EN_CALIFICACION')
        self.assertEqual(datos['total_folios'], 12)
        self.assertEqual(datos['monto_pagado'], '35.00')
        self.assertTrue(datos['voucher_verificado'])
        self.assertEqual(datos['sede_recepcion']['id'], self.sede_filial.pk)
        self.assertTrue(datos['clave_seguridad'])
        self.assertEqual(len(datos['documentos']), 1)
        self.assertEqual(datos['documentos'][0]['folio_inicio'], 1)
        self.assertEqual(datos['documentos'][0]['folio_fin'], 3)
        self.assertEqual(len(datos['trazabilidad']), 2)

        expediente = Expediente.objects.get(numero_expediente=datos['numero_expediente'])
        self.assertEqual(expediente.solicitante, self.ciudadano)
        self.assertEqual(expediente.asignado_a, self.operador)
        self.assertEqual(expediente.sede_recepcion, self.sede_filial)
        self.assertEqual(expediente.trazabilidad.first().usuario, self.operador)

        # Inmediatamente consultable en Consulta Rápida pública con el número y clave del ticket
        consulta = self.client.post(
            reverse('api:expediente-consulta-rapida'),
            {
                'numero_expediente': datos['numero_expediente'],
                'clave_seguridad': datos['clave_seguridad'],
            },
            content_type='application/json',
        )
        self.assertEqual(consulta.status_code, 200, consulta.content)
        self.assertEqual(consulta.json()['numero_expediente'], datos['numero_expediente'])

    def test_registro_presencial_sin_pdf_y_sin_cuenta_ciudadana(self):
        payload = {
            'procedimiento_codigo': self.proc_gratuito.codigo,
            'dni_administrado': '00000042',
            'nombre_administrado': 'Pedro Mamani Condori',
            'sede_recepcion_id': self.sede_central.pk,
            'total_folios': 2,
        }
        respuesta = self.client.post(self.presencial_url, payload, **self.operador_jwt)
        self.assertEqual(respuesta.status_code, 201, respuesta.content)
        datos = respuesta.json()
        self.assertEqual(datos['monto_pagado'], '0.00')
        self.assertEqual(datos['documentos'], [])
        expediente = Expediente.objects.get(numero_expediente=datos['numero_expediente'])
        self.assertIsNone(expediente.solicitante)

    def test_registro_presencial_rechaza_pdf_invalido_y_datos_erroneos_sin_huerfanos(self):
        conteo_inicial = Expediente.objects.count()
        casos = (
            {
                'procedimiento_codigo': 'NOEXISTE',
                'dni_administrado': '70000001',
                'nombre_administrado': 'Juan Pérez',
                'sede_recepcion_id': self.sede_central.pk,
                'total_folios': 1,
            },
            {
                'procedimiento_codigo': self.proc_presencial.codigo,
                'dni_administrado': '70000001',
                'nombre_administrado': 'Juan Pérez',
                'sede_recepcion_id': self.sede_central.pk,
                'total_folios': 0,
            },
            {
                'procedimiento_codigo': self.proc_presencial.codigo,
                'dni_administrado': '70000001',
                'nombre_administrado': 'Juan Pérez',
                'sede_recepcion_id': self.sede_central.pk,
                'total_folios': 4,
                'archivo_digitalizado': SimpleUploadedFile(
                    'falso.txt', b'no es un pdf', content_type='text/plain',
                ),
            },
            {
                'procedimiento_codigo': self.proc_presencial.codigo,
                'dni_administrado': '70000001',
                'nombre_administrado': 'Juan Pérez',
                'sede_recepcion_id': self.sede_central.pk,
                'total_folios': 4,
                'archivo_digitalizado': SimpleUploadedFile(
                    'roto.pdf', b'%PDF-1.7\ncorrupto', content_type='application/pdf',
                ),
            },
        )

        for datos in casos:
            with self.subTest(datos=datos):
                res = self.client.post(self.presencial_url, datos, **self.operador_jwt)
                self.assertEqual(res.status_code, 400)

        self.assertEqual(Expediente.objects.count(), conteo_inicial)
        self.assertFalse(any(ruta.is_file() for ruta in self.media.rglob('*')))
