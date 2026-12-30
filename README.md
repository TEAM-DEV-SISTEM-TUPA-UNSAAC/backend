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

## Seeder del catálogo

El comando idempotente `import_tupa` importa el catálogo oficial desde `api/data/tupa_procedimientos.csv` y `api/data/tupa_requisitos.csv` (disponible en la rama `back_comand_seeder` mientras se integra a `dev`).

```bash
# Validar y contar registros sin modificar la base de datos
python manage.py import_tupa --dry-run

# Importar o actualizar el catálogo
python manage.py import_tupa
```

El seeder valida columnas, duplicados y cantidades de requisitos antes de escribir; usa `update_or_create` dentro de una transacción para poder ejecutarse repetidamente sin duplicar datos.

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

## Pruebas

```bash
python manage.py test
```

## Docker

```bash
docker compose up --build
```

El `docker-compose.yml` levanta PostgreSQL 17 y el backend en `http://localhost:8000`, aplica las migraciones al iniciar y permite configurar las variables desde `.env` o desde el entorno.
