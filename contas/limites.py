"""Limite de tentativas: login, código de instalação e solicitações de cadastro."""
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import TentativaAcesso


@dataclass(frozen=True)
class Regra:
    maximo: int
    bloqueio_segundos: int


LOGIN = Regra(maximo=5, bloqueio_segundos=15 * 60)
INSTALACAO = Regra(maximo=5, bloqueio_segundos=15 * 60)
SOLICITACAO = Regra(maximo=5, bloqueio_segundos=60 * 60)


def ip_do_cliente(request):
    if settings.CONFIAR_PROXY:
        ip = request.headers.get("X-Real-IP", "").strip()
        if ip:
            return ip[:45]
    return request.META.get("REMOTE_ADDR", "")[:45]


def segundos_bloqueado(chave, ip):
    """Tempo restante de bloqueio, em segundos (0 se não estiver bloqueado)."""
    registro = TentativaAcesso.objects.filter(chave=chave, ip=ip).first()
    if not registro or not registro.bloqueado_ate:
        return 0
    return max(0, int((registro.bloqueado_ate - timezone.now()).total_seconds()))


def registrar_falha(chave, ip, regra):
    agora = timezone.now()
    with transaction.atomic():
        registro, _ = TentativaAcesso.objects.select_for_update().get_or_create(chave=chave, ip=ip)
        # Falhas antigas deixam de contar depois de um período sem novas tentativas.
        janela = timedelta(seconds=regra.bloqueio_segundos)
        if registro.ultima_falha and agora - registro.ultima_falha > janela:
            registro.falhas = 0
        registro.falhas += 1
        registro.ultima_falha = agora
        registro.bloqueado_ate = None
        if registro.falhas >= regra.maximo:
            registro.bloqueado_ate = agora + janela
            registro.falhas = 0
        registro.save()
    TentativaAcesso.objects.filter(ultima_falha__lt=agora - timedelta(days=1)).delete()


def limpar(chave, ip):
    TentativaAcesso.objects.filter(chave=chave, ip=ip).delete()


def texto_espera(segundos):
    minutos = max(1, (segundos + 59) // 60)
    return f"{minutos} minuto{'s' if minutos > 1 else ''}"
