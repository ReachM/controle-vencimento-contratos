#!/bin/sh
# Restaura um backup (instalação com Docker). APAGA os dados atuais do banco e os arquivos.
# Uso: sh scripts/restaurar.sh /mnt/backup/banco-AAAA-MM-DD_HHMM.sql.gz /mnt/backup/arquivos-AAAA-MM-DD_HHMM.tar.gz
#
# Backups criptografados (.sql.gz.gpg e .tar.gz.gpg): defina BACKUP_SENHA_ARQUIVO apontando para o
# arquivo com a senha usada no backup. Ex.:
#   BACKUP_SENHA_ARQUIVO=/etc/contratos/backup.senha sh scripts/restaurar.sh banco-....sql.gz.gpg arquivos-....tar.gz.gpg
set -eu
if [ $# -ne 2 ] || [ ! -f "$1" ] || [ ! -f "$2" ]; then
    echo "Uso: sh scripts/restaurar.sh <banco-....sql.gz[.gpg]> <arquivos-....tar.gz[.gpg]>" >&2
    exit 1
fi
BACKUP_SENHA_ARQUIVO="${BACKUP_SENHA_ARQUIVO:-}"
for arg in "$1" "$2"; do
    case "$arg" in
        *.gpg)
            if [ -z "$BACKUP_SENHA_ARQUIVO" ] || [ ! -f "$BACKUP_SENHA_ARQUIVO" ]; then
                echo "Backup criptografado (.gpg): defina BACKUP_SENHA_ARQUIVO apontando para o arquivo com a senha." >&2
                exit 1
            fi ;;
    esac
done
printf 'Isto APAGA os dados atuais e restaura o backup. Digite RESTAURAR para continuar: '
read -r RESPOSTA
[ "$RESPOSTA" = "RESTAURAR" ] || { echo "Cancelado."; exit 1; }

# Emite no stdout o conteúdo do backup, descriptografando quando for .gpg.
ler() {
    case "$1" in
        *.gpg) gpg --batch --quiet --decrypt --passphrase-file "$BACKUP_SENHA_ARQUIVO" "$1" ;;
        *) cat "$1" ;;
    esac
}

docker compose stop app agendador nginx
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE \"$POSTGRES_DB\";" -c "CREATE DATABASE \"$POSTGRES_DB\";"'
ler "$1" | gunzip -c | docker compose exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
ler "$2" | docker compose run --rm -T --no-deps --entrypoint sh app -c 'rm -rf /dados/arquivos/* && tar -xzf - -C /dados'
docker compose up -d
echo "Backup restaurado."
