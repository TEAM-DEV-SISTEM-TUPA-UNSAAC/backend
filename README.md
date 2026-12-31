# TUPA UNSAAC - Backend

API REST del Portal TUPA de la UNSAAC, construida con Django, Django REST Framework y PostgreSQL/SQLite.

## Requisitos

- Python 3.12 o superior
- pip
- Docker y Docker Compose (opcional, para ejecución contenerizada)

## Estructura del proyecto

```text
backend/
├── api/                  # App principal: modelos, admin, vistas, paginación y migraciones
├── config/               # Configuración Django: settings, urls, wsgi/asgi y carga de entorno
├── manage.py
├── requirements.txt      # Dependencias Python fijadas por versión
├── .env.example          # Plantilla de variables de entorno
├── Dockerfile
└── docker-compose.yml
```

## Instalación local

```bash
cd backend

python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# Linux / macOS
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Variables de entorno

Copia la plantilla y ajusta los valores locales:

```bash
# Windows (PowerShell)
Copy-Item .env.example .env

# Linux / macOS
cp .env.example .env
```

El archivo `.env` es local y no se versiona. Variables principales:

| Variable | Descripción | Valor por defecto |
| --- | --- | --- |
| `DJANGO_DEBUG` | Modo depuración | `True` |
| `DJANGO_SECRET_KEY` | Clave secreta de Django | Fallback solo para desarrollo |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos, separados por coma | `localhost,127.0.0.1` |
| `DATABASE_URL` | URL de conexión de base de datos | Vacío (usa SQLite) |
| `DB_ENGINE` | Motor de BD cuando no se usa `DATABASE_URL` | Vacío (usa SQLite) |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Parámetros de PostgreSQL | Ver `.env.example` |
| `SQLITE_PATH` | Ruta alterna del archivo SQLite | `backend/db.sqlite3` |
| `CORS_ALLOWED_ORIGINS` | Orígenes CORS permitidos | `http://localhost:3000,http://127.0.0.1:3000` |
| `CORS_ALLOW_CREDENTIALS` | Permitir credenciales CORS | `True` |
| `CSRF_TRUSTED_ORIGINS` | Orígenes confiables para CSRF | Igual a CORS |
| `JWT_ACCESS_MINUTES` | Vigencia del access token JWT en minutos | `60` |
| `JWT_REFRESH_DAYS` | Vigencia del refresh token JWT en días | `7` |
| `DJANGO_MEDIA_ROOT` | Directorio de archivos `MEDIA` | `backend/media` (`/app/media` en Docker Compose) |
| `DJANGO_MEDIA_URL` | URL base de `MEDIA` | `/media/` |
| `DJANGO_SERVE_MEDIA` | Servir `/media/` desde Django | Igual a `DJANGO_DEBUG` (`True` en Docker Compose) |
| `RUN_IMPORT_TUPA` | Ejecutar `import_tupa` en el entrypoint Docker | `False` |
| `RUN_SEED_DEMO_USERS` | Ejecutar `seed_demo_users` en el entrypoint Docker | `False` |

## Migraciones

Las migraciones viven en `api/migrations/` y deben versionarse junto con los modelos.

```bash
# Aplicar migraciones
python manage.py migrate

# Crear migraciones tras modificar modelos
python manage.py makemigrations

# Revisar estado de migraciones
python manage.py showmigrations
```

## Datos iniciales

### Catálogo TUPA

El comando idempotente `import_tupa` importa el catálogo oficial desde `api/data/tupa_procedimientos.csv` y `api/data/tupa_requisitos.csv`.

```bash
# Validar y contar registros sin modificar la base de datos
python manage.py import_tupa --dry-run

# Importar o actualizar el catálogo
python manage.py import_tupa
```

El seeder valida columnas, duplicados y cantidades de requisitos antes de escribir; usa `update_or_create` dentro de una transacción para poder ejecutarse repetidamente sin duplicar datos.

### Usuarios demo

El comando idempotente `seed_demo_users` se incorpora con el módulo de autenticación JWT del Sprint 3 y crea las cuentas demo (ciudadano, operador, evaluador y administrador) sin duplicarlas:

```bash
python manage.py seed_demo_users
```

En Docker puede ejecutarse automáticamente al arrancar con `RUN_SEED_DEMO_USERS=True`; antes de integrar el módulo de autenticación, mantener ese flag en `False`.

## Ejecución

```bash
python manage.py runserver
```

- API: `http://localhost:8000/api/v1/`
- Health check: `http://localhost:8000/api/v1/health/`
- Django Admin: `http://localhost:8000/admin/`

Para crear un usuario administrador:

```bash
python manage.py createsuperuser
```

## Expedientes ciudadanos

Las rutas incluyen el prefijo `/api/v1/`.

| Solicitud | Acceso y respuesta |
| --- | --- |
| `GET mis-solicitudes/` | JWT. Devuelve una página de expedientes del usuario, del más reciente al más antiguo. Admite `grupo=en_curso`, `grupo=historial` y `estado`. |
| `POST solicitudes/` | JWT y `multipart/form-data`. Presenta un trámite virtual activo y devuelve `201` con el detalle, la clave web y los adjuntos foliados. |
| `GET solicitudes/{numero_expediente}/` | JWT del titular o de personal autorizado. En una consulta anónima se exige la `clave` del expediente. Incluye documentos, trazabilidad y días hábiles. |
| `GET solicitudes/{numero_expediente}/documentos/{id}/` | Aplica el mismo acceso que el detalle. Usa `url_descarga` del documento y conserva el JWT o la clave de la consulta. |
| `POST solicitudes/{numero_expediente}/subsanar/` | JWT del titular. Recibe un multipart con `documento_<id>` por archivo observado y `aclaracion_ciudadano` opcional. Devuelve el expediente actualizado. |

Los estados aprobados y rechazados corresponden a `historial`. El listado incluye `fecha_resolucion` cuando está registrada. La subsanación exige un plazo vigente y admite PDF de hasta 15 MB, o de hasta 25 MB si el requisito es de sílabos. Para comprobantes admite PDF, JPG o PNG de hasta 10 MB.

Para presentar una solicitud, envía `procedimiento_codigo`, `dni_administrado`, `nombre_administrado`, `correo_administrado`, `telefono_administrado` y `declaracion_jurada_aceptada=true`. Adjunta un archivo por requisito obligatorio en `requisito_<id>` usando el ID devuelto por el catálogo. Se admite PDF de hasta 15 MB, PDF de hasta 25 MB para sílabos y también JPG o PNG para DNI. Si el trámite tiene costo, envía `numero_operacion_pago`, `fecha_pago` en formato `YYYY-MM-DD` y `voucher` en PDF, JPG o PNG de hasta 10 MB. La foliación sigue el orden del catálogo, con un folio por página de PDF o imagen y el comprobante al final.

En almacenamiento S3 o servidores de archivos, mantén el prefijo `expedientes/` privado y usa el endpoint de descarga. Los documentos se descargan como adjuntos y conservan su nombre original.

### Consulta rápida e identidad simulada

- `POST /api/v1/solicitudes/consulta-rapida/` admite JSON con `numero_expediente` y `clave_seguridad`. Ignora espacios y mayúsculas al comparar. Devuelve el estado, `etapa_actual`, `timeline` de cinco etapas, plazo legal, unidad y documentos foliados. Cada etapa tiene `etapa`, `titulo`, `estado` (`COMPLETADA`, `ACTUAL` o `PENDIENTE`) y `fecha` cuando está registrada. Para descargar, usa `url_descarga` con la clave ingresada como `?clave=...`. La consulta devuelve el mismo mensaje si el expediente no existe o la clave es incorrecta.
- `GET /api/v1/identidad/reniec/{dni}/` requiere JWT y exactamente ocho dígitos. Devuelve `validado`, `modo: "simulacion"`, `dni`, `nombres` y `apellidos`. Si el perfil existe, su titular y el personal autorizado pueden consultar sus nombres registrados. Los demás DNI reciben datos de demostración determinísticos. El servicio funciona localmente sin PIDE ni RENIEC.

## Pruebas

```bash
python manage.py test
```

Para evitar que las pruebas de carga de archivos escriban en `backend/media`, usar un `MEDIA_ROOT` temporal (como hace el CI):

```bash
# Linux / macOS
DJANGO_MEDIA_ROOT="$(mktemp -d)" python manage.py test

# Windows (PowerShell)
$env:DJANGO_MEDIA_ROOT = Join-Path $env:TEMP "tupa-media-test"; python manage.py test
```

## Docker

```bash
docker compose up --build
```

El `docker-compose.yml` levanta PostgreSQL 17 y el backend en `http://localhost:8000`, aplica migraciones y `collectstatic` al iniciar mediante `docker-entrypoint.sh`, y permite configurar las variables desde `.env` o desde el entorno.

- Los archivos `MEDIA` se guardan en el volumen persistente `media_data`, montado en `/app/media` (`DJANGO_MEDIA_ROOT=/app/media`). `docker compose down` conserva los archivos; `docker compose down -v` elimina también `media_data`.
- `JWT_ACCESS_MINUTES` y `JWT_REFRESH_DAYS` configuran la vigencia de los tokens JWT (`60` minutos y `7` días por defecto).
- `RUN_IMPORT_TUPA=True` ejecuta `python manage.py import_tupa` al arrancar el contenedor para poblar el catálogo.
- `RUN_SEED_DEMO_USERS=True` ejecuta `python manage.py seed_demo_users` al arrancar; requiere que el comando de autenticación del Sprint 3 esté integrado.
- `DJANGO_SERVE_MEDIA=True` (valor por defecto en Compose) sirve `/media/` desde Django para desarrollo local; en producción/Staging usar S3-compatible o un servidor de archivos adecuado.
