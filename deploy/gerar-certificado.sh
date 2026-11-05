#!/bin/sh
# Gera um certificado próprio para uso na rede interna, válido por 5 anos.
# Uso: sh deploy/gerar-certificado.sh 192.168.0.10
# O navegador mostra um alerta até o arquivo servidor.crt ser instalado como confiável em cada computador.
set -eu
if [ $# -ne 1 ]; then
    echo "Informe o IP ou o nome do servidor. Ex.: sh deploy/gerar-certificado.sh 192.168.0.10" >&2
    exit 1
fi
ALVO="$1"
PASTA="$(dirname "$0")/certs"
mkdir -p "$PASTA"
case "$ALVO" in
    *[!0-9.]*) SAN="DNS:$ALVO" ;;
    *) SAN="IP:$ALVO" ;;
esac
openssl req -x509 -nodes -newkey rsa:2048 -days 1825 \
    -keyout "$PASTA/servidor.key" -out "$PASTA/servidor.crt" \
    -subj "/O=SEPLAN-TO/CN=$ALVO" -addext "subjectAltName=$SAN"
chmod 600 "$PASTA/servidor.key"
echo "Certificado criado em $PASTA para $ALVO."
