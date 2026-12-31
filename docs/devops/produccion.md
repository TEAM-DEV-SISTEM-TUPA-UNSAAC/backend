# Despliegue Producción — TUPA UNSAAC (v1.0.0)

Documento operativo para el release **v1.0.0** (`dev` → `main`, backend + frontend).

> No incluir secretos en este archivo. Las credenciales se cargan solo en variables de entorno del proveedor.

## 1. URLs finales

| Componente | URL | Nota |
|---|---|---|
| Frontend (Vercel) | `https://<frontend-produccion>.vercel.app` | Reemplazar por dominio final. |
| Backend API (Render) | `https://<backend-produccion>.onrender.com` | Reemplazar por dominio final. |
| Health check | `https://<backend-produccion>.onrender.com/api/v1/health/` | Debe responder `200 {"status":"ok"}`. |
| Admin Django | `https://<backend-produccion>.onrender.com/admin/` | Solo personal autorizado. |

## 2. Checklist previo al release

- [ ] CI en verde en `dev` y `main` (backend y frontend).
- [ ] PR `dev` → `main` mergeado en ambos repos.
- [ ] Tag `v1.0.0` creado en ambos repos sobre el commit de `main`.
- [ ] Variables de entorno de producción cargadas (ver sección 3). Sin secretos en git.
- [ ] Base PostgreSQL de producción creada y respaldada.
- [ ] Bucket S3-compatible/R2 creado con acceso privado (recomendado para MEDIA).

## 3. Variables de entorno (backend)

Configurar en el proveedor (Render). Valores sensibles: solo en panel de entorno.

| Variable | Valor esperado |
|---|---|
| `DJANGO_DEBUG` | `False` |
| `DJANGO_SECRET_KEY` | Secreto robusto, único (generado por proveedor). |
| `DJANGO_ALLOWED_HOSTS` | Dominio backend productivo (sin `*`). |
| `CORS_ALLOWED_ORIGINS` | Origen HTTPS exacto del frontend. |
| `CSRF_TRUSTED_ORIGINS` | Origen HTTPS exacto del frontend. |
| `DATABASE_URL` | Cadena PostgreSQL del proveedor. |
| `DJANGO_TRUST_PROXY_SSL_HEADER` | `True` (Render/ingress TLS). |
| `DJANGO_SECURE_SSL_REDIRECT` | `True` |
| `DJANGO_SECURE_COOKIES` | `True` |
| `DJANGO_SECURE_HSTS_SECONDS` | `31536000` (activar tras confirmar HTTPS estable). |
| `JWT_ACCESS_MINUTES` | `60` (ajustar según política). |
| `JWT_REFRESH_DAYS` | `7` |
| `USE_S3_MEDIA` | `True` (recomendado). |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Credenciales bucket (secretas). |
| `AWS_STORAGE_BUCKET_NAME` | Bucket productivo. |
| `AWS_S3_ENDPOINT_URL` | Endpoint S3-compatible (R2/Supabase), o vacío en AWS S3. |
| `AWS_S3_REGION_NAME` | Región (`auto` en R2). |
| `AWS_QUERYSTRING_AUTH` | `True` |
| `RUN_IMPORT_TUPA` | `True` solo en primer despliegue/carga inicial; luego `False`. |
| `RUN_SEED_DEMO_USERS` | `True` solo para carga inicial demo; luego `False` (o `--reset-passwords` manual). |

Notas de seguridad:
- `DEBUG=False` desactiva Browsable API y errores detallados.
- WhiteNoise sirve estáticos; MEDIA no se expone por ruta pública en producción (`/media/` solo en `DEBUG`).
- Adjuntos de expedientes (`media/expedientes/`) se entregan por endpoint autenticado (`/api/v1/solicitudes/<nro>/documentos/<id>/`) con `FileResponse`, control de permisos y cabeceras `X-Content-Type-Options: nosniff` / no-cache.
- Con S3 (`USE_S3_MEDIA=True`) los objetos quedan privados (`AWS_DEFAULT_ACL=None`) y las URLs son firmadas.
- Cookies de sesión/CSRF: `Secure`, `HttpOnly`, `SameSite=Lax` (configurable por env).

## 4. Despliegue (Render + Vercel)

### Backend
1. Crear/actualizar servicio Docker desde `main` (o blueprint `render.yaml`).
2. Configurar env vars (sección 3). No usar valores de ejemplo.
3. Desplegar. El entrypoint ejecuta: `collectstatic --noinput`, `migrate --noinput`, y opcionalmente `import_tupa`/`seed_demo_users`.
4. Verificar:
   - `GET /api/v1/health/` → 200.
   - Admin carga estáticos.
   - CORS desde frontend productivo.

### Frontend (Vercel)
1. Importar repo frontend, rama `main`.
2. Configurar:
   - `NEXT_PUBLIC_API_URL=https://<backend-produccion>.onrender.com/api/v1`
   - `CATALOGO_API_INTERNAL_URL=https://<backend-produccion>.onrender.com/api/v1`
3. Desplegar y validar login, catálogo, wizard y descarga autenticada.

## 5. Carga inicial de datos (producción)

Ejecutar una sola vez (Render Shell / job) con variables productivas:

```bash
python manage.py migrate --noinput
python manage.py import_tupa
python manage.py seed_demo_users
# Opcional: restablecer contraseñas demo existentes
# python manage.py seed_demo_users --reset-passwords
```

Verificaciones:
- `import_tupa`: 115 trámites / 439 requisitos (catálogo CSV oficial).
- `seed_demo_users`: crea/actualiza 4 cuentas demo (idempotente). Credenciales demo para sustentación (rotar después si aplica):

| Rol | Usuario | Contraseña demo |
|---|---|---|
| Ciudadano (DNI) | `72938471` | `Ciudadano2026!` |
| Operador institucional | `operador_tupa` | `Operador2026!` |
| Evaluador institucional | `evaluador_tupa` | `Evaluador2026!` |
| Administrador | `admin_tupa` | `AdminTupa2026!` |

- Feriados oficiales Perú/Cusco: no existe comando `import_feriados` en el repo; registrar en Django Admin (`/admin/`) > Feriados los feriados nacionales y locales de Cusco usados por el cálculo de días hábiles antes de operar plazos.

## 6. Checklist post-despliegue

- [ ] `GET /api/v1/health/` responde 200 por HTTPS.
- [ ] Login ciudadano y login institucional funcionan.
- [ ] Catálogo carga desde backend productivo (sin CORS).
- [ ] Creación de expediente y subida PDF funcionan; archivo persiste tras redeploy/reinicio.
- [ ] Descarga de documento exige autenticación/clave según endpoint; sin acceso público por `/media/`.
- [ ] No hay errores de consola CORS.
- [ ] `RUN_IMPORT_TUPA`/`RUN_SEED_DEMO_USERS` desactivados tras carga inicial.

## 7. Rollback / redeploy

### Rollback rápido (Render)
- En Render: redeploy del despliegue anterior exitoso (Dashboard > Deploys > Rollback/Redeploy).
- Si el fallo es de env vars: revertir variable y redeploy.

### Rollback por git
```bash
# identificar tag/commit estable
git checkout main
git revert <commit_malo>   # preferir revert sobre reset en ramas compartidas
git push origin main
```
Luego redeploy automático/manual en Render/Vercel.

### Redeploy limpio
- Backend: Manual Deploy > Clear build cache & deploy (solo si hay problema de dependencias/build).
- Frontend: Redeploy en Vercel; limpiar cache solo si es necesario.

### Datos
- Antes de cambios de esquema/datos sensibles: backup de PostgreSQL del proveedor.
- MEDIA en S3: versionado del bucket recomendado; no eliminar objetos al hacer rollback de código.
- `import_tupa` es idempotente (`update_or_create`); `seed_demo_users` es idempotente (`update_or_create`, contraseña solo con `--reset-passwords`).

## 8. Bloqueos / pendientes externos

- Ejecución real de deploy requiere acceso a cuentas Render/Vercel y credenciales S3/R2 (no disponibles en este entorno).
- Confirmar dominio final y cargarlo en `DJANGO_ALLOWED_HOSTS`/CORS/CSRF.
- Cargar feriados oficiales Perú/Cusco (no hay comando automatizado en repo).
- Rotar/confirmar contraseñas demo para sustentación; no publicar secretos en issues/docs públicas.
