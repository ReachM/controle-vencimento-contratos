"""Envia o resumo diário de pendências. Agende para rodar uma vez por dia."""
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from contas.notificacoes import enviar
from contratos.models import Configuracao
from contratos.resumo import corpo_email, montar_resumos


class Command(BaseCommand):
    help = "Envia por e-mail o resumo diário. Não repete no mesmo dia, salvo com --forcar."

    def add_arguments(self, parser):
        parser.add_argument("--forcar", action="store_true", help="Envia mesmo que já tenha enviado hoje.")

    def handle(self, *args, **opcoes):
        if not settings.EMAIL_ATIVO:
            self.stdout.write("E-mail não configurado (EMAIL_HOST vazio): nada foi enviado.")
            return
        hoje = timezone.localdate()
        config = Configuracao.obter()
        if config.ultimo_resumo == hoje and not opcoes["forcar"]:
            self.stdout.write("O resumo de hoje já foi enviado.")
            return
        enviados = 0
        for usuario, resumo in montar_resumos(hoje).items():
            if enviar("Resumo diário de contratos", corpo_email(usuario, resumo), [usuario.email]):
                enviados += 1
        Configuracao.objects.filter(pk=config.pk).update(ultimo_resumo=hoje)
        self.stdout.write(self.style.SUCCESS(f"Resumos enviados: {enviados}."))
