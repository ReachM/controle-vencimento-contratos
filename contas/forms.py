"""Formulários de acesso e de gestão de usuários."""
from django import forms
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import Usuario


def _senha(rotulo, autocomplete="new-password"):
    return forms.CharField(
        label=rotulo,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": autocomplete}),
    )


class ConfereSenhasMixin:
    """Confere a confirmação e aplica as regras de senha (mínimo de 8 caracteres etc.)."""

    def clean(self):
        dados = super().clean()
        senha, confirmacao = dados.get("senha"), dados.get("senha2")
        if senha and confirmacao and senha != confirmacao:
            self.add_error("senha2", "As senhas não conferem.")
        elif senha:
            try:
                validate_password(senha, user=getattr(self, "usuario_senha", None))
            except ValidationError as erro:
                self.add_error("senha", erro)
        return dados


class EmailInstitucionalMixin:
    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        dominio = settings.EMAIL_DOMINIO_PERMITIDO
        if email and dominio and not email.endswith("@" + dominio):
            raise ValidationError(f"Use o e-mail institucional (@{dominio}).")
        return email


class LoginNormalizadoMixin:
    def clean_login(self):
        return self.cleaned_data["login"].strip().lower()


class LoginForm(forms.Form):
    login = forms.CharField(
        label="Usuário", max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    senha = _senha("Senha", "current-password")
    manter = forms.BooleanField(label="Manter conectado neste computador", required=False)


class SolicitacaoForm(LoginNormalizadoMixin, EmailInstitucionalMixin, ConfereSenhasMixin, forms.ModelForm):
    senha = _senha("Senha")
    senha2 = _senha("Confirmar senha")
    campos_largos = {"nome", "email", "motivo"}

    class Meta:
        model = Usuario
        fields = ["nome", "matricula", "login", "setor", "cargo", "email", "senha", "senha2", "motivo"]
        widgets = {
            "login": forms.TextInput(attrs={"placeholder": "Ex.: nome.sobrenome", "autocomplete": "off"}),
            "motivo": forms.Textarea(
                attrs={"rows": 2, "placeholder": "Ex.: acompanhar os contratos da Gerência de Serviços Gerais"}
            ),
        }
        labels = {"login": "Usuário desejado"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["placeholder"] = f"nome@{settings.EMAIL_DOMINIO_PERMITIDO}"
        for campo in ("matricula", "setor", "email"):
            self.fields[campo].required = True

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.set_password(self.cleaned_data["senha"])
        usuario.perfil = Usuario.Perfil.SERVIDOR
        usuario.situacao = Usuario.Situacao.PENDENTE
        if commit:
            usuario.save()
        return usuario


class PrimeiroAcessoForm(LoginNormalizadoMixin, EmailInstitucionalMixin, ConfereSenhasMixin, forms.ModelForm):
    codigo = forms.CharField(
        label="Código de instalação",
        help_text="Definido em CODIGO_INSTALACAO, no arquivo .env do servidor.",
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    senha = _senha("Senha")
    senha2 = _senha("Confirmar senha")

    class Meta:
        model = Usuario
        fields = ["codigo", "nome", "login", "email", "senha", "senha2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True


class UsuarioDiretoForm(LoginNormalizadoMixin, EmailInstitucionalMixin, ConfereSenhasMixin, forms.ModelForm):
    senha = _senha("Senha inicial")
    senha2 = _senha("Confirmar senha")
    campos_largos = {"nome", "email"}

    class Meta:
        model = Usuario
        fields = ["nome", "matricula", "login", "setor", "cargo", "email", "perfil", "senha", "senha2"]
        widgets = {"login": forms.TextInput(attrs={"autocomplete": "off"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in ("matricula", "setor", "email"):
            self.fields[campo].required = True


class TrocarSenhaForm(ConfereSenhasMixin, forms.Form):
    atual = _senha("Senha atual", "current-password")
    senha = _senha("Nova senha")
    senha2 = _senha("Confirmar nova senha")

    def __init__(self, *args, usuario, **kwargs):
        self.usuario_senha = usuario
        super().__init__(*args, **kwargs)

    def clean_atual(self):
        atual = self.cleaned_data["atual"]
        if not self.usuario_senha.check_password(atual):
            raise ValidationError("A senha atual está incorreta.")
        return atual

    def clean(self):
        dados = super().clean()
        if dados.get("senha") and dados.get("senha") == dados.get("atual"):
            self.add_error("senha", "A nova senha deve ser diferente da atual.")
        return dados


class RedefinirSenhaForm(ConfereSenhasMixin, forms.Form):
    senha = _senha("Nova senha")
    senha2 = _senha("Confirmar nova senha")

    def __init__(self, *args, usuario, **kwargs):
        self.usuario_senha = usuario
        super().__init__(*args, **kwargs)
