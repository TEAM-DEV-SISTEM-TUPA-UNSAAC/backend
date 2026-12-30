import os
from pathlib import Path
from urllib.parse import unquote, urlparse


def load_dotenv(env_path: Path) -> None:
    """Carga variables desde un archivo .env local sin sobrescribir variables ya exportadas."""
    if not env_path.is_file():
        return

    for raw_line in env_path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('export '):
            line = line[len('export '):].strip()
        if '=' not in line:
            continue

        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]

        os.environ.setdefault(key, value)


def get_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on', 'si', 'sí')


def get_list_env(name: str, default: list[str] | None = None) -> list[str]:
    raw = os.getenv(name)
    if raw is None:
        return list(default or [])
    return [item.strip() for item in raw.split(',') if item.strip()]


def parse_database_url(database_url: str, base_dir: Path) -> dict:
    parsed = urlparse(database_url)
    scheme = parsed.scheme.lower()

    if scheme in ('postgres', 'postgresql', 'pgsql'):
        config = {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': unquote(parsed.path.lstrip('/')),
            'USER': unquote(parsed.username or ''),
            'PASSWORD': unquote(parsed.password or ''),
            'HOST': parsed.hostname or 'localhost',
            'PORT': str(parsed.port or 5432),
        }
        return config

    if scheme == 'sqlite':
        path = unquote(parsed.path)
        if not path or path == '/:memory:':
            db_name = ':memory:'
        elif path.startswith('//'):
            db_name = path[1:]
        else:
            db_name = base_dir / path.lstrip('/')
        return {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': db_name,
        }

    raise ValueError(f'Esquema de DATABASE_URL no soportado: {scheme}')


def get_database_config(base_dir: Path) -> dict:
    database_url = os.getenv('DATABASE_URL', '').strip()
    if database_url:
        return parse_database_url(database_url, base_dir)

    db_engine = os.getenv('DB_ENGINE', '').strip().lower()
    if db_engine in ('postgres', 'postgresql', 'django.db.backends.postgresql'):
        return {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'tupa_db'),
            'USER': os.getenv('DB_USER', 'postgres'),
            'PASSWORD': os.getenv('DB_PASSWORD', ''),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
        }

    sqlite_name = os.getenv('SQLITE_PATH', '').strip()
    return {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': Path(sqlite_name) if sqlite_name else base_dir / 'db.sqlite3',
    }
