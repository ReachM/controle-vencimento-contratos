"""Telas de acesso, minha conta e gestão de usuários."""
import time
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_not_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_POST

from auditoria.servicos import registrar
from contratos.models import Configuracao

from . import limites, servicos
from .forms import (
    LoginForm,
    PrimeiroAcessoForm,
    RedefinirSenhaForm,
    SolicitacaoForm,
    TrocarSenhaForm,
    UsuarioDiretoForm,
)
from .models import Usuario
from .utils import admin_obrigatorio, destino_seguro, redirecionar, render_janela

BACKEND = "django.contrib.auth.backends.ModelBackend"


def _iniciar_sessao(request, usuario, manter=False):
    login(request, usuario, backend=BACKEND)
    if manter:
        duracao = timedelta(seconds=settings.SESSAO_MANTER_CONECTADO_SEGUNDOS)
        request.session.set_expiry(timezone.now() + duracao)
        request.session["manter_conectado"] = True
    else:
        request.session.set_expiry(0)  # termina ao fechar o navegador
        request.session["ultima_atividade"] = int(time.time())


@login_not_required
def entrar(request):
    if request.user.is_authenticated:
        return redirect("contratos:painel")
    if not servicos.existe_admin():
        return redirect("contas:primeiro_acesso")

    form = LoginForm(request.POST or None)
    erro = None
    if request.method == "POST" and form.is_valid():
        login_digitado = form.cleaned_data["login"].strip().lower()
        ip = limites.ip_do_cliente(request)
        chave = f"login:{login_digitado}"
        espera = limites.segundos_bloqueado(chave, ip)
        if espera:
            erro = f"Muitas tentativas incorretas. Aguarde {limites.texto_espera(espera)}."
        else:
            usuario = servicos.verificar_credenciais(login_digitado, form.cleaned_data["senha"])
            if usuario is None:
                limites.registrar_falha(chave, ip, limites.LOGIN)
                registrar(request, "login_falha", "Usuario", None, f"Falha de login: {login_digitado}")
                erro = "Usuário ou senha incorretos"
            else:
                limites.limpar(chave, ip)
                if usuario.is_active:
                    _iniciar_sessao(request, usuario, form.cleaned_data["manter"])
                    registrar(request, "login", "Usuario", usuario.pk, "Entrada no sistema")
                    return redirect(destino_seguro(request, reverse("contratos:painel")))
                registrar(request, "login_negado", "Usuario", usuario.pk,
                          f"Login negado: situação {usuario.situacao}", usuario=usuario)
                erro = servicos.MENSAGENS_SITUACAO[usuario.situacao]
    return render(request, "contas/login.html", {"form": form, "erro": erro, "next": request.GET.get("next", "")})


@require_POST
def sair(request):
    registrar(request, "logout", "Usuario", request.user.pk, "Saída do sistema")
    logout(request)
    return redirect("contas:entrar")


@login_not_required
def primeiro_acesso(request):
    if servicos.existe_admin():
        return redirect("contas:entrar")
    codigo_configurado = settings.CODIGO_INSTALACAO
    if not codigo_configurado:
        return render(request, "contas/primeiro_acesso.html", {"sem_codigo": True})

    form = PrimeiroAcessoForm(request.POST or None)
    erro = None
    if request.method == "POST":
        ip = limites.ip_do_cliente(request)
        espera = limites.segundos_bloqueado("instalacao", ip)
        if espera:
            erro = f"Muitas tentativas incorretas. Aguarde {limites.texto_espera(espera)}."
        elif not constant_time_compare(request.POST.get("codigo", "").strip(), codigo_configurado):
            limites.registrar_falha("instalacao", ip, limites.INSTALACAO)
            registrar(request, "instalacao_falha", "Usuario", None, "Código de instalação incorreto")
            erro = "Código de instalação incorreto."
        elif form.is_valid():
            # A trava na configuração garante um único primeiro administrador,
            # mesmo com dois envios simultâneos.
            with transaction.atomic():
                Configuracao.obter()
                Configuracao.objects.select_for_update().get(pk=Configuracao.PK_UNICA)
                if servicos.existe_admin():
                    return redirect("contas:entrar")
                usuario = servicos.criar_primeiro_admin(request, form)
            limites.limpar("instalacao", ip)
            _iniciar_sessao(request, usuario)
            return redirect("contratos:painel")
    return render(request, "contas/primeiro_acesso.html", {"form": form, "erro": erro})


@login_not_required
def solicitar_cadastro(request):
    if request.user.is_authenticated:
        return redirect("contratos:painel")
    if not servicos.existe_admin():
        return redirect("contas:primeiro_acesso")

    form = SolicitacaoForm(request.POST or None)
    erro = None
    if request.method == "POST":
        ip = limites.ip_do_cliente(request)
        espera = limites.segundos_bloqueado("solicitacao", ip)
        if espera:
            erro = f"Muitas solicitações deste computador. Aguarde {limites.texto_espera(espera)}."
        elif form.is_valid():
            try:
                with transaction.atomic():
                    servicos.registrar_solicitacao(request, form)
            except IntegrityError:
                form.add_error("login", Usuario._meta.get_field("login").error_messages["unique"])
            else:
                limites.registrar_falha("solicitacao", ip, limites.SOLICITACAO)
                messages.success(
                    request,
                    "Solicitação enviada! Você poderá entrar assim que o administrador autorizar seu cadastro.",
                )
                return redirect("contas:entrar")
    return render(request, "contas/solicitar.html", {"form": form, "erro": erro})


def trocar_senha(request):
    obrigatoria = request.user.deve_trocar_senha
    form = TrocarSenhaForm(request.POST or None, usuario=request.user)
    if request.method == "POST" and form.is_valid():
        usuario = request.user
        usuario.set_password(form.cleaned_data["senha"])
        usuario.deve_trocar_senha = False
        usuario.save()
        update_session_auth_hash(request, usuario)  # mantém esta sessão; encerra as dos outros navegadores
        registrar(request, "senha", "Usuario", usuario.pk, "Usuário alterou a própria senha")
        messages.success(request, "Senha alterada.")
        return redirecionar(request, reverse("contas:configuracoes"))
    return render_janela(request, "contas/_trocar_senha.html", {"form": form, "obrigatoria": obrigatoria})


def configuracoes(request):
    contexto = {"config": Configuracao.obter()}
    if request.user.e_admin:
        contexto["pendentes"] = Usuario.objects.filter(situacao=Usuario.Situacao.PENDENTE).order_by("criado_em")
        contexto["usuarios"] = (
            Usuario.objects.exclude(situacao=Usuario.Situacao.PENDENTE)
            .select_related("autorizado_por", "recusado_por")
        )
        contexto["perfis"] = Usuario.Perfil.choices
    return render(request, "contas/configuracoes.html", contexto)


@admin_obrigatorio
def novo_usuario(request):
    form = UsuarioDiretoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            usuario = servicos.criar_direto(request, form)
        except IntegrityError:
            form.add_error("login", Usuario._meta.get_field("login").error_messages["unique"])
        else:
            messages.success(request, f"{usuario.nome} cadastrado e autorizado. A senha será trocada no primeiro acesso.")
            return redirecionar(request, reverse("contas:configuracoes"))
    return render_janela(request, "contas/_novo_usuario.html", {"form": form})


@admin_obrigatorio
def redefinir_senha(request, pk):
    alvo = get_object_or_404(Usuario, pk=pk)
    form = RedefinirSenhaForm(request.POST or None, usuario=alvo)
    if request.method == "POST" and form.is_valid():
        try:
            servicos.redefinir_senha(request, pk, form.cleaned_data["senha"])
        except servicos.RegraUsuario as erro:
            messages.error(request, str(erro))
        else:
            messages.success(request, f"Senha de {alvo.nome} redefinida. Será trocada no próximo acesso.")
        return redirecionar(request, reverse("contas:configuracoes"))
    return render_janela(request, "contas/_redefinir_senha.html", {"form": form, "alvo": alvo})


def _acao_admin(request, funcao, *args, sucesso):
    """Executa uma ação de gestão e volta para Configurações com a mensagem adequada."""
    try:
        resultado = funcao(request, *args)
    except Usuario.DoesNotExist:
        messages.error(request, "Usuário não encontrado.")
    except servicos.RegraUsuario as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, sucesso(resultado))
    return redirect("contas:configuracoes")


@require_POST
@admin_obrigatorio
def autorizar(request, pk):
    return _acao_admin(
        request, servicos.autorizar, pk, request.POST.get("perfil", Usuario.Perfil.SERVIDOR),
        sucesso=lambda u: f"Acesso de {u.nome} autorizado como {u.get_perfil_display()}.",
    )


@require_POST
@admin_obrigatorio
def recusar(request, pk):
    return _acao_admin(request, servicos.recusar, pk, sucesso=lambda u: f"Solicitação de {u.nome} recusada.")


@require_POST
@admin_obrigatorio
def alternar_situacao(request, pk):
    return _acao_admin(
        request, servicos.alternar_situacao, pk,
        sucesso=lambda u: f"{u.nome}: {u.get_situacao_display().lower()}.",
    )


@require_POST
@admin_obrigatorio
def trocar_perfil(request, pk):
    return _acao_admin(
        request, servicos.trocar_perfil, pk,
        sucesso=lambda u: f"{u.nome} agora é {u.get_perfil_display()}.",
    )


@require_POST
@admin_obrigatorio
def excluir_usuario(request, pk):
    return _acao_admin(request, servicos.excluir_recusado, pk, sucesso=lambda nome: f"Registro de {nome} excluído.")


@login_not_required
def falha_csrf(request, reason=""):
    return render(request, "403_csrf.html", status=403)
