from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

from .models import (
    Categoria,
    DocumentoAdjunto,
    Expediente,
    PerfilUsuario,
    Procedimiento,
    Requisito,
    Sede,
    UnidadResponsable,
)
from .permissions import IsAdminTupa, IsAdminTupaOrPersonalReadOnly


class AdminCatalogoPermisosUnitTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.ciudadano = User.objects.create_user(username='perm-ciudadano')
        cls.operador = User.objects.create_user(username='perm-operador')
        cls.evaluador = User.objects.create_user(username='perm-evaluador')
        cls.admin = User.objects.create_user(username='perm-admin')
        cls.superusuario = User.objects.create_superuser(
            username='perm-superuser',
            email='super@unsaac.edu.pe',
            password='Password123!',
        )
        PerfilUsuario.objects.create(
            user=cls.ciudadano,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            numero_documento='71000001',
        )
        PerfilUsuario.objects.create(
            user=cls.operador,
            rol=PerfilUsuario.RolUsuario.OPERADOR,
            numero_documento='71000002',
        )
        PerfilUsuario.objects.create(
            user=cls.evaluador,
            rol=PerfilUsuario.RolUsuario.EVALUADOR,
            numero_documento='71000003',
        )
        PerfilUsuario.objects.create(
            user=cls.admin,
            rol=PerfilUsuario.RolUsuario.ADMIN,
            numero_documento='71000004',
        )

    def test_is_admin_tupa_y_solo_lectura_para_personal(self):
        perm_strict = IsAdminTupa()
        perm_rw = IsAdminTupaOrPersonalReadOnly()

        for user, esperado_admin in (
            (self.ciudadano, False),
            (self.operador, False),
            (self.evaluador, False),
            (self.admin, True),
            (self.superusuario, True),
        ):
            self.assertIs(perm_strict.has_permission(mock.Mock(user=user), None), esperado_admin)
            self.assertIs(
                perm_rw.has_permission(mock.Mock(user=user, method='POST'), None),
                esperado_admin,
            )
            self.assertIs(
                perm_rw.has_permission(mock.Mock(user=user, method='PATCH'), None),
                esperado_admin,
            )
            self.assertIs(
                perm_rw.has_permission(mock.Mock(user=user, method='DELETE'), None),
                esperado_admin,
            )

        for user, esperado_lectura in (
            (self.ciudadano, False),
            (self.operador, True),
            (self.evaluador, True),
            (self.admin, True),
            (self.superusuario, True),
        ):
            self.assertIs(
                perm_rw.has_permission(mock.Mock(user=user, method='GET'), None),
                esperado_lectura,
            )


class AdminCatalogoNormativoAPITest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.ciudadano = User.objects.create_user(username='cat-ciudadano')
        cls.operador = User.objects.create_user(username='cat-operador')
        cls.evaluador = User.objects.create_user(username='cat-evaluador')
        cls.admin = User.objects.create_user(username='cat-admin')
        cls.superusuario = User.objects.create_superuser(
            username='cat-super',
            email='cat-super@unsaac.edu.pe',
            password='Password123!',
        )
        PerfilUsuario.objects.create(
            user=cls.ciudadano,
            rol=PerfilUsuario.RolUsuario.CIUDADANO,
            numero_documento='72000001',
        )
        PerfilUsuario.objects.create(
            user=cls.operador,
            rol=PerfilUsuario.RolUsuario.OPERADOR,
            numero_documento='72000002',
        )
        PerfilUsuario.objects.create(
            user=cls.evaluador,
            rol=PerfilUsuario.RolUsuario.EVALUADOR,
            numero_documento='72000003',
        )
        PerfilUsuario.objects.create(
            user=cls.admin,
            rol=PerfilUsuario.RolUsuario.ADMIN,
            numero_documento='72000004',
        )

        cls.cat_admision = Categoria.objects.create(
            nombre='Admisión y traslados',
            grupo_portal=Categoria.GrupoPortal.ADMISION,
            orden=1,
        )
        cls.cat_certificados = Categoria.objects.create(
            nombre='Certificados y constancias',
            grupo_portal=Categoria.GrupoPortal.CERTIFICADOS,
            orden=2,
        )
        cls.unidad_admision = UnidadResponsable.objects.create(
            nombre='Dirección de Admisión',
            sigla='DA',
        )
        cls.unidad_registro = UnidadResponsable.objects.create(
            nombre='Dirección de Registro y Servicios Académicos',
            sigla='DRSA',
        )
        cls.sede_central = Sede.objects.create(
            unidad_presentacion='Mesa de Partes Central',
            ubicacion='Ciudad Universitaria',
        )
        cls.sede_filial = Sede.objects.create(
            unidad_presentacion='Secretaría Filial',
            ubicacion='Filial Sicuani',
            es_filial=True,
        )

        cls.proc_virtual = Procedimiento.objects.create(
            codigo='PA51004007',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=cls.cat_admision,
            unidad_responsable=cls.unidad_admision,
            denominacion='Traslado Externo Ordinario',
            descripcion='Procedimiento virtual de traslado externo.',
            monto_principal=Decimal('250.00'),
            es_gratuito=False,
            plazo_dias_habiles=10,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NEGATIVO,
            canal_virtual=True,
            portal_tramite=True,
            modalidad=Procedimiento.ModalidadAtencion.VIRTUAL,
            base_legal='Ley Universitaria N° 30220',
            activo=True,
        )
        cls.proc_virtual.sedes_presentacion.add(cls.sede_central)

        cls.proc_gratuito_presencial = Procedimiento.objects.create(
            codigo='PE510077C8',
            tipo=Procedimiento.TipoTramite.PE,
            categoria=cls.cat_certificados,
            unidad_responsable=cls.unidad_registro,
            denominacion='Constancia Gratuita de Estudios',
            monto_principal=Decimal('0.00'),
            es_gratuito=True,
            plazo_dias_habiles=2,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.NO_APLICA,
            canal_virtual=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            activo=True,
        )

        cls.proc_borrador = Procedimiento.objects.create(
            codigo='PA5100DRAFT',
            tipo=Procedimiento.TipoTramite.PA,
            categoria=cls.cat_admision,
            unidad_responsable=cls.unidad_registro,
            denominacion='Reserva de Matrícula en Borrador',
            monto_principal=Decimal('35.00'),
            es_gratuito=False,
            plazo_dias_habiles=5,
            silencio_administrativo=Procedimiento.SilencioAdministrativo.POSITIVO,
            canal_virtual=False,
            modalidad=Procedimiento.ModalidadAtencion.PRESENCIAL,
            activo=False,
        )

        cls.req_1 = Requisito.objects.create(
            procedimiento=cls.proc_virtual,
            orden=1,
            descripcion='Solicitud dirigida al Rector.',
            es_obligatorio=True,
            nota_aclaratoria='Formato único de trámite.',
        )
        cls.req_2 = Requisito.objects.create(
            procedimiento=cls.proc_virtual,
            orden=2,
            descripcion='Certificado de estudios originales.',
            es_obligatorio=True,
        )

    def _auth(self, user):
        if user is None:
            return {}
        return {'HTTP_AUTHORIZATION': f'Bearer {AccessToken.for_user(user)}'}

    def test_matriz_permisos_en_endpoints_admin_catalogo(self):
        url_list = reverse('api:admin-catalogo-procedimiento-list')
        url_detail = reverse('api:admin-catalogo-procedimiento-detail', args=[self.proc_virtual.codigo])
        url_reqs = reverse('api:admin-catalogo-requisito-list', args=[self.proc_virtual.codigo])
        url_req_detail = reverse('api:admin-catalogo-requisito-detail', args=[self.req_1.pk])

        payload_nuevo = {
            'codigo': 'PA990001',
            'categoria': self.cat_admision.pk,
            'unidad_responsable': self.unidad_admision.pk,
            'denominacion': 'Trámite de prueba permisos',
            'monto_principal': '20.00',
            'es_gratuito': False,
        }

        # Anónimo → 401
        self.assertEqual(self.client.get(url_list).status_code, 401)
        self.assertEqual(
            self.client.post(url_list, payload_nuevo, content_type='application/json').status_code,
            401,
        )
        self.assertEqual(self.client.get(url_detail).status_code, 401)
        self.assertEqual(
            self.client.patch(url_detail, {'denominacion': 'X'}, content_type='application/json').status_code,
            401,
        )
        self.assertEqual(
            self.client.post(url_reqs, {'descripcion': 'Req'}, content_type='application/json').status_code,
            401,
        )
        self.assertEqual(self.client.delete(url_req_detail).status_code, 401)

        # Ciudadano → 403 en todo (lectura y escritura)
        auth_ciu = self._auth(self.ciudadano)
        self.assertEqual(self.client.get(url_list, **auth_ciu).status_code, 403)
        self.assertEqual(self.client.get(url_detail, **auth_ciu).status_code, 403)
        self.assertEqual(self.client.get(url_reqs, **auth_ciu).status_code, 403)
        self.assertEqual(
            self.client.post(url_list, payload_nuevo, content_type='application/json', **auth_ciu).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(url_detail, {'denominacion': 'X'}, content_type='application/json', **auth_ciu).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(url_reqs, {'descripcion': 'Req'}, content_type='application/json', **auth_ciu).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(url_req_detail, {'descripcion': 'Req edit'}, content_type='application/json', **auth_ciu).status_code,
            403,
        )
        self.assertEqual(self.client.delete(url_req_detail, **auth_ciu).status_code, 403)

        # Operador y Evaluador → 200 en lectura, 403 en escrituras
        for usuario in (self.operador, self.evaluador):
            auth = self._auth(usuario)
            with self.subTest(rol=usuario.username):
                self.assertEqual(self.client.get(url_list, **auth).status_code, 200)
                self.assertEqual(self.client.get(url_detail, **auth).status_code, 200)
                self.assertEqual(self.client.get(url_reqs, **auth).status_code, 200)
                self.assertEqual(self.client.get(url_req_detail, **auth).status_code, 200)

                self.assertEqual(
                    self.client.post(url_list, payload_nuevo, content_type='application/json', **auth).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.patch(url_detail, {'canal_virtual': False}, content_type='application/json', **auth).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post(url_reqs, {'descripcion': 'Nuevo'}, content_type='application/json', **auth).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.patch(url_req_detail, {'es_obligatorio': False}, content_type='application/json', **auth).status_code,
                    403,
                )
                self.assertEqual(self.client.delete(url_req_detail, **auth).status_code, 403)

        # Superusuario sin PerfilUsuario puede escribir
        res_super = self.client.post(
            url_list,
            payload_nuevo,
            content_type='application/json',
            **self._auth(self.superusuario),
        )
        self.assertEqual(res_super.status_code, 201, res_super.content)

    def test_listado_admin_incluye_borradores_kpis_busqueda_y_filtros(self):
        url = reverse('api:admin-catalogo-procedimiento-list')
        auth = self._auth(self.operador)

        res = self.client.get(url, **auth)
        self.assertEqual(res.status_code, 200)
        self.assertIn('no-store', res['Cache-Control'])
        data = res.json()

        self.assertEqual(data['count'], 3)
        self.assertEqual(
            data['kpis'],
            {
                'total': 3,
                'activos': 2,
                'canal_virtual': 1,
                'presenciales': 2,
                'gratuitos': 1,
                'en_borrador': 1,
            },
        )
        codigos = {item['codigo'] for item in data['results']}
        self.assertEqual(codigos, {'PA51004007', 'PE510077C8', 'PA5100DRAFT'})

        # Filtro por activo=false (borradores) mantiene KPIs globales intactos
        res_borradores = self.client.get(url, {'activo': 'false'}, **auth)
        self.assertEqual(res_borradores.status_code, 200)
        datos_b = res_borradores.json()
        self.assertEqual(datos_b['count'], 1)
        self.assertEqual(datos_b['results'][0]['codigo'], 'PA5100DRAFT')
        self.assertFalse(datos_b['results'][0]['activo'])
        self.assertEqual(datos_b['kpis']['total'], 3)
        self.assertEqual(datos_b['kpis']['en_borrador'], 1)

        # Filtros por tipo, unidad, silencio, canal_virtual y búsqueda sin tildes
        self.assertEqual(
            [p['codigo'] for p in self.client.get(url, {'tipo': 'PE'}, **auth).json()['results']],
            ['PE510077C8'],
        )
        self.assertEqual(
            [
                p['codigo']
                for p in self.client.get(
                    url, {'unidad': str(self.unidad_admision.pk)}, **auth
                ).json()['results']
            ],
            ['PA51004007'],
        )
        self.assertEqual(
            [
                p['codigo']
                for p in self.client.get(url, {'silencio': 'POSITIVO'}, **auth).json()['results']
            ],
            ['PA5100DRAFT'],
        )
        self.assertEqual(
            [
                p['codigo']
                for p in self.client.get(url, {'canal_virtual': 'true'}, **auth).json()['results']
            ],
            ['PA51004007'],
        )
        self.assertEqual(
            [
                p['codigo']
                for p in self.client.get(url, {'q': 'matricula borrador'}, **auth).json()['results']
            ],
            ['PA5100DRAFT'],
        )

    def test_crear_procedimiento_valida_codigo_unico_y_coherencia_tasa(self):
        url = reverse('api:admin-catalogo-procedimiento-list')
        auth = self._auth(self.admin)

        # 1. Código duplicado (case-insensitive) → 400
        res_dup = self.client.post(
            url,
            {
                'codigo': ' pa51004007 ',
                'categoria': self.cat_admision.pk,
                'unidad_responsable': self.unidad_admision.pk,
                'denominacion': 'Duplicado',
                'monto_principal': '10.00',
                'es_gratuito': False,
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_dup.status_code, 400)
        self.assertIn('codigo', res_dup.json())

        # 2. Gratuito con monto > 0 → 400
        res_gratuito_invalido = self.client.post(
            url,
            {
                'codigo': 'PA5100NEW1',
                'categoria': self.cat_admision.pk,
                'unidad_responsable': self.unidad_admision.pk,
                'denominacion': 'Incoherente gratuito',
                'es_gratuito': True,
                'monto_principal': '15.50',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_gratuito_invalido.status_code, 400)
        self.assertIn('monto_principal', res_gratuito_invalido.json())

        # 3. No gratuito con monto == 0 → 400
        res_pagado_cero = self.client.post(
            url,
            {
                'codigo': 'PA5100NEW2',
                'categoria': self.cat_admision.pk,
                'unidad_responsable': self.unidad_admision.pk,
                'denominacion': 'Incoherente no gratuito',
                'es_gratuito': False,
                'monto_principal': '0.00',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_pagado_cero.status_code, 400)
        self.assertIn('monto_principal', res_pagado_cero.json())

        # 4. Alta válida gratuita en borrador con alias *_id y sedes
        res_ok = self.client.post(
            url,
            {
                'codigo': 'pa5100new3',
                'tipo': 'PA',
                'categoria_id': self.cat_certificados.pk,
                'unidad_responsable_id': self.unidad_registro.pk,
                'denominacion': 'Acceso a Información Universitaria',
                'descripcion': 'Trámite gratuito en línea.',
                'es_gratuito': True,
                'plazo_dias_habiles': 7,
                'silencio_administrativo': 'NEGATIVO',
                'canal_virtual': True,
                'base_legal': 'TUO Ley 27806',
                'sedes_presentacion': [self.sede_central.pk, self.sede_filial.pk],
                'activo': False,
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_ok.status_code, 201, res_ok.content)
        creado = res_ok.json()
        self.assertEqual(creado['codigo'], 'PA5100NEW3')
        self.assertEqual(creado['monto_principal'], 0.0)
        self.assertTrue(creado['es_gratuito'])
        self.assertTrue(creado['canal_virtual'])
        self.assertEqual(creado['modalidad'], 'VIRTUAL')
        self.assertFalse(creado['activo'])
        self.assertEqual(len(creado['sedes_presentacion']), 2)
        self.assertEqual(creado['n_requisitos'], 0)

        # Como es borrador (activo=False), no aparece en el catálogo público
        res_pub = self.client.get(reverse('api:procedimiento-detail', args=['PA5100NEW3']))
        self.assertEqual(res_pub.status_code, 404)

    def test_actualizar_canal_virtual_tasa_y_activo_se_refleja_en_catalogo_publico(self):
        url_admin = reverse('api:admin-catalogo-procedimiento-detail', args=[self.proc_virtual.codigo])
        url_pub_list = reverse('api:procedimiento-list')
        url_pub_detail = reverse('api:procedimiento-detail', args=[self.proc_virtual.codigo])
        url_pub_kpis = reverse('api:catalogo-kpis')
        auth = self._auth(self.admin)

        # Antes del cambio: figura en el filtro público de canal_virtual=true
        antes = self.client.get(url_pub_list, {'canal_virtual': 'true'}).json()
        self.assertEqual([p['codigo'] for p in antes['results']], ['PA51004007'])

        # PATCH con incoherencia de tasa → 400
        res_bad_tasa = self.client.patch(
            url_admin,
            {'es_gratuito': True},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_bad_tasa.status_code, 400)
        self.assertIn('monto_principal', res_bad_tasa.json())

        # PATCH intentando alterar el código → 400
        res_bad_cod = self.client.patch(
            url_admin,
            {'codigo': 'PA99999999'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_bad_cod.status_code, 400)
        self.assertIn('codigo', res_bad_cod.json())

        # PATCH válido: desactivar canal_virtual y actualizar ficha normativa
        res_patch = self.client.patch(
            url_admin,
            {
                'codigo': 'PA51004007',
                'denominacion': 'Traslado Externo Ordinario Actualizado',
                'descripcion': 'Nueva descripción normativa.',
                'unidad_responsable': self.unidad_registro.pk,
                'monto_principal': '180.50',
                'es_gratuito': False,
                'plazo_dias_habiles': 8,
                'canal_virtual': False,
                'silencio_administrativo': 'POSITIVO',
                'base_legal': 'Resolución CU-2026-010',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_patch.status_code, 200, res_patch.content)
        actualizado = res_patch.json()
        self.assertFalse(actualizado['canal_virtual'])
        self.assertEqual(actualizado['modalidad'], 'PRESENCIAL')
        self.assertEqual(actualizado['monto_principal'], 180.5)
        self.assertEqual(actualizado['plazo_dias_habiles'], 8)
        self.assertEqual(actualizado['silencio_administrativo'], 'POSITIVO')
        self.assertEqual(actualizado['unidad_responsable']['id'], self.unidad_registro.pk)
        self.assertEqual(actualizado['base_legal'], 'Resolución CU-2026-010')

        # Verificación inmediata en catálogo público (listado, detalle y KPIs)
        despues_virtuales = self.client.get(url_pub_list, {'canal_virtual': 'true'}).json()
        self.assertEqual(despues_virtuales['count'], 0)

        detalle_pub = self.client.get(url_pub_detail).json()
        self.assertFalse(detalle_pub['canal_virtual'])
        self.assertEqual(detalle_pub['modalidad'], 'PRESENCIAL')
        self.assertEqual(detalle_pub['monto_principal'], 180.5)
        self.assertEqual(detalle_pub['denominacion'], 'Traslado Externo Ordinario Actualizado')
        self.assertEqual(detalle_pub['plazo_dias_habiles'], 8)
        self.assertEqual(detalle_pub['base_legal'], 'Resolución CU-2026-010')

        kpis_pub = self.client.get(url_pub_kpis).json()
        self.assertEqual(kpis_pub['canal_virtual_count'], 0)
        self.assertEqual(kpis_pub['presencial_count'], 2)

        # Desactivar el procedimiento lo oculta del catálogo público pero sigue accesible en admin
        res_inactivar = self.client.patch(
            url_admin,
            {'activo': False},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_inactivar.status_code, 200)
        self.assertFalse(res_inactivar.json()['activo'])
        self.assertEqual(self.client.get(url_pub_detail).status_code, 404)
        self.assertEqual(self.client.get(url_admin, **auth).status_code, 200)

    def test_crud_requisitos_y_eliminacion_segura(self):
        url_reqs = reverse('api:admin-catalogo-requisito-list', args=[self.proc_virtual.codigo])
        url_pub_detail = reverse('api:procedimiento-detail', args=[self.proc_virtual.codigo])
        auth = self._auth(self.admin)

        # 1. Alta con orden automático (sin enviar orden) → debe asignar 3
        res_create = self.client.post(
            url_reqs,
            {
                'descripcion': 'Constancia de no adeudar a biblioteca.',
                'es_obligatorio': False,
                'nota_aclaratoria': 'Solo aplica para reingresantes.',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_create.status_code, 201, res_create.content)
        req_nuevo = res_create.json()
        self.assertEqual(req_nuevo['orden'], 3)
        self.assertFalse(req_nuevo['es_obligatorio'])
        self.assertEqual(req_nuevo['nota_aclaratoria'], 'Solo aplica para reingresantes.')

        # 2. Alta con orden duplicado → 400
        res_dup_orden = self.client.post(
            url_reqs,
            {'orden': 1, 'descripcion': 'Requisito en orden repetido'},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_dup_orden.status_code, 400)
        self.assertIn('orden', res_dup_orden.json())

        # 3. Edición del requisito recién creado (orden, descripción, obligatoriedad y nota)
        url_req_nuevo = reverse('api:admin-catalogo-requisito-detail', args=[req_nuevo['id']])
        res_colision = self.client.patch(
            url_req_nuevo,
            {'orden': 2},
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_colision.status_code, 400)
        self.assertIn('orden', res_colision.json())

        res_edit = self.client.patch(
            url_req_nuevo,
            {
                'orden': 4,
                'descripcion': 'Constancia actualizada de biblioteca.',
                'es_obligatorio': True,
                'nota_aclaratoria': 'Emitida en los últimos 30 días.',
            },
            content_type='application/json',
            **auth,
        )
        self.assertEqual(res_edit.status_code, 200, res_edit.content)
        editado = res_edit.json()
        self.assertEqual(editado['orden'], 4)
        self.assertEqual(editado['descripcion'], 'Constancia actualizada de biblioteca.')
        self.assertTrue(editado['es_obligatorio'])

        # Reflejo inmediato en el catálogo público
        pub = self.client.get(url_pub_detail).json()
        self.assertEqual(pub['n_requisitos'], 3)
        self.assertEqual([r['orden'] for r in pub['requisitos']], [1, 2, 4])
        self.assertEqual(pub['requisitos'][-1]['descripcion'], 'Constancia actualizada de biblioteca.')

        # 4. Eliminación segura: requisito sin documentos asociados se elimina (204)
        res_del_ok = self.client.delete(url_req_nuevo, **auth)
        self.assertEqual(res_del_ok.status_code, 204)
        self.assertFalse(Requisito.objects.filter(pk=req_nuevo['id']).exists())
        self.assertEqual(self.client.get(url_pub_detail).json()['n_requisitos'], 2)

        # 5. Eliminación segura: requisito con documento adjunto en expediente se bloquea (409)
        expediente = Expediente.objects.create(
            procedimiento=self.proc_virtual,
            solicitante=self.ciudadano,
            dni_administrado='72000001',
            nombre_administrado='Ciudadano Prueba',
        )
        DocumentoAdjunto.objects.create(
            expediente=expediente,
            requisito=self.req_1,
            archivo='expedientes/2026/solicitud.pdf',
            nombre_original='solicitud.pdf',
            tamano_bytes=512,
        )
        url_req_usado = reverse('api:admin-catalogo-requisito-detail', args=[self.req_1.pk])
        res_del_bloqueado = self.client.delete(url_req_usado, **auth)
        self.assertEqual(res_del_bloqueado.status_code, 409)
        self.assertIn('detail', res_del_bloqueado.json())
        self.assertTrue(Requisito.objects.filter(pk=self.req_1.pk).exists())
