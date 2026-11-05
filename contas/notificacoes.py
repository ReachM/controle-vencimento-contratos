"""E-mails de cadastro. Sem servidor de e-mail configurado, nada é enviado e nada quebra."""
import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import Usuario

logger = logging.getLogger(__name__)
ASSINATURA = "\n\nControle de Vencimentos de Contratos — SEPLAN-TO"


def enviar(assunto, corpo, destinatarios):
    """Retorna True se o e-mail saiu. Falha de e-mail nunca impede a ação que o originou."""
    destinatarios = [d for d in destinatarios if d]
    if not settings.EMAIL_ATIVO or not destinatarios:
        return False
    try:
        send_mail(assunto, corpo + ASSINATURA, None, destinatarios)
    except Exception:
        logger.exception("Falha ao enviar e-mail: %s", assunto)
        return False
    return True


def _endereco():
    return f"\n\nAcesse: {settings.URL_SISTEMA}" if settings.URL_SISTEMA else ""


def nova_solicitacao(usuario):
    admins = Usuario.objects.filter(perfil=Usuario.Perfil.ADMIN, situacao=Usuario.Situacao.ATIVO)
    enviar(
        "Nova solicitação de cadastro",
        f"{usuario.nome} (matrícula {usuario.matricula}, {usuario.setor}) solicitou acesso ao sistema.\n"
        f"Analise em Configurações > Solicitações de cadastro.{_endereco()}",
        admins.values_list("email", flat=True),
    )


def solicitacao_autorizada(usuario):
    enviar(
        "Seu cadastro foi autorizado",
        f"Olá, {usuario.nome}.\nSeu acesso foi autorizado. Entre com o usuário {usuario.login} "
        f"e a senha que você escolheu.{_endereco()}",
        [usuario.email],
    )


def solicitacao_recusada(usuario):
    enviar(
        "Seu cadastro foi recusado",
        f"Olá, {usuario.nome}.\nSua solicitação foi recusada. Procure o administrador.",
        [usuario.email],
    )
