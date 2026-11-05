"""Regras de autenticação e de gestão de usuários. Toda alteração passa por aqui e é auditada."""
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone

from auditoria.servicos import registrar

from . import notificacoes
from .models import Usuario


class RegraUsuario(Exception):
    """Ação recusada por regra de negócio; a mensagem é exibida ao administrador."""


MENSAGENS_SITUACAO = {
    Usuario.Situacao.PENDENTE: "Sua solicitação de cadastro ainda está aguardando a autorização do administrador",
    Usuario.Situacao.RECUSADO: "Sua solicitação foi recusada. Procure o administrador",
    Usuario.Situacao.INATIVO: "Este usuário está desativado",
}


def verificar_credenciais(login, senha):
    """Retorna o usuário se a senha estiver certa. A situação só é revelada a quem acerta a senha."""
    usuario = Usuario.objects.filter(login=login).first()
    if usuario is None:
        make_password(senha)  # mesmo custo de tempo, para não revelar quais logins existem
        return None
    return usuario if usuario.check_password(senha) else None


def existe_admin():
    return Usuario.objects.filter(perfil=Usuario.Perfil.ADMIN).exists()


def _bloquear_usuario(pk):
    return Usuario.objects.select_for_update().get(pk=pk)


def _garantir_outro_admin(alvo):
    """Impede que o sistema fique sem nenhum administrador ativo."""
    admins = list(
        Usuario.objects.select_for_update()
        .filter(perfil=Usuario.Perfil.ADMIN, situacao=Usuario.Situacao.ATIVO)
        .values_list("pk", flat=True)
    )
    if admins == [alvo.pk]:
        raise RegraUsuario("Não é possível: este é o último administrador ativo do sistema.")


def _nao_em_si_mesmo(request, alvo):
    if alvo.pk == request.user.pk:
        raise RegraUsuario("Você não pode alterar a própria conta por aqui.")


def registrar_solicitacao(request, form):
    usuario = form.save()
    registrar(request, "solicitacao", "Usuario", usuario.pk, "Solicitação de cadastro", depois=usuario.instantaneo(),
              usuario=usuario)
    transaction.on_commit(lambda: notificacoes.nova_solicitacao(usuario))
    return usuario


def criar_primeiro_admin(request, form):
    usuario = form.save(commit=False)
    usuario.set_password(form.cleaned_data["senha"])
    usuario.perfil = Usuario.Perfil.ADMIN
    usuario.situacao = Usuario.Situacao.ATIVO
    usuario.autorizado_em = timezone.now()
    usuario.save()
    registrar(request, "criacao", "Usuario", usuario.pk, "Primeiro administrador criado pela tela de instalação",
              depois=usuario.instantaneo(), usuario=usuario)
    return usuario


@transaction.atomic
def criar_direto(request, form):
    usuario = form.save(commit=False)
    usuario.set_password(form.cleaned_data["senha"])
    usuario.situacao = Usuario.Situacao.ATIVO
    usuario.deve_trocar_senha = True
    usuario.autorizado_em = timezone.now()
    usuario.autorizado_por = request.user
    usuario.save()
    registrar(request, "criacao", "Usuario", usuario.pk, "Usuário cadastrado diretamente pelo administrador",
              depois=usuario.instantaneo())
    return usuario


@transaction.atomic
def autorizar(request, pk, perfil):
    usuario = _bloquear_usuario(pk)
    if usuario.situacao not in (Usuario.Situacao.PENDENTE, Usuario.Situacao.RECUSADO):
        raise RegraUsuario("Esta solicitação já foi analisada.")
    if perfil not in Usuario.Perfil.values:
        raise RegraUsuario("Perfil inválido.")
    antes = usuario.instantaneo()
    usuario.situacao = Usuario.Situacao.ATIVO
    usuario.perfil = perfil
    usuario.autorizado_em = timezone.now()
    usuario.autorizado_por = request.user
    usuario.recusado_em = None
    usuario.recusado_por = None
    usuario.save()
    registrar(request, "autorizacao", "Usuario", usuario.pk, f"Acesso de {usuario.nome} autorizado",
              antes=antes, depois=usuario.instantaneo())
    transaction.on_commit(lambda: notificacoes.solicitacao_autorizada(usuario))
    return usuario


@transaction.atomic
def recusar(request, pk):
    usuario = _bloquear_usuario(pk)
    if usuario.situacao != Usuario.Situacao.PENDENTE:
        raise RegraUsuario("Esta solicitação já foi analisada.")
    antes = usuario.instantaneo()
    usuario.situacao = Usuario.Situacao.RECUSADO
    usuario.recusado_em = timezone.now()
    usuario.recusado_por = request.user
    usuario.save()
    registrar(request, "recusa", "Usuario", usuario.pk, f"Solicitação de {usuario.nome} recusada",
              antes=antes, depois=usuario.instantaneo())
    transaction.on_commit(lambda: notificacoes.solicitacao_recusada(usuario))
    return usuario


@transaction.atomic
def alternar_situacao(request, pk):
    usuario = _bloquear_usuario(pk)
    _nao_em_si_mesmo(request, usuario)
    antes = usuario.instantaneo()
    if usuario.situacao == Usuario.Situacao.ATIVO:
        if usuario.perfil == Usuario.Perfil.ADMIN:
            _garantir_outro_admin(usuario)
        usuario.situacao = Usuario.Situacao.INATIVO
        descricao = f"Usuário {usuario.nome} desativado"
    elif usuario.situacao == Usuario.Situacao.INATIVO:
        usuario.situacao = Usuario.Situacao.ATIVO
        descricao = f"Usuário {usuario.nome} ativado"
    else:
        raise RegraUsuario("Esta conta ainda não foi autorizada.")
    usuario.save()
    registrar(request, "situacao", "Usuario", usuario.pk, descricao, antes=antes, depois=usuario.instantaneo())
    return usuario


@transaction.atomic
def trocar_perfil(request, pk):
    usuario = _bloquear_usuario(pk)
    _nao_em_si_mesmo(request, usuario)
    if usuario.situacao not in (Usuario.Situacao.ATIVO, Usuario.Situacao.INATIVO):
        raise RegraUsuario("Esta conta ainda não foi autorizada.")
    antes = usuario.instantaneo()
    if usuario.perfil == Usuario.Perfil.ADMIN:
        if usuario.situacao == Usuario.Situacao.ATIVO:
            _garantir_outro_admin(usuario)
        usuario.perfil = Usuario.Perfil.SERVIDOR
    else:
        usuario.perfil = Usuario.Perfil.ADMIN
    usuario.save()
    registrar(request, "perfil", "Usuario", usuario.pk, f"Perfil de {usuario.nome} alterado",
              antes=antes, depois=usuario.instantaneo())
    return usuario


@transaction.atomic
def redefinir_senha(request, pk, senha):
    usuario = _bloquear_usuario(pk)
    _nao_em_si_mesmo(request, usuario)
    usuario.set_password(senha)
    usuario.deve_trocar_senha = True
    usuario.save()
    registrar(request, "senha", "Usuario", usuario.pk, f"Senha de {usuario.nome} redefinida pelo administrador")
    return usuario


@transaction.atomic
def excluir_recusado(request, pk):
    usuario = _bloquear_usuario(pk)
    if usuario.situacao != Usuario.Situacao.RECUSADO:
        raise RegraUsuario("Só registros recusados podem ser excluídos. Para os demais, use Desativar.")
    registrar(request, "exclusao", "Usuario", usuario.pk, f"Registro de {usuario.nome} excluído",
              antes=usuario.instantaneo())
    nome = usuario.nome
    usuario.delete()
    return nome
