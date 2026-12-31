from datetime import date, datetime, timedelta, timezone
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

from .models import (
    Categoria, DocumentoAdjunto, Expediente, Feriado, PerfilUsuario, Procedimiento,
    TrazabilidadExpediente, UnidadResponsable,
)


class ConsultaRapidaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        unidad = UnidadResponsable.objects.create(nombre='Mesa de Partes', sigla='MP')
        procedimiento = Procedimiento.objects.create(
            codigo='PA51004007', denominacion='Traslado externo', unidad_responsable=unidad,
            categoria=Categoria.objects.create(nombre='Admisión'), plazo_dias_habiles=5,
        )
        Feriado.objects.create(fecha=date(2026, 7, 28), descripcion='Fiestas Patrias')
        cls.expediente = Expediente.objects.create(
            procedimiento=procedimiento,
            numero_expediente='EXP-2026-000001', clave_seguridad='UNS-9284-SEC',
            fecha_ingreso=datetime(2026, 7, 27, 15, tzinfo=timezone.utc),
            dni_administrado='70000001', nombre_administrado='María Quispe',
            correo_administrado='ciudadana@example.com',
            estado=Expediente.EstadoExpediente.OBSERVADO, total_folios=3,
        )
        for etapa, estado in ((3, 'OBSERVADO'), (1, 'REGISTRADO'), (2, 'EN_CALIFICACION')):
            TrazabilidadExpediente.objects.create(
                expediente=cls.expediente, etapa=etapa, estado_resultante=estado,
                titulo='Evento de prueba', creado_en=cls.expediente.fecha_ingreso + timedelta(hours=etapa - 1),
            )
        for inicio, fin in ((3, 3), (1, 2)):
            DocumentoAdjunto.objects.create(
                expediente=cls.expediente, archivo='expedientes/2026/interno.pdf',
                nombre_original=f'requisito-{inicio}.pdf', tamano_bytes=125,
                folio_inicio=inicio, folio_fin=fin, observacion_evaluador='Revisión interna',
            )

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = reverse('api:expediente-consulta-rapida')
        self.datos = {
            'numero_expediente': self.expediente.numero_expediente,
            'clave_seguridad': self.expediente.clave_seguridad,
        }

    def _consultar(self, **cambios):
        return self.client.post(self.url, self.datos | cambios, content_type='application/json')

    def test_consulta_anonima_normaliza_credenciales_y_devuelve_seguimiento(self):
        respuesta = self._consultar(
            numero_expediente=' exp - 2026 - 000001 ', clave_seguridad=' uns-9284- sec ',
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        self.assertIn('no-store', respuesta['Cache-Control'])
        datos = respuesta.json()
        self.assertEqual(datos['numero_expediente'], self.expediente.numero_expediente)
        self.assertEqual(datos['estado'], 'OBSERVADO')
        self.assertEqual(datos['etapa_actual'], 3)
        self.assertEqual(datos['unidad_actual']['sigla'], 'MP')
        self.assertEqual(datos['plazo_dias_habiles'], 5)
        self.assertEqual(datos['fecha_limite_legal'], '2026-08-04')
        self.assertEqual(datos['total_folios'], 3)
        self.assertEqual([paso['etapa'] for paso in datos['timeline']], [1, 2, 3, 4, 5])
        self.assertEqual(
            [paso['estado'] for paso in datos['timeline']],
            ['COMPLETADA', 'COMPLETADA', 'ACTUAL', 'PENDIENTE', 'PENDIENTE'],
        )
        self.assertEqual(datos['timeline'][2]['fecha'], '2026-07-27T12:00:00-05:00')
        self.assertIsNone(datos['timeline'][3]['fecha'])
        self.assertEqual(
            [(doc['folio_inicio'], doc['folio_fin']) for doc in datos['documentos']], [(1, 2), (3, 3)],
        )
        self.assertNotIn('clave_seguridad', datos)
        self.assertNotIn('dni_administrado', datos)
        self.assertNotIn('correo_administrado', datos)
        self.assertNotIn('observacion_evaluador', datos['documentos'][0])
        url_descarga = datos['documentos'][0]['url_descarga']
        self.assertNotIn('clave=', url_descarga)
        self.assertEqual(self.client.get(url_descarga).status_code, 401)

    def test_clave_invalida_y_expediente_inexistente_son_indistinguibles(self):
        incorrecta = self._consultar(clave_seguridad='UNS-1111-SEC')
        inexistente = self._consultar(numero_expediente='EXP-2026-999999')
        incompleta = self.client.post(
            self.url, {'numero_expediente': self.expediente.numero_expediente}, content_type='application/json',
        )
        self.assertEqual((incorrecta.status_code, inexistente.status_code, incompleta.status_code), (404, 404, 400))
        self.assertEqual(incorrecta.json(), inexistente.json())
        self.assertEqual(incorrecta.json(), incompleta.json())

    def test_consultas_get_y_post_comparten_el_limite_del_expediente(self):
        detalle = reverse('api:expediente-detalle', args=[self.expediente.numero_expediente])
        with mock.patch('api.solicitudes_views.ConsultaPorClaveThrottle.rate', '2/minute'):
            self.assertEqual(self.client.get(detalle, {'clave': 'incorrecta'}).status_code, 404)
            respuesta = self._consultar(numero_expediente='exp-2026- 000001', clave_seguridad='incorrecta')
            self.assertEqual(respuesta.status_code, 404)
            self.assertEqual(self._consultar().status_code, 429)

    def test_usa_fechas_registradas_y_completa_el_timeline_al_resolver(self):
        resolucion = self.expediente.fecha_ingreso + timedelta(days=8)
        Expediente.objects.filter(pk=self.expediente.pk).update(
            estado=Expediente.EstadoExpediente.APROBADO, fecha_resolucion=resolucion,
        )
        respuesta = self._consultar()
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        datos = respuesta.json()
        self.assertEqual(datos['etapa_actual'], 5)
        self.assertEqual([paso['estado'] for paso in datos['timeline']], ['COMPLETADA'] * 5)
        self.assertIsNone(datos['timeline'][3]['fecha'])
        self.assertEqual(datos['timeline'][4]['fecha'], datos['fecha_resolucion'])


class ReniecSimuladoTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        usuarios = get_user_model()
        cls.titular = usuarios.objects.create_user(
            username='titular-reniec', first_name='María José', last_name='Álvarez Quispe',
        )
        cls.otro = usuarios.objects.create_user(username='otro-ciudadano')
        cls.operador = usuarios.objects.create_user(username='operador-reniec')
        PerfilUsuario.objects.create(user=cls.titular, numero_documento='00876543')
        PerfilUsuario.objects.create(user=cls.operador, numero_documento='90000000', rol=PerfilUsuario.RolUsuario.OPERADOR)

    def _consultar(self, dni, usuario=None):
        url = reverse('api:reniec-simulado', args=[dni])
        credencial = {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(usuario)}'} if usuario else {}
        return self.client.get(url, **credencial)

    def test_requiere_jwt_y_valida_ocho_digitos_ascii(self):
        self.assertEqual(self._consultar('00876543').status_code, 401)
        for dni in ('1234567', '123456789', '1234567x', '１２３４５６７８'):
            with self.subTest(dni=dni):
                respuesta = self._consultar(dni, self.titular)
                self.assertEqual(respuesta.status_code, 400)
                self.assertIn('dni', respuesta.json())

    def test_devuelve_datos_del_perfil_al_titular_y_al_operador(self):
        esperado = {
            'validado': True, 'modo': 'simulacion', 'dni': '00876543',
            'nombres': 'María José', 'apellidos': 'Álvarez Quispe',
        }
        for usuario in (self.titular, self.operador):
            with self.subTest(usuario=usuario.username):
                respuesta = self._consultar('00876543', usuario)
                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(respuesta.json(), esperado)
                self.assertIn('no-store', respuesta['Cache-Control'])

    def test_dni_desconocido_y_perfil_ajeno_reciben_datos_simulados_estables(self):
        respuesta = self._consultar('00000001', self.titular)
        self.assertEqual(respuesta.status_code, 200)
        datos_demo = respuesta.json()
        self.assertEqual(self._consultar('00000001', self.operador).json(), datos_demo)
        self.assertEqual(datos_demo['dni'], '00000001')
        self.assertIs(datos_demo['validado'], True)
        self.assertEqual(datos_demo['modo'], 'simulacion')
        self.assertTrue(datos_demo['nombres'] and datos_demo['apellidos'])

        ajeno = self._consultar('00876543', self.otro)
        self.assertEqual(ajeno.status_code, 200)
        self.assertEqual(ajeno.json(), self._consultar('00876543', self.otro).json())
        self.assertNotEqual(ajeno.json()['nombres'], self.titular.first_name)
        self.assertNotEqual(ajeno.json()['apellidos'], self.titular.last_name)
