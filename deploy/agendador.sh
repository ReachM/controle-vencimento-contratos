#!/bin/sh
# Tarefas diárias: resumo por e-mail e limpeza de sessões expiradas. Roda às 07:00 (fuso do contêiner).
set -u
HORARIO="${HORARIO_RESUMO:-07:00}"
while true; do
    if [ "$(date +%H:%M)" = "$HORARIO" ]; then
        python manage.py enviar_resumo_diario || echo "Falha no resumo diário"
        python manage.py clearsessions || echo "Falha na limpeza de sessões"
        sleep 60
    fi
    sleep 20
done
