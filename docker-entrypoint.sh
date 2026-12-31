#!/bin/sh
set -eu

python manage.py collectstatic --noinput
python manage.py migrate --noinput

case "${RUN_IMPORT_TUPA:-false}" in
    [Tt][Rr][Uu][Ee]|1)
        python manage.py import_tupa
        ;;
esac

exec "$@"
