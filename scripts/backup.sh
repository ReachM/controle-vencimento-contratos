#!/bin/sh
# Backup do banco e dos arquivos anexados: Diário Oficial e OB (instalação com Docker).
# Uso: sh scripts/backup.sh /caminho/do/outro/disco
# Guarde em OUTRO disco ou OUTRA máquina: backup no mesmo disco não protege contra falha do disco.
#
# Criptografia (opcional): defina BACKUP_SENHA_ARQUIVO apontando para um arquivo (permissão 600) com
# a senha. Os backups saem como .sql.gz.gpg e .tar.gz.gpg (GPG simétrico, AES256). Sem a variável, o
# comportamento é o de sempre. Sem a senha não é possível restaurar: guarde-a em local seguro.
#
# Agendamento diário às 22h (crontab -e):
#   0 22 * * * cd /opt/contratos && BACKUP_SENHA_ARQUIVO=/etc/contratos/backup.senha sh scripts/backup.sh /mnt/backup >> /var/log/contratos-backup.log 2>&1
set -eu
umask 077  # arquivos criados com permissão 600
DESTINO="${1:-}"
if [ -z "$DESTINO" ]; then
    echo "Informe a pasta de destino. Ex.: sh scripts/backup.sh /mnt/backup" >&2
    exit 1
fi
RETENCAO_DIAS="${RETENCAO_DIAS:-30}"
BACKUP_SENHA_ARQUIVO="${BACKUP_SENHA_ARQUIVO:-}"
if [ -n "$BACKUP_SENHA_ARQUIVO" ]; then
    if [ ! -f "$BACKUP_SENHA_ARQUIVO" ]; then
        echo "BACKUP_SENHA_ARQUIVO aponta para um arquivo inexistente: $BACKUP_SENHA_ARQUIVO" >&2
        exit 1
    fi
    SUFIXO=".gpg"
else
    SUFIXO=""
fi
DATA="$(date +%Y-%m-%d_%H%M)"
mkdir -p "$DESTINO"

# Grava o stdin no arquivo $1 (acrescentando .gpg quando há criptografia), de forma atômica.
gravar() {
    final="$1$SUFIXO"
    tmp="$final.tmp"
    if [ -n "$BACKUP_SENHA_ARQUIVO" ]; then
        gpg --batch --yes --symmetric --cipher-algo AES256 --passphrase-file "$BACKUP_SENHA_ARQUIVO" -o "$tmp"
    else
        cat > "$tmp"
    fi
    mv "$tmp" "$final"
}

docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip | gravar "$DESTINO/banco-$DATA.sql.gz"
docker compose exec -T app tar -czf - -C /dados arquivos | gravar "$DESTINO/arquivos-$DATA.tar.gz"

find "$DESTINO" -name 'banco-*.sql.gz' -mtime "+$RETENCAO_DIAS" -delete
find "$DESTINO" -name 'banco-*.sql.gz.gpg' -mtime "+$RETENCAO_DIAS" -delete
find "$DESTINO" -name 'arquivos-*.tar.gz' -mtime "+$RETENCAO_DIAS" -delete
find "$DESTINO" -name 'arquivos-*.tar.gz.gpg' -mtime "+$RETENCAO_DIAS" -delete
echo "Backup concluído em $DESTINO ($DATA)."
