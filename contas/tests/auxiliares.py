from contas.models import Usuario

SENHA = "Contratos#2026"


def criar_usuario(login="fulano", perfil=Usuario.Perfil.SERVIDOR, situacao=Usuario.Situacao.ATIVO, **campos):
    campos.setdefault("nome", f"Pessoa {login}")
    campos.setdefault("email", f"{login}@seplan.to.gov.br")
    return Usuario.objects.criar_usuario(login, SENHA, perfil=perfil, situacao=situacao, **campos)


def criar_admin(login="admin", **campos):
    return criar_usuario(login, perfil=Usuario.Perfil.ADMIN, **campos)
