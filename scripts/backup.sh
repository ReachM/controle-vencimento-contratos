#!/bin/sh
# Backup do banco e dos arquivos anexados: Diário Oficial e OB (instalação com Docker).
# Uso: sh scripts/backup.sh /caminho/do/outro/disco
# Guarde em OUTRO disco ou OUTRA máquina: backup no mesmo disco não protege contra falha do disco.
# Agendamento diário às 22h (crontab -e):
#   0 22 * * * cd /opt/contratos && sh scripts/backup.sh /mnt/backup >> /var/log/contratos-backup.log 2>&1
set -eu
DESTINO="${1:-}"
if [ -z "$DESTINO" ]; then
    echo "Informe a pasta de destino. Ex.: sh scripts/backup.sh /mnt/backup" >&2
    exit 1
fi
RETENCAO_DIAS="${RETENCAO_DIAS:-30}"
DATA="$(date +%Y-%m-%d_%H%M)"
mkdir -p "$DESTINO"

docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$DESTINO/banco-$DATA.sql.gz.tmp"
mv "$DESTINO/banco-$DATA.sql.gz.tmp" "$DESTINO/banco-$DATA.sql.gz"

docker compose exec -T app tar -czf - -C /dados arquivos > "$DESTINO/arquivos-$DATA.tar.gz.tmp"
mv "$DESTINO/arquivos-$DATA.tar.gz.tmp" "$DESTINO/arquivos-$DATA.tar.gz"

find "$DESTINO" -name 'banco-*.sql.gz' -mtime "+$RETENCAO_DIAS" -delete
find "$DESTINO" -name 'arquivos-*.tar.gz' -mtime "+$RETENCAO_DIAS" -delete
echo "Backup concluído em $DESTINO ($DATA)."
