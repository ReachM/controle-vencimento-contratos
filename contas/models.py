"""Usuários do sistema e controle de tentativas de acesso."""
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.core.validators import RegexValidator
from django.db import models


class UsuarioManager(BaseUserManager):
    def criar_usuario(self, login, senha, **campos):
        usuario = self.model(login=login, **campos)
        usuario.set_password(senha)
        usuario.save(using=self._db)
        return usuario

    def get_by_natural_key(self, login):
        return self.get(login=str(login).strip().lower())


class Usuario(AbstractBaseUser):
    class Perfil(models.TextChoices):
        SERVIDOR = "servidor", "Servidor"
        ADMIN = "admin", "Administrador"

    class Situacao(models.TextChoices):
        PENDENTE = "pendente", "Aguardando autorização"
        ATIVO = "ativo", "Ativo"
        RECUSADO = "recusado", "Recusado"
        INATIVO = "inativo", "Desativado"

    nome = models.CharField("nome completo", max_length=150)
    login = models.CharField(
        "usuário",
        max_length=50,
        unique=True,
        validators=[
            RegexValidator(
                r"^[A-Za-z0-9._-]{3,50}$",  # gravado em minúsculas no save()
                "Use de 3 a 50 caracteres: letras sem acento, números, ponto, hífen ou sublinhado.",
            )
        ],
        error_messages={"unique": "Esse usuário já existe ou já foi solicitado. Escolha outro."},
    )
    matricula = models.CharField("matrícula", max_length=30, blank=True)
    setor = models.CharField("setor", max_length=150, blank=True)
    cargo = models.CharField("cargo / função", max_length=150, blank=True)
    email = models.EmailField("e-mail institucional", blank=True)
    perfil = models.CharField("perfil", max_length=10, choices=Perfil.choices, default=Perfil.SERVIDOR)
    situacao = models.CharField("situação", max_length=10, choices=Situacao.choices, default=Situacao.PENDENTE)
    motivo = models.TextField("motivo do acesso", blank=True)
    deve_trocar_senha = models.BooleanField("deve trocar a senha no próximo acesso", default=False)

    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    autorizado_em = models.DateTimeField("autorizado em", null=True, blank=True)
    autorizado_por = models.ForeignKey(
        "self", verbose_name="autorizado por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    recusado_em = models.DateTimeField("recusado em", null=True, blank=True)
    recusado_por = models.ForeignKey(
        "self", verbose_name="recusado por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )

    USERNAME_FIELD = "login"
    REQUIRED_FIELDS = ["nome"]
    objects = UsuarioManager()

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
        ordering = ["nome"]

    def __str__(self):
        return f"{self.nome} ({self.login})"

    def save(self, *args, **kwargs):
        self.login = (self.login or "").strip().lower()
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    @property
    def is_active(self):
        # O Django invalida a sessão de quem não está ativo: desativar um usuário
        # o desconecta já na próxima requisição.
        return self.situacao == self.Situacao.ATIVO

    @property
    def e_admin(self):
        return self.perfil == self.Perfil.ADMIN and self.is_active

    def instantaneo(self):
        """Dados para a auditoria. Nunca inclui o hash da senha."""
        return {
            "nome": self.nome,
            "login": self.login,
            "matricula": self.matricula,
            "setor": self.setor,
            "cargo": self.cargo,
            "email": self.email,
            "perfil": self.perfil,
            "situacao": self.situacao,
        }


class TentativaAcesso(models.Model):
    """Contador de falhas por chave + IP. Fica no banco para valer em todos os processos do servidor."""

    chave = models.CharField(max_length=200)
    ip = models.CharField(max_length=45)
    falhas = models.PositiveIntegerField(default=0)
    ultima_falha = models.DateTimeField(null=True, blank=True)
    bloqueado_ate = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "tentativa de acesso"
        constraints = [models.UniqueConstraint(fields=["chave", "ip"], name="tentativa_chave_ip_unica")]
