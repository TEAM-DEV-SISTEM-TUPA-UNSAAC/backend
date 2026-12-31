# TUPA Digital — Backend (API)

API REST del **Portal TUPA Digital UNSAAC**. Gestiona catálogo TUPA, autenticación JWT dual, expedientes/documentos, consulta rápida, subsanación y módulos administrativos (calificación, reportes, auditoría, catálogo normativo).

## Stack

- **Python 3.12+** (probado con 3.14) / Django **6.1.4** + **Django REST Framework 3.18.3**
- **SimpleJWT 5.5.1** (auth), **PostgreSQL** (prod) / SQLite (dev), **Gunicorn + WhiteNoise**
- Almacenamiento MEDIA: local (dev) o **S3-compatible** (R2/Supabase/AWS S3) para producción
- Docker / Docker Compose

## Arquitectura

```text
Next.js frontend ──/api/v1/* + JWT──▶ Django/DRF (Gunicorn)
                                       ├── PostgreSQL
                                       ├── staticfiles (WhiteNoise)
                                       └── MEDIA expedientes (privado; endpoint autenticado / S3 firmado)
```

## Requisitos

- Python 3.12+ (probado con 3.14)
- pip
- Docker y Docker Compose (opcional)

## Instalación local

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env   # Windows: Copy-Item .env.example .env
python manage.py migrate
python manage.py import_tupa
python manage.py seed_demo_users
python manage.py runserver
```

API: `http://localhost:8000/api/v1/` · Health: `/api/v1/health/` · Admin: `/admin/`

## Variables de entorno (resumen)

| Variable | Descripción | Default/local |
|---|---|---|
| `DJANGO_DEBUG` | Debug | `True` |
| `DJANGO_SECRET_KEY` | Secreto Django (obligatorio si DEBUG=False) | fallback solo dev |
| `DJANGO_ALLOWED_HOSTS` | Hosts permitidos | `localhost,127.0.0.1` |
| `DATABASE_URL` / `DB_*` | BD (PostgreSQL recomendado) | SQLite |
| `CORS_ALLOWED_ORIGINS` / `CSRF_TRUSTED_ORIGINS` | Origen frontend | `http://localhost:3000` |
| `JWT_ACCESS_MINUTES` / `JWT_REFRESH_DAYS` | Vigencia JWT | `60` / `7` |
| `DJANGO_MEDIA_ROOT` / `DJANGO_MEDIA_URL` | MEDIA | `backend/media`, `/media/` |
| `USE_S3_MEDIA` + `AWS_*` | MEDIA S3-compatible (prod) | off |
| `DJANGO_TRUST_PROXY_SSL_HEADER` / `DJANGO_SECURE_*` | HTTPS/proxy/HSTS/cookies | off en dev |
| `RUN_IMPORT_TUPA` / `RUN_SEED_DEMO_USERS` | Flags entrypoint Docker | `False` |

Ver `.env.example` y `docs/devops/produccion.md`.

## Comandos útiles

```bash
python manage.py migrate
python manage.py makemigrations --check --dry-run
python manage.py import_tupa --dry-run   # validar CSV (115 trámites / 439 requisitos)
python manage.py import_tupa
python manage.py seed_demo_users          # idempotente
python manage.py seed_demo_users --reset-passwords
python manage.py createsuperuser
python manage.py test
```

## Endpoints principales (`/api/v1/`)

| Método | Ruta | Auth | Descripción |
|---|---|---:|---|
| GET | `health/` | No | Health check |
| POST | `auth/ciudadano/registro/` | No | Registro ciudadano |
| POST | `auth/ciudadano/login/` | No | Login DNI/contraseña |
| POST | `auth/personal/login/` | No | Login institucional |
| POST | `auth/refresh/` | Refresh | Refresh JWT |
| GET | `auth/me/` | JWT | Perfil actual |
| POST | `auth/logout/` | JWT | Logout |
| GET | `identidad/reniec/<dni>/` | JWT | Identidad simulada (RENIEC mock) |
| GET/POST | `catalogo/procedimientos/`... | No/según | Catálogo público (list/detail/kpis/filtros) |
| POST | `solicitudes/` | JWT ciudadano | Crear solicitud (multipart, PDFs) |
| GET | `mis-solicitudes/` | JWT | Bandeja ciudadano |
| POST | `solicitudes/consulta-rapida/` | No (clave) | Consulta por número+clave |
| GET | `solicitudes/<nro>/` | JWT dueño/personal o clave | Detalle/seguimiento |
| GET | `solicitudes/<nro>/documentos/<id>/` | mismo criterio | Descarga segura (privada) |
| POST | `solicitudes/<nro>/subsanar/` | JWT titular | Subsanación |
| GET/POST | `admin/expedientes/*` | Personal | Bandeja admin, alertas, registro presencial, calificación, dictamen, ZIP |
| GET | `admin/reportes/*`, `admin/auditoria/` | Personal/admin | KPIs, auditoría, export CSV |
| CRUD | `admin/catalogo/*` | Admin | Gestión normativa catálogo/requisitos |

> Detalle completo en `api/urls.py` y `docs/devops/produccion.md`.

## Docker

```bash
docker compose up --build
# Backend: http://localhost:8000
```

`docker-entrypoint.sh` ejecuta `collectstatic`, `migrate` y opcionalmente `import_tupa`/`seed_demo_users` (flags env).

## Seguridad / MEDIA

- Producción: `DJANGO_DEBUG=False`, secret/hosts/CORS/CSRF por env, HTTPS/HSTS/cookies seguras, proxy SSL.
- `media/expedientes/` **no es público** en staging/prod: descarga por endpoint autenticado o URL firmada S3 (`USE_S3_MEDIA=True`, bucket privado).
- Validación de adjuntos: PDF/imagen permitida según tipo, tamaño y verificación de contenido.

## Tests

```bash
python manage.py test
# CI usa DJANGO_MEDIA_ROOT temporal
```

## Docs

- `docs/devops/staging.md` — staging
- `docs/devops/produccion.md` — producción, checklist, rollback, cuentas demo
