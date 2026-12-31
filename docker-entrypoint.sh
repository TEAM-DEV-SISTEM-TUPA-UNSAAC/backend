#!/bin/sh
set -eu

is_true() {
    case "${1:-false}" in
        [Tt][Rr][Uu][Ee]|1) return 0 ;;
        *) return 1 ;;
    esac
}

python manage.py collectstatic --noinput
python manage.py migrate --noinput

if is_true "${RUN_IMPORT_TUPA:-false}"; then
    python manage.py import_tupa
fi

if is_true "${RUN_SEED_DEMO_USERS:-false}"; then
    python manage.py seed_demo_users
fi

exec "$@"
