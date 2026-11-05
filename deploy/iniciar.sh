#!/bin/sh
# Prepara o banco e os arquivos estáticos e inicia a aplicação.
set -e
python manage.py migrate --noinput
python manage.py collectstatic --noinput
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 60 --access-logfile -
