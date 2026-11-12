"""Configurações do sistema. Todo segredo vem de variáveis de ambiente (veja .env.example)."""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "contas",
    "auditoria",
    "contratos",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "contas.middleware.PoliticaConteudo",
    "contas.middleware.ExpiracaoSessao",
    # Toda página exige login, exceto as marcadas com @login_not_required.
    "contas.middleware.ExigeLogin",
    "contas.middleware.TrocaSenhaObrigatoria",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "contas.contexto.sistema",
                "contratos.contexto.lembretes",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Usuários e senhas
AUTH_USER_MODEL = "contas.Usuario"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "contas:entrar"
LOGIN_REDIRECT_URL = "contratos:painel"

# Sessão: sem "Manter conectado", termina ao fechar o navegador ou após 2 horas parada.
# Com "Manter conectado", dura o tempo de SESSAO_MANTER_CONECTADO_HORAS a partir do login (padrão 12h).
SESSAO_MANTER_CONECTADO_SEGUNDOS = env.int("SESSAO_MANTER_CONECTADO_HORAS", default=12) * 60 * 60
SESSION_COOKIE_AGE = SESSAO_MANTER_CONECTADO_SEGUNDOS
SESSAO_INATIVIDADE_SEGUNDOS = 2 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "contas.views.falha_csrf"

# Cookies só em conexão segura quando houver HTTPS (padrão fora do modo de desenvolvimento).
USAR_HTTPS = env.bool("USAR_HTTPS", default=not DEBUG)
SESSION_COOKIE_SECURE = USAR_HTTPS
CSRF_COOKIE_SECURE = USAR_HTTPS
if USAR_HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Atrás do Nginx, o IP real do usuário vem no cabeçalho X-Real-IP.
CONFIAR_PROXY = env.bool("CONFIAR_PROXY", default=False)

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# Regras de acesso
CODIGO_INSTALACAO = env("CODIGO_INSTALACAO", default="")
EMAIL_DOMINIO_PERMITIDO = env("EMAIL_DOMINIO_PERMITIDO", default="seplan.to.gov.br").lower()

# E-mail: sem EMAIL_HOST, nenhum e-mail é enviado.
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_ATIVO = bool(EMAIL_HOST)
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="nao-responder@seplan.to.gov.br")
URL_SISTEMA = env("URL_SISTEMA", default="")

# Idioma, fuso e formatos
LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Araguaina"
USE_I18N = True
USE_TZ = True

# Arquivos estáticos (sem CDN: tudo é servido localmente)
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Arquivos do Diário Oficial: pasta privada, fora da pasta pública. Não existe MEDIA_URL de propósito.
ARQUIVOS_ROOT = Path(env("ARQUIVOS_ROOT", default=str(BASE_DIR / "dados_privados")))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
