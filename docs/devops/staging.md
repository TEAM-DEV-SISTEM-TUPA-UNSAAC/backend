# Preparación de entorno Staging — Backend TUPA UNSAAC

Documento de trabajo para el issue **#23: `[DEVOPS] Almacenamiento persistente MEDIA y despliegue de entorno Staging en la nube`** (`S3-11`, HU-10, Sprint 3, P1).

**Estado:** infraestructura y configuración preparadas localmente, **sin despliegue cloud ejecutado**. La aceptación de Staging sigue pendiente hasta completar los bloqueos de la sección 8.

## 1. Alcance y estado

### Implementado localmente

- Configuración de Django para producción/Staging con `DJANGO_DEBUG=False`.
- Servicio de archivos estáticos con **WhiteNoise** y `collectstatic` automatizado en el arranque.
- Servicio opcional de `MEDIA` local para desarrollo/staging con disco, controlado por `DJANGO_SERVE_MEDIA`.
- Almacenamiento de `MEDIA` en **S3-compatible** (Cloudflare R2, Supabase Storage, AWS S3, etc.) mediante `django-storages` + `boto3`, activado con `USE_S3_MEDIA=True`.
- `Dockerfile` de producción con **Gunicorn** y `docker-entrypoint.sh` (collectstatic, migrate e importación opcional del catálogo).
- `render.yaml` como blueprint base para Render (servicio web Docker + PostgreSQL).
- `docker-compose.yml` actualizado para que el entrypoint ejecute migrations/collectstatic también en local.
- `.env.example` y `render.yaml` documentan las variables sin incluir secretos reales.
- CI de backend actualizado para ejecutar `collectstatic` antes de los tests cuando `DJANGO_DEBUG=False`.

### No implementado / fuera de alcance del backend actual

- Despliegue real en Render o cualquier proveedor cloud.
- Migración/importación sobre una base PostgreSQL real de Staging.
- Persistencia real de PDFs en un bucket/disk de Staging.
- Endpoints de autenticación, subida/visualización de PDF y comando `seed_demo_users` (no existen en `backend/dev` a la fecha de esta preparación).
- Integración real con el frontend desplegado en Vercel.

## 2. Arquitectura propuesta

| Componente | Proveedor sugerido | Notas |
|---|---|---|
| Frontend Next.js | Vercel | Rama con el portal (`feature/sprint-2-portal-ui`, PR #33). Configurar `NEXT_PUBLIC_API_URL` y `CATALOGO_API_INTERNAL_URL` apuntando a la URL pública del backend Staging + `/api/v1`. |
| Backend Django + Gunicorn | Render Web Service (Docker) | `render.yaml` en la raíz del repo backend. Health check: `/api/v1/health/`. |
| Base de datos | Render PostgreSQL | Conectada mediante `DATABASE_URL` (`fromDatabase` en `render.yaml`). El plan free tiene límites de retención/vencimiento; no usar como producción definitiva. |
| Archivos estáticos | WhiteNoise | Generados en build/arranque con `collectstatic`; se sirven desde la aplicación. |
| Archivos `MEDIA` | **Cloudflare R2 / Supabase Storage / S3** (recomendado) | `USE_S3_MEDIA=True`. Persistencia independiente del contenedor y de los redeploys. |
| Alternativa `MEDIA` | Render Persistent Disk | Requiere plan pago con disco montado. Montar en `/var/data/media`, definir `DJANGO_MEDIA_ROOT=/var/data/media` y `DJANGO_SERVE_MEDIA=True`. El plan free de Render usa disco efímero: **no sirve** para persistencia. |

Flujo de un archivo `MEDIA` en Staging:

- **Con S3/R2 (recomendado):** Django guarda el archivo en el bucket; `default_storage.url()` devuelve una URL firmada temporal (`AWS_QUERYSTRING_AUTH=True`, expiración por defecto 3600 s). `DJANGO_SERVE_MEDIA` debe quedar en `False`.
- **Con disco persistente:** Django escribe en `DJANGO_MEDIA_ROOT`; la aplicación sirve `/media/...` solo si `DJANGO_SERVE_MEDIA=True`.

## 3. Archivos de infraestructura

| Archivo | Propósito |
|---|---|
| `config/settings.py` | Variables de entorno, static/WhiteNoise, MEDIA local/S3, seguridad HTTPS, `MAILERS` de Django 6.1. |
| `config/urls.py` | Sirve `MEDIA` con `django.views.static.serve` cuando `DEBUG` o `SERVE_MEDIA`. |
| `requirements.txt` | Añade `gunicorn==27.0.1`, `whitenoise==6.12.0`, `django-storages==1.14.6`, `boto3==1.45.11`. |
| `Dockerfile` | Imagen `python:3.13-slim`, instala dependencias, usa entrypoint y arranca Gunicorn en `${PORT:-8000}`. |
| `docker-entrypoint.sh` | Ejecuta `collectstatic --noinput`, `migrate --noinput`; si `RUN_IMPORT_TUPA` es `true/True/1`, ejecuta `import_tupa`; luego `exec "$@"`. |
| `render.yaml` | Blueprint de servicio web Docker + base PostgreSQL para Staging. No contiene secretos. |
| `.env.example` | Plantilla de variables locales y de Staging. |
| `docker-compose.yml` | El backend usa el entrypoint; el comando queda en `runserver` para desarrollo. |
| `.github/workflows/ci.yml` | Ejecuta `collectstatic` antes de `manage.py test` en CI con `DJANGO_DEBUG=False`. |

## 4. Variables de entorno

### 4.1 Django y seguridad (Staging)

| Variable | Obligatoria | Ejemplo / valor |
|---|---|---|
| `DJANGO_DEBUG` | Sí | `False` |
| `DJANGO_SECRET_KEY` | Sí | Secreto largo y único (Render `generateValue: true`). |
| `DJANGO_ALLOWED_HOSTS` | Sí | `<servicio-backend>.onrender.com` (separado por comas si hay más). |
| `CORS_ALLOWED_ORIGINS` | Sí | `https://<frontend-staging>.vercel.app` |
| `CSRF_TRUSTED_ORIGINS` | Sí | `https://<frontend-staging>.vercel.app` |
| `JWT_ACCESS_MINUTES` | Opcional | `60` (vigencia del access token JWT). |
| `JWT_REFRESH_DAYS` | Opcional | `7` (vigencia del refresh token JWT). |
| `DJANGO_TRUST_PROXY_SSL_HEADER` | Recomendado en Render | `True` (`SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')`). |
| `DJANGO_SECURE_SSL_REDIRECT` | Recomendado en Render | `True` |
| `DJANGO_SECURE_COOKIES` | Recomendado en Render | `True` (activa `SESSION_COOKIE_SECURE` y `CSRF_COOKIE_SECURE`). |
| `DJANGO_SECURE_HSTS_SECONDS` | Opcional / `render.yaml` | `31536000` en Staging HTTPS. Para activar primero en un dominio nuevo, valor bajo (p. ej. `3600`) y subir después. |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | No | `False` por defecto; activar solo si todos los subdominios son HTTPS. |
| `DJANGO_SECURE_HSTS_PRELOAD` | No | `False` por defecto; no activar sin revisar dominios afectados. |
| `DATABASE_URL` | Sí en Render | Enlace desde PostgreSQL de Render; también acepta `DB_ENGINE=postgresql` + `DB_*` o SQLite local por defecto. |

> Nota: `check --deploy` con `DJANGO_SECURE_HSTS_SECONDS>0` emite las advertencias `security.W005` y `security.W021` porque `HSTS_INCLUDE_SUBDOMAINS` y `HSTS_PRELOAD` quedan deliberadamente en `False`. Son advertencias esperadas y no bloquean el arranque.

### 4.2 Estáticos y MEDIA local

| Variable | Default | Notas |
|---|---|---|
| `DJANGO_STATIC_ROOT` | `<backend>/staticfiles` | En Render/Docker suele ser `/app/staticfiles`. `collectstatic` escribe ahí. |
| `DJANGO_MEDIA_ROOT` | `<backend>/media` | En Render con disco: `/var/data/media`. |
| `DJANGO_MEDIA_URL` | `/media/` | Normalizada con `/` inicial y final. |
| `DJANGO_SERVE_MEDIA` | Igual a `DEBUG` | Mantener `False` en Staging/Producción. En `DEBUG` Django sirve `/media/` para desarrollo; en producción los adjuntos se entregan por endpoint autenticado o URL firmada S3. |

Con `DEBUG=False`, Django usa `whitenoise.storage.CompressedManifestStaticFilesStorage` y añade `WhiteNoiseMiddleware`. Con `DEBUG=True`, usa el almacenamiento simple de Django y no añade WhiteNoise, para que `runserver` y los tests locales no requieran `collectstatic`.

### 4.3 S3-compatible (`USE_S3_MEDIA=True`)

| Variable | Ejemplo | Notas |
|---|---|---|
| `USE_S3_MEDIA` | `True` | Activa `storages.backends.s3.S3Storage` como almacenamiento por defecto. |
| `AWS_ACCESS_KEY_ID` | *(secreto)* | Credencial del proveedor. No versionar. |
| `AWS_SECRET_ACCESS_KEY` | *(secreto)* | Credencial del proveedor. No versionar. |
| `AWS_STORAGE_BUCKET_NAME` | `tupa-media-staging` | Bucket de archivos `MEDIA`. |
| `AWS_S3_ENDPOINT_URL` | `https://<account-id>.r2.cloudflarestorage.com` | Para R2/Supabase u otro S3-compatible. Omitir para AWS S3. |
| `AWS_S3_REGION_NAME` | `auto` (R2) / `us-east-1` | Región del proveedor. |
| `AWS_S3_CUSTOM_DOMAIN` | *(opcional)* | Dominio público/CDN si se configuró. |
| `AWS_S3_SIGNATURE_VERSION` | `s3v4` | Firma AWS v4. |
| `AWS_QUERYSTRING_AUTH` | `True` | URLs firmadas temporales; recomendable para archivos privados. |
| `AWS_QUERYSTRING_EXPIRE` | `3600` | Segundos de validez de la URL firmada. |

Comportamiento adicional fijado en `settings.py`: `AWS_DEFAULT_ACL=None` (bucket privado por defecto) y `AWS_S3_FILE_OVERWRITE=False` (evita sobrescribir archivos con el mismo nombre). Crear el bucket y las credenciales antes de activar `USE_S3_MEDIA=True`.

### 4.4 Arranque, Gunicorn, importación y email

| Variable | Default | Notas |
|---|---|---|
| `PORT` | `8000` | Render lo inyecta; Gunicorn escucha en `0.0.0.0:${PORT:-8000}`. |
| `GUNICORN_WORKERS` | `2` | Ajustar según plan/CPU. |
| `GUNICORN_TIMEOUT` | `60` | Segundos. |
| `RUN_IMPORT_TUPA` | `false` | En `render.yaml` está en `True` para poblar el catálogo en el primer despliegue. `import_tupa` usa `update_or_create` para procedimientos/requisitos y `get_or_create` para catálogo relacionado; puede repetirse. Si se desea evitar reimportar en cada reinicio, cambiarlo a `False` tras la carga inicial. |
| `RUN_SEED_DEMO_USERS` | `false` | Ejecuta `seed_demo_users` al arrancar (Docker/entrypoint). Habilitar cuando el comando de autenticación del Sprint 3 esté integrado. |
| `DJANGO_EMAIL_BACKEND` | `console` con `DEBUG=True`; `smtp` con `DEBUG=False` | Django 6.1 usa `MAILERS`; las variables `EMAIL_*` globales están deprecadas y no se definen. |
| `DJANGO_EMAIL_HOST` / `DJANGO_EMAIL_PORT` | `localhost` / `25` (`587` con TLS, `465` con SSL) | Configurar un proveedor real si se usará correo. |
| `DJANGO_EMAIL_HOST_USER` / `DJANGO_EMAIL_HOST_PASSWORD` | Vacío | Credenciales SMTP; no versionar. |
| `DJANGO_EMAIL_USE_TLS` / `DJANGO_EMAIL_USE_SSL` | `False` | Mutuamente excluyentes. |

## 5. Guía de despliegue en Render + Vercel

### 5.1 Prerrequisitos

1. Tener el backend en GitHub y la rama con esta preparación integrada en `dev` o `main`.
2. Cuenta en Render y acceso al repositorio `TEAM-DEV-SISTEM-TUPA-UNSAAC/backend`.
3. Para persistencia S3: bucket y credenciales creados (p. ej. Cloudflare R2).
4. Para el frontend: proyecto en Vercel conectado al repo frontend y la rama con el portal (PR #33).
5. Tener un superusuario de Staging creado manualmente si se desea usar `/admin/`; no se versiona ninguna credencial.

### 5.2 Backend en Render

1. En Render: **New → Blueprint** y seleccionar el repositorio backend. Render leerá `render.yaml` de la raíz.
2. Revisar los recursos propuestos: `tupa-backend-staging` (web Docker) y `tupa-postgres-staging` (PostgreSQL free).
3. Completar las variables marcadas con `sync: false`:
   - `DJANGO_ALLOWED_HOSTS`: hostname asignado por Render, p. ej. `tupa-backend-staging.onrender.com`.
   - `CORS_ALLOWED_ORIGINS`: URL pública del frontend Vercel.
   - `CSRF_TRUSTED_ORIGINS`: misma URL del frontend.
4. Si se usa S3/R2, añadir en Render las variables `USE_S3_MEDIA=True` y las `AWS_*` de la sección 4.3. No activar `DJANGO_SERVE_MEDIA` en ese caso.
5. Si se usa disco Render (requiere plan pago): añadir disco montado en `/var/data/media`, definir `DJANGO_MEDIA_ROOT=/var/data/media` y `DJANGO_SERVE_MEDIA=True`.
6. Verificar que `DATABASE_URL` esté enlazado al PostgreSQL (`fromDatabase` en `render.yaml`).
7. Desplegar. El entrypoint ejecutará en orden: `collectstatic`, `migrate`, `import_tupa` (si `RUN_IMPORT_TUPA=True`) y luego Gunicorn.
8. Confirmar la URL pública y actualizar `DJANGO_ALLOWED_HOSTS` si Render asignó un hostname distinto.

### 5.3 Frontend en Vercel

1. En Vercel, configurar en el proyecto frontend:
   - `NEXT_PUBLIC_API_URL=https://<hostname-backend-staging>/api/v1`
   - `CATALOGO_API_INTERNAL_URL=https://<hostname-backend-staging>/api/v1` (si el frontend renderiza desde servidor; ver README de la rama del portal).
2. Confirmar que las URLs de Vercel estén exactamente en `CORS_ALLOWED_ORIGINS` y `CSRF_TRUSTED_ORIGINS` del backend.
3. Redesplegar el frontend después de cambiar variables `NEXT_PUBLIC_*`.

### 5.4 Comandos locales equivalentes (sin Docker)

Para reproducir la configuración de Staging en local con SQLite, usar una carpeta temporal para `staticfiles`/`media`, `DJANGO_DEBUG=False` y ejecutar:

```bash
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py check --deploy
python manage.py test
```

El entrypoint de Docker ejecuta automáticamente los dos primeros comandos antes de lanzar Gunicorn.

## 6. Verificación local ejecutada

Verificación realizada en Windows con el entorno virtual temporal del proyecto y SQLite; no sustituye las pruebas contra el despliegue real.

| Escenario | Comando / condición | Resultado |
|---|---|---|
| Desarrollo predeterminado | `manage.py check` | `System check identified no issues (0 silenced)`; exit 0. |
| Migraciones | `manage.py makemigrations --check --dry-run` | `No changes detected`; exit 0. |
| Tests por defecto | `manage.py test -v 1` | **28/28 OK**; sin `UserWarning` de `staticfiles`. |
| Estáticos producción | `DJANGO_DEBUG=False`, `collectstatic --noinput` | `157 static files copied`, `453 post-processed`; `staticfiles.json` generado; asset admin hasheado (`base.<hash>.css`). |
| Tests con `DEBUG=False` | `collectstatic` previo + `manage.py test` | **28/28 OK** con CORS de `localhost:3000` permitido en el entorno de prueba. |
| `check --deploy` | flags de proxy/SSL/cookies/HSTS activos | Exit 0; quedan 2 advertencias esperadas (`security.W005` y `security.W021`) por HSTS include-subdomains/preload en `False`. |
| Runtime Staging local | Cliente Django con `X-Forwarded-Proto: https` | `GET /api/v1/health/` → **200** `{"status":"ok","service":"tupa-backend"}`; `GET /static/admin/css/base.css` → **200** `text/css; charset="utf-8"`; `GET /media/staging-check.txt` con `DJANGO_SERVE_MEDIA=True` → **200** `media-ok`. |
| Configuración S3 | `USE_S3_MEDIA=True` con credenciales ficticias | `manage.py check` exit 0; backend seleccionado `storages.backends.s3.S3Storage`; opciones `bucket/endpoint/region/ACL/overwrite` cargadas; `url()` generó URL firmada AWS v4 sin llamada de red. **No se probó subida/descarga real en bucket.** |

Advertencia de seguridad: no usar credenciales ficticias fuera de esta verificación local; en Render cargar las credenciales reales como secretos.

## 7. Checklist de aceptación post-despliegue (cuando existan credenciales)

- [ ] `GET https://<backend-staging>/api/v1/health/` responde 200.
- [ ] `GET /api/v1/catalogo/procedimientos/` responde con los 115 procedimientos importados (o el estado real esperado de la base Staging).
- [ ] Preflight CORS desde `https://<frontend-staging>` devuelve `Access-Control-Allow-Origin` correcto; origen no permitido es rechazado.
- [ ] `https://<backend-staging>/admin/` carga sin error 400 por `CSRF_TRUSTED_ORIGINS`; los estáticos del admin cargan (200) y con cabeceras de caché.
- [ ] Migraciones aplicadas en PostgreSQL y `import_tupa` completado en el primer despliegue.
- [ ] Si se usa S3/R2: subir un archivo de prueba mediante el flujo de la aplicación y verificar que se guarda en el bucket; descargar mediante URL firmada; redeploy y confirmar que el archivo sigue disponible.
- [ ] Si se usa disco Render pago: subir archivo, redeploy y confirmar persistencia en `/var/data/media`.
- [ ] Confirmar que un redeploy no borra archivos `MEDIA` ni duplica datos del catálogo de forma problemática.
- [ ] Ejecutar `seed_demo_users` en Staging cuando el comando exista y validar login demo.
- [ ] Frontend Staging consume la API Staging (sin `localhost`) y las rutas del portal funcionan.

## 8. Bloqueos y pendientes para cerrar #23

1. **Sin despliegue ejecutado:** no hay credenciales cloud válidas ni acceso al panel de Render/Vercel desde el entorno de trabajo; además no hay Docker disponible localmente para construir/probar la imagen.
2. **Base de datos no migrada en Staging:** falta crear el PostgreSQL real, ejecutar migraciones y correr `import_tupa` contra esa base.
3. **Persistencia real no validada:** queda pendiente crear bucket R2/S3 (o disco Render pago), cargar credenciales reales y ejecutar una prueba de subida/descarga/redeploy.
4. **Funcionalidad faltante en `backend/dev`:**
   - No hay endpoints de autenticación/login demo ni comando `seed_demo_users`.
   - No hay endpoints de subida/visualización de PDF para trámites.
   Por tanto, la aceptación de persistencia de PDFs no puede completarse solo con el código actual de `backend/dev`; se requiere integrar los issues/PRs correspondientes o limitar la aceptación a la configuración de storage y al flujo de catálogo.
5. **Limitaciones del plan free de Render:** servicio web y PostgreSQL free tienen restricciones de recursos/retención; para persistencia con disco se requiere plan pago. No usar el plan free como entorno de producción definitivo.
6. **Correo:** `MAILERS` por defecto usa SMTP cuando `DEBUG=False`, pero no hay proveedor SMTP configurado ni endpoints que envíen correo actualmente; configurar antes de usar flujos de notificación.
7. **Frontend:** la integración real con Vercel depende de mergear/integrar el PR #33 y confirmar las variables `NEXT_PUBLIC_API_URL`/`CATALOGO_API_INTERNAL_URL` en la rama desplegada.

## 9. Rollback y operación

- **Rollback de aplicación:** en Render usar *Rollback* al deploy anterior o revertir el merge del PR en Git y redesplegar. El entrypoint volverá a ejecutar `collectstatic` y `migrate`; no ejecuta migraciones inversas automáticamente.
- **Rollback de configuración:** mantener `render.yaml` y `.env.example` versionados; los secretos viven solo en el panel del proveedor.
- **Archivos `MEDIA`:** con S3/R2 los archivos son independientes del contenedor y no se borran en un rollback de app. Con disco persistente Render, conservar el disco montado durante el rollback.
- **Importación del catálogo:** `RUN_IMPORT_TUPA=True` en el primer arranque; si se cambia a `False`, los redeploys no reejecutan `import_tupa` (útil si se editan datos manualmente en Staging).
- **Logs:** revisar logs del entrypoint (collectstatic/migrate/import) y de Gunicorn en Render; los errores de arranque suelen provenir de variables faltantes (`DJANGO_SECRET_KEY`, `DATABASE_URL`, credenciales S3) o de `DJANGO_ALLOWED_HOSTS`.

## 10. Referencias

- Issue backend #23: `[DEVOPS] Almacenamiento persistente MEDIA y despliegue de entorno Staging en la nube`.
- Rama local de preparación: `devops/staging-preparation` (basada en `origin/dev` `6d1dd56`).
- Frontend QA/portal: PR #33 `https://github.com/TEAM-DEV-SISTEM-TUPA-UNSAAC/frontend/pull/33` y PR #34 `https://github.com/TEAM-DEV-SISTEM-TUPA-UNSAAC/frontend/pull/34`.
- Documentos QA relacionados: `frontend/docs/qa/sprint-2-test-plan.md`.
