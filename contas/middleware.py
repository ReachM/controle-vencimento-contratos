"""Regras de acesso aplicadas a todas as requisições."""
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.urls import reverse

from auditoria.servicos import registrar

from .utils import redirecionar


class ExigeLogin(LoginRequiredMiddleware):
    """Bloqueia por padrão. Em chamadas HTMX, manda o navegador inteiro para o login."""

    def handle_no_permission(self, request, view_func):
        if request.headers.get("HX-Request") == "true":
            return redirecionar(request, reverse(settings.LOGIN_URL))
        return super().handle_no_permission(request, view_func)


class ExpiracaoSessao:
    """Encerra por inatividade as sessões sem "Manter conectado"."""

    INTERVALO_GRAVACAO = 60  # segundos; evita gravar a sessão a cada clique

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not request.session.get("manter_conectado"):
            agora = int(time.time())
            ultima = request.session.get("ultima_atividade", agora)
            if agora - ultima > settings.SESSAO_INATIVIDADE_SEGUNDOS:
                registrar(request, "logout", "Usuario", request.user.pk, "Sessão encerrada por inatividade")
                logout(request)
                messages.info(request, "Sua sessão expirou por inatividade. Entre novamente.")
            elif "ultima_atividade" not in request.session or agora - ultima >= self.INTERVALO_GRAVACAO:
                request.session["ultima_atividade"] = agora
        return self.get_response(request)


class TrocaSenhaObrigatoria:
    """Quem recebeu senha definida pelo administrador precisa trocá-la antes de usar o sistema."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not (request.user.is_authenticated and request.user.deve_trocar_senha):
            return None
        permitidas = {reverse("contas:trocar_senha"), reverse("contas:sair")}
        if request.path in permitidas:
            return None
        return redirecionar(request, reverse("contas:trocar_senha"))


class PoliticaConteudo:
    """Só permite scripts e demais recursos servidos pelo próprio sistema."""

    POLITICA = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        resposta = self.get_response(request)
        resposta.headers.setdefault("Content-Security-Policy", self.POLITICA)
        return resposta
