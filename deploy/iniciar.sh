#!/bin/sh
# Prepara o banco e os arquivos estáticos e inicia a aplicação.
#
# Este script roda SÓ dentro do contêiner Docker. O bind em 0.0.0.0 é necessário porque o Nginx
# está em outro contêiner e alcança este por app:8000 na rede interna do Docker; a porta 8000 nunca
# é publicada no host (veja docker-compose.yml: só o Nginx expõe 80/443). Fora do Docker, use o
# systemd (deploy/contratos.service), que escuta em 127.0.0.1:8000 — não rode este script no host.
set -e
python manage.py migrate --noinput
python manage.py collectstatic --noinput
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 60 --access-logfile -
