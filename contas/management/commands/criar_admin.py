"""Cria um administrador pelo servidor. Também serve para recuperar o acesso se os administradores se perderem."""
import getpass
import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from auditoria.servicos import registrar
from contas.models import Usuario


class Command(BaseCommand):
    help = (
        "Cria um usuário administrador. A senha é pedida no terminal "
        "ou lida da variável de ambiente ADMIN_SENHA (para instalação automatizada)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--login", help="Usuário de acesso")
        parser.add_argument("--nome", help="Nome completo")
        parser.add_argument("--email", help="E-mail institucional")

    def _pedir(self, opcoes, campo, rotulo):
        valor = opcoes.get(campo) or input(f"{rotulo}: ")
        return valor.strip()

    def handle(self, *args, **opcoes):
        login = self._pedir(opcoes, "login", "Usuário").lower()
        nome = self._pedir(opcoes, "nome", "Nome completo")
        email = self._pedir(opcoes, "email", "E-mail institucional").lower()
        dominio = settings.EMAIL_DOMINIO_PERMITIDO
        if dominio and not email.endswith("@" + dominio):
            raise CommandError(f"Use o e-mail institucional (@{dominio}).")
        if Usuario.objects.filter(login=login).exists():
            raise CommandError("Já existe um usuário com esse login.")

        senha = os.environ.get("ADMIN_SENHA")
        if senha is None:
            senha = getpass.getpass("Senha: ")
            if senha != getpass.getpass("Confirmar senha: "):
                raise CommandError("As senhas não conferem.")

        candidato = Usuario(login=login, nome=nome, email=email)
        try:
            candidato.full_clean(exclude=["password"])
            validate_password(senha, user=candidato)
        except ValidationError as erro:
            raise CommandError("; ".join(erro.messages))

        usuario = Usuario.objects.criar_usuario(
            login, senha, nome=nome, email=email,
            perfil=Usuario.Perfil.ADMIN, situacao=Usuario.Situacao.ATIVO, autorizado_em=timezone.now(),
        )
        registrar(None, "criacao", "Usuario", usuario.pk, "Administrador criado por comando no servidor",
                  depois=usuario.instantaneo(), usuario=usuario)
        self.stdout.write(self.style.SUCCESS(f"Administrador {usuario.login} criado."))
