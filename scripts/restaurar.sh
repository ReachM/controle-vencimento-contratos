#!/bin/sh
# Restaura um backup (instalação com Docker). APAGA os dados atuais do banco e os arquivos.
# Uso: sh scripts/restaurar.sh /mnt/backup/banco-AAAA-MM-DD_HHMM.sql.gz /mnt/backup/arquivos-AAAA-MM-DD_HHMM.tar.gz
set -eu
if [ $# -ne 2 ] || [ ! -f "$1" ] || [ ! -f "$2" ]; then
    echo "Uso: sh scripts/restaurar.sh <banco-....sql.gz> <arquivos-....tar.gz>" >&2
    exit 1
fi
printf 'Isto APAGA os dados atuais e restaura o backup. Digite RESTAURAR para continuar: '
read -r RESPOSTA
[ "$RESPOSTA" = "RESTAURAR" ] || { echo "Cancelado."; exit 1; }

docker compose stop app agendador nginx
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE \"$POSTGRES_DB\";" -c "CREATE DATABASE \"$POSTGRES_DB\";"'
gunzip -c "$1" | docker compose exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
docker compose run --rm -T --no-deps --entrypoint sh app -c 'rm -rf /dados/arquivos/* && tar -xzf - -C /dados' < "$2"
docker compose up -d
echo "Backup restaurado."
