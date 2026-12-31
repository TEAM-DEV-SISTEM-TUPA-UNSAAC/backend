import csv
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

from .admin_reportes_views import CSV_COLUMNAS_REPORTE, sanitizar_celda_csv
from .models import (
    Categoria,
    Expediente,
    Feriado,
    PerfilUsuario,
    Procedimiento,
    TrazabilidadExpediente,
    UnidadResponsable,
)


class AdminReportesAuditoriaCsvAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        usuarios = get_user_model()
        cls.ciudadano = usuarios.objects.create_user(
            username='ciudadano-rep-test',
            first_name='Lucía',
            last_name='Torres',
        )
        cls.operador = usuarios.objects.create_user(
            username='operador-rep-test',
            email='operador.rep@unsaac.edu.pe',
            first_name='Carmen',
            last_name='Delgado',
        )
        cls.evaluador = usuarios.objects.create_user(
            username='evaluador-rep-test',
            email='evaluador.rep@unsaac.edu.pe',
            first_name='Luis',
            last_name='Paredes',
        )
        cls.admin = usuarios.objects.create_user(
            username='admin-rep-test',
            email='admin.rep@unsaac.edu.pe',
            first_name='Sofía',
            last_name='Quispe',
        )

        PerfilUsuario.objects.create(
            user=cls.ciudadano,
            numero_documento='72930001',
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
        )
        PerfilUsuario.objects.create(
            user=cls.operador,
            numero_documento='41000001',
            rol=PerfilUsuario.RolUsuario.OPERADOR,
        )
        PerfilUsuario.objects.create(
            user=cls.evaluador,
            numero_documento='41000002',
            rol=PerfilUsuario.RolUsuario.EVALUADOR,
        )
        PerfilUsuario.objects.create(
            user=cls.admin,
            numero_documento='41000003',
            rol=PerfilUsuario.RolUsuario.ADMIN,
        )

        cls.categoria = Categoria.objects.create(nombre='Gestión Académica Reportes')
        cls.unidad_admision = UnidadResponsable.objects.create(
            nombre='Dirección General de Admisión',
            sigla='DGA',
        )
        cls.unidad_grados = UnidadResponsable.objects.create(
            nombre='Unidad de Grados y Títulos',
            sigla='UGT',
        )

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
        cls.proc_negativo = Procedimiento.objects.create(
            codigo='PA51000A49',
            denominacion='Autenticación de Certificados',
            categoria=cls.categoria,
            unidad_responsable=cls.unidad_grados,
            monto_principal=Decimal('35.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            canal_virtual=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
        )

        # Feriado institucional el 2026-07-08
        Feriado.objects.create(fecha=date(2026, 7, 8), descripcion='Feriado institucional')

        # Fecha de referencia para pruebas: jueves 2026-07-16
        # 1. REGISTRADO (virtual, DGA, holgado)
        cls.exp_registrado = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            solicitante=cls.ciudadano,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='72930001',
            nombre_administrado='Lucía Torres',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.REGISTRADO,
            fecha_ingreso=datetime(2026, 7, 15, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 29),
            unidad_actual=cls.unidad_admision,
            total_folios=4,
        )
        # 2. EN_CALIFICACION (virtual, DGA, Silencio Positivo al 90% / vence en 1 día hábil)
        cls.exp_calificacion_critico = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='72930002',
            nombre_administrado='Sofía Valderrama Ochoa',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.EN_CALIFICACION,
            fecha_ingreso=datetime(2026, 7, 2, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 17),
            unidad_actual=cls.unidad_admision,
            total_folios=6,
        )
        # 3. SUBSANADO (presencial, UGT, Silencio Negativo ya vencido -> por_vencer_24h, NO alerta S.P.)
        cls.exp_subsanado_vencido = Expediente.objects.create(
            procedimiento=cls.proc_negativo,
            canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
            dni_administrado='72930003',
            nombre_administrado='Renato Páucar Alarcón',
            monto_pagado=Decimal('35.00'),
            estado=Expediente.EstadoExpediente.SUBSANADO,
            fecha_ingreso=datetime(2026, 7, 1, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 9),
            unidad_actual=cls.unidad_grados,
            total_folios=3,
        )
        # 4. OBSERVADO (virtual, DGA, holgado)
        cls.exp_observado = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='72930004',
            nombre_administrado='Marco Quispe Mendoza',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.OBSERVADO,
            fecha_ingreso=datetime(2026, 7, 13, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 27),
            unidad_actual=cls.unidad_admision,
            total_folios=5,
        )
        # 5. APROBADO a tiempo (virtual, DGA)
        cls.exp_aprobado_ok = Expediente.objects.create(
            procedimiento=cls.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='72930005',
            nombre_administrado='Karina Tapayuri Sullca',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.APROBADO,
            fecha_ingreso=datetime(2026, 6, 25, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 10),
            fecha_resolucion=datetime(2026, 7, 10, 22, 0, tzinfo=dt_timezone.utc),
            unidad_actual=cls.unidad_admision,
            total_folios=5,
        )
        # 6. APROBADO fuera de plazo (presencial, UGT)
        cls.exp_aprobado_tarde = Expediente.objects.create(
            procedimiento=cls.proc_negativo,
            canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
            dni_administrado='72930006',
            nombre_administrado='Elena Bustamante Paredes',
            monto_pagado=Decimal('35.00'),
            estado=Expediente.EstadoExpediente.APROBADO,
            fecha_ingreso=datetime(2026, 6, 26, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 3),
            fecha_resolucion=datetime(2026, 7, 7, 16, 0, tzinfo=dt_timezone.utc),
            unidad_actual=cls.unidad_grados,
            total_folios=2,
        )
        # 7. RECHAZADO a tiempo (presencial, UGT)
        cls.exp_rechazado_ok = Expediente.objects.create(
            procedimiento=cls.proc_negativo,
            canal_ingreso=Expediente.CanalIngreso.PRESENCIAL,
            dni_administrado='72930007',
            nombre_administrado='Pedro Mamani Condori',
            monto_pagado=Decimal('0.00'),
            estado=Expediente.EstadoExpediente.RECHAZADO,
            fecha_ingreso=datetime(2026, 7, 6, 15, 0, tzinfo=dt_timezone.utc),
            fecha_limite_legal=date(2026, 7, 14),
            fecha_resolucion=datetime(2026, 7, 13, 18, 0, tzinfo=dt_timezone.utc),
            unidad_actual=cls.unidad_grados,
            total_folios=1,
        )

        # 6 eventos de auditoría con marcas de tiempo ordenadas (incluyendo evento de sistema)
        cls.ev_1 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_aprobado_ok,
            etapa=1,
            estado_resultante=Expediente.EstadoExpediente.REGISTRADO,
            titulo='Registro Digital',
            descripcion='Ingreso virtual inicial.',
            usuario=None,
            creado_en=datetime(2026, 7, 10, 14, 0, tzinfo=dt_timezone.utc),
        )
        cls.ev_2 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_aprobado_ok,
            etapa=5,
            estado_resultante=Expediente.EstadoExpediente.APROBADO,
            titulo='Expediente Aprobado',
            descripcion='Aprobación conforme a TUPA.',
            usuario=cls.evaluador,
            creado_en=datetime(2026, 7, 11, 15, 0, tzinfo=dt_timezone.utc),
        )
        cls.ev_3 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_rechazado_ok,
            etapa=5,
            estado_resultante=Expediente.EstadoExpediente.RECHAZADO,
            titulo='Expediente Rechazado',
            descripcion='No cumplió requisito obligatorio.',
            usuario=cls.admin,
            creado_en=datetime(2026, 7, 13, 18, 0, tzinfo=dt_timezone.utc),
        )
        cls.ev_4 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_observado,
            etapa=2,
            estado_resultante=Expediente.EstadoExpediente.OBSERVADO,
            titulo='Observación Documental',
            descripcion='Falta constancia legible (plazo 48h).',
            usuario=cls.evaluador,
            creado_en=datetime(2026, 7, 14, 16, 0, tzinfo=dt_timezone.utc),
        )
        cls.ev_5 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_subsanado_vencido,
            etapa=2,
            estado_resultante=Expediente.EstadoExpediente.SUBSANADO,
            titulo='Subsanación Recibida',
            descripcion='Adjunto corregido v2.',
            usuario=cls.operador,
            creado_en=datetime(2026, 7, 15, 16, 0, tzinfo=dt_timezone.utc),
        )
        cls.ev_6 = TrazabilidadExpediente.objects.create(
            expediente=cls.exp_registrado,
            etapa=1,
            estado_resultante=Expediente.EstadoExpediente.REGISTRADO,
            titulo='Recepción en Mesa de Partes',
            descripcion='Nuevo ingreso pendiente de admisión.',
            usuario=cls.operador,
            creado_en=datetime(2026, 7, 16, 15, 0, tzinfo=dt_timezone.utc),
        )

    def setUp(self):
        self.ciudadano_jwt = self._auth(self.ciudadano)
        self.operador_jwt = self._auth(self.operador)
        self.evaluador_jwt = self._auth(self.evaluador)
        self.admin_jwt = self._auth(self.admin)

        self.reportes_url = reverse('api:admin-reportes')
        self.auditoria_url = reverse('api:admin-auditoria-list')
        self.csv_url = reverse('api:admin-reportes-exportar-csv')

    @staticmethod
    def _auth(usuario):
        return {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(usuario)}'}

    def test_rbac_restringe_reportes_auditoria_y_csv_a_personal_autorizado(self):
        for url in (self.reportes_url, self.auditoria_url, self.csv_url):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 401)
                self.assertEqual(self.client.get(url, **self.ciudadano_jwt).status_code, 403)
                for actor in (self.operador_jwt, self.evaluador_jwt, self.admin_jwt):
                    res = self.client.get(url, **actor)
                    self.assertEqual(res.status_code, 200)
                    self.assertIn('no-store', res['Cache-Control'])

    @mock.patch('api.admin_reportes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_reportes_calcula_kpis_eficiencia_distribucion_canales_y_ultimos_movimientos(
        self,
        _mock_hoy,
    ):
        respuesta = self.client.get(self.reportes_url, **self.operador_jwt)
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()

        kpis = datos['kpis']
        self.assertEqual(kpis['pendientes_admision'], 1)
        self.assertEqual(kpis['pendientes_virtuales'], 1)
        self.assertEqual(kpis['en_calificacion'], 2)
        self.assertEqual(kpis['observados'], 1)
        self.assertEqual(kpis['verificados_aprobados'], 2)
        self.assertEqual(kpis['rechazados'], 1)
        self.assertEqual(kpis['por_vencer_24h'], 2)
        self.assertEqual(kpis['alertas_silencio_positivo'], 1)
        self.assertEqual(kpis['total_expedientes'], 7)
        self.assertEqual(kpis['resueltos_total'], 3)
        self.assertEqual(kpis['resueltos_a_tiempo'], 2)
        self.assertEqual(kpis['eficiencia_a_tiempo_pct'], 66.7)

        # Distribución por dependencia ordenada descendentemente (DGA: 4, UGT: 3)
        distribucion = datos['distribucion_dependencias']
        self.assertEqual(len(distribucion), 2)
        self.assertEqual(
            distribucion[0],
            {
                'unidad_id': self.unidad_admision.pk,
                'nombre': 'Dirección General de Admisión',
                'sigla': 'DGA',
                'cantidad': 4,
                'porcentaje': 57.1,
            },
        )
        self.assertEqual(
            distribucion[1],
            {
                'unidad_id': self.unidad_grados.pk,
                'nombre': 'Unidad de Grados y Títulos',
                'sigla': 'UGT',
                'cantidad': 3,
                'porcentaje': 42.9,
            },
        )

        # Resumen por canal (4 virtuales, 3 presenciales)
        self.assertEqual(
            datos['resumen_canales'],
            {
                'virtual': 4,
                'presencial': 3,
                'virtual_pct': 57.1,
                'presencial_pct': 42.9,
            },
        )

        # Últimos 5 movimientos en orden cronológico descendente
        movimientos = datos['ultimos_movimientos']
        self.assertEqual(len(movimientos), 5)
        self.assertEqual(
            [item['id'] for item in movimientos],
            [self.ev_6.pk, self.ev_5.pk, self.ev_4.pk, self.ev_3.pk, self.ev_2.pk],
        )
        self.assertEqual(movimientos[0]['expediente_numero'], self.exp_registrado.numero_expediente)
        self.assertEqual(movimientos[0]['operador_nombre'], 'Carmen Delgado')
        self.assertEqual(movimientos[0]['operador']['rol'], 'OPERADOR')

    @mock.patch('api.admin_reportes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_reportes_soporta_filtros_rango_vacio_y_validacion_fechas(self, _mock_hoy):
        # Filtro por unidad (UGT: 3 expedientes: 1 SUBSANADO vencido, 1 APROBADO tarde, 1 RECHAZADO a tiempo)
        res_unidad = self.client.get(
            self.reportes_url,
            {'unidad': self.unidad_grados.pk},
            **self.evaluador_jwt,
        )
        self.assertEqual(res_unidad.status_code, 200)
        datos_u = res_unidad.json()
        self.assertEqual(datos_u['filtros_aplicados']['unidad'], self.unidad_grados.pk)
        self.assertEqual(datos_u['kpis']['total_expedientes'], 3)
        self.assertEqual(datos_u['kpis']['en_calificacion'], 1)
        self.assertEqual(datos_u['kpis']['verificados_aprobados'], 1)
        self.assertEqual(datos_u['kpis']['rechazados'], 1)
        self.assertEqual(datos_u['kpis']['eficiencia_a_tiempo_pct'], 50.0)
        self.assertEqual(len(datos_u['distribucion_dependencias']), 1)
        self.assertEqual(datos_u['distribucion_dependencias'][0]['porcentaje'], 100.0)
        self.assertEqual(
            [item['id'] for item in datos_u['ultimos_movimientos']],
            [self.ev_5.pk, self.ev_3.pk],
        )

        # Filtro por rango de fechas (2026-07-13 al 2026-07-16 -> exp_observado y exp_registrado)
        res_fechas = self.client.get(
            self.reportes_url,
            {'fecha_desde': '2026-07-13', 'fecha_hasta': '2026-07-16'},
            **self.operador_jwt,
        )
        self.assertEqual(res_fechas.status_code, 200)
        datos_f = res_fechas.json()
        self.assertEqual(datos_f['kpis']['total_expedientes'], 2)
        self.assertEqual(datos_f['kpis']['resueltos_total'], 0)
        self.assertEqual(datos_f['kpis']['eficiencia_a_tiempo_pct'], 0.0)

        # Rango sin expedientes (sin errores de división entre cero)
        res_vacio = self.client.get(
            self.reportes_url,
            {'fecha_desde': '2025-01-01', 'fecha_hasta': '2025-01-31'},
            **self.operador_jwt,
        )
        self.assertEqual(res_vacio.status_code, 200)
        datos_v = res_vacio.json()
        self.assertEqual(datos_v['kpis']['total_expedientes'], 0)
        self.assertEqual(datos_v['kpis']['eficiencia_a_tiempo_pct'], 0.0)
        self.assertEqual(datos_v['distribucion_dependencias'], [])
        self.assertEqual(datos_v['ultimos_movimientos'], [])
        self.assertEqual(
            datos_v['resumen_canales'],
            {'virtual': 0, 'presencial': 0, 'virtual_pct': 0.0, 'presencial_pct': 0.0},
        )

        # Rango invertido -> 400
        self.assertEqual(
            self.client.get(
                self.reportes_url,
                {'fecha_desde': '2026-07-20', 'fecha_hasta': '2026-07-10'},
                **self.operador_jwt,
            ).status_code,
            400,
        )

    def test_auditoria_pagina_ordena_descendente_y_filtra_por_busqueda_estado_y_fechas(self):
        # Paginación descendente
        res_p1 = self.client.get(
            self.auditoria_url,
            {'page_size': 2, 'page': 1},
            **self.operador_jwt,
        )
        self.assertEqual(res_p1.status_code, 200)
        p1 = res_p1.json()
        self.assertEqual(p1['count'], 6)
        self.assertEqual(p1['total_pages'], 3)
        self.assertEqual([item['id'] for item in p1['results']], [self.ev_6.pk, self.ev_5.pk])

        res_p3 = self.client.get(
            self.auditoria_url,
            {'page_size': 2, 'page': 3},
            **self.operador_jwt,
        )
        p3 = res_p3.json()
        self.assertEqual([item['id'] for item in p3['results']], [self.ev_2.pk, self.ev_1.pk])
        # Evento sin usuario se identifica limpiamente como Sistema TUPA
        evento_sistema = p3['results'][1]
        self.assertEqual(evento_sistema['operador_nombre'], 'Sistema TUPA')
        self.assertEqual(evento_sistema['operador_rol'], 'SISTEMA')
        self.assertIsNone(evento_sistema['operador'])

        # Búsqueda sin tildes por operador (Sofía Quispe -> ev_3)
        res_op = self.client.get(self.auditoria_url, {'q': 'sofia quispe'}, **self.operador_jwt)
        self.assertEqual([item['id'] for item in res_op.json()['results']], [self.ev_3.pk])

        # Búsqueda de eventos de sistema
        res_sys = self.client.get(self.auditoria_url, {'q': 'sistema tupa'}, **self.operador_jwt)
        self.assertEqual([item['id'] for item in res_sys.json()['results']], [self.ev_1.pk])

        # Búsqueda por número de expediente
        res_exp = self.client.get(
            self.auditoria_url,
            {'q': self.exp_aprobado_ok.numero_expediente},
            **self.operador_jwt,
        )
        self.assertEqual(
            [item['id'] for item in res_exp.json()['results']],
            [self.ev_2.pk, self.ev_1.pk],
        )

        # Filtro por estado_resultante y rango de fechas
        res_filtro = self.client.get(
            self.auditoria_url,
            {
                'estado_resultante': 'OBSERVADO',
                'fecha_desde': '2026-07-14',
                'fecha_hasta': '2026-07-14',
            },
            **self.operador_jwt,
        )
        self.assertEqual(res_filtro.status_code, 200)
        self.assertEqual([item['id'] for item in res_filtro.json()['results']], [self.ev_4.pk])

        # Parámetros inválidos -> 400
        self.assertEqual(
            self.client.get(
                self.auditoria_url,
                {'estado_resultante': 'INVENTADO'},
                **self.operador_jwt,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(
                self.auditoria_url,
                {'fecha_desde': '2026-07-20', 'fecha_hasta': '2026-07-10'},
                **self.operador_jwt,
            ).status_code,
            400,
        )

    @mock.patch('api.admin_reportes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_exportar_csv_genera_bom_columnas_oficiales_filtros_y_acepta_header_csv(self, _mock_hoy):
        respuesta = self.client.get(
            self.csv_url,
            HTTP_ACCEPT='text/csv',
            **self.admin_jwt,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(
            respuesta['Content-Disposition'],
            'attachment; filename="reporte-tupa-20260716.csv"',
        )
        self.assertEqual(respuesta['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', respuesta['Cache-Control'])

        # Verifica BOM UTF-8 para compatibilidad directa con Excel
        self.assertTrue(respuesta.content.startswith(b'\xef\xbb\xbf'))

        filas = list(csv.reader(StringIO(respuesta.content.decode('utf-8-sig'))))
        self.assertEqual(tuple(filas[0]), CSV_COLUMNAS_REPORTE)
        self.assertEqual(len(filas), 8)  # 1 cabecera + 7 expedientes

        por_codigo = {fila[0]: fila for fila in filas[1:]}
        fila_critico = por_codigo[self.exp_calificacion_critico.numero_expediente]
        self.assertEqual(fila_critico[1], 'PA51004007 - Traslado Externo Nacional')
        self.assertEqual(fila_critico[2], 'Virtual')
        self.assertEqual(fila_critico[3], 'Sofía Valderrama Ochoa')
        self.assertEqual(fila_critico[4], '72930002')
        self.assertEqual(fila_critico[5], 'Dirección General de Admisión')
        self.assertEqual(fila_critico[6], 'En Calificación')
        self.assertEqual(fila_critico[8], '2026-07-17')
        self.assertEqual(fila_critico[9], '')
        self.assertEqual(fila_critico[10], '9')  # 9 días hábiles considerando feriado 2026-07-08
        self.assertEqual(fila_critico[11], '450.00')

        # Exportación filtrada por unidad y canal
        res_filtrada = self.client.get(
            self.csv_url,
            {'unidad': self.unidad_grados.pk, 'canal': 'presencial'},
            **self.operador_jwt,
        )
        self.assertEqual(res_filtrada.status_code, 200)
        filas_filtradas = list(csv.reader(StringIO(res_filtrada.content.decode('utf-8-sig'))))
        self.assertEqual(len(filas_filtradas), 4)  # cabecera + 3 expedientes de UGT

        # Filtro inválido -> 400
        self.assertEqual(
            self.client.get(
                self.csv_url,
                {'fecha_desde': '2026-07-20', 'fecha_hasta': '2026-07-10'},
                **self.operador_jwt,
            ).status_code,
            400,
        )

    @mock.patch('api.admin_reportes_views.timezone.localdate', return_value=date(2026, 7, 16))
    def test_exportar_csv_neutraliza_csv_injection(self, _mock_hoy):
        casos_maliciosos = [
            ('=HYPERLINK("http://evil.example","Click")', "'=HYPERLINK(\"http://evil.example\",\"Click\")"),
            ('+cmd|\' /C calc\'!A0', "'+cmd|' /C calc'!A0"),
            ('-2+3+cmd|\' /C calc\'!A0', "'-2+3+cmd|' /C calc'!A0"),
            ('@SUM(1+1)*cmd|\' /C calc\'!A0', "'@SUM(1+1)*cmd|' /C calc'!A0"),
            ('  =1+1', "'  =1+1"),
            ('\t=1+1', "'\t=1+1"),
        ]
        for crudo, esperado in casos_maliciosos:
            with self.subTest(crudo=crudo):
                self.assertEqual(sanitizar_celda_csv(crudo), esperado)

        exp_inyeccion = Expediente.objects.create(
            procedimiento=self.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='+70000099',
            nombre_administrado='=SUM(A1:A10)',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.REGISTRADO,
            fecha_ingreso=datetime(2026, 7, 16, 15, 0, tzinfo=dt_timezone.utc),
            unidad_actual=self.unidad_admision,
            total_folios=1,
        )
        exp_menos = Expediente.objects.create(
            procedimiento=self.proc_positivo,
            canal_ingreso=Expediente.CanalIngreso.VIRTUAL,
            dni_administrado='@70000098',
            nombre_administrado='-2+3',
            monto_pagado=Decimal('450.00'),
            estado=Expediente.EstadoExpediente.REGISTRADO,
            fecha_ingreso=datetime(2026, 7, 16, 15, 0, tzinfo=dt_timezone.utc),
            unidad_actual=self.unidad_admision,
            total_folios=1,
        )

        respuesta = self.client.get(
            self.csv_url,
            {'fecha_desde': '2026-07-16', 'fecha_hasta': '2026-07-16'},
            **self.admin_jwt,
        )
        self.assertEqual(respuesta.status_code, 200)
        filas = list(csv.reader(StringIO(respuesta.content.decode('utf-8-sig'))))
        por_codigo = {fila[0]: fila for fila in filas[1:]}

        self.assertEqual(por_codigo[exp_inyeccion.numero_expediente][3], "'=SUM(A1:A10)")
        self.assertEqual(por_codigo[exp_inyeccion.numero_expediente][4], "'+70000099")
        self.assertEqual(por_codigo[exp_menos.numero_expediente][3], "'-2+3")
        self.assertEqual(por_codigo[exp_menos.numero_expediente][4], "'@70000098")
