"""Ponto único de gravação da auditoria."""
from .models import LogAuditoria


def _ip(request):
    from contas.limites import ip_do_cliente

    return ip_do_cliente(request)


def registrar(request, acao, entidade, entidade_id=None, descricao="", antes=None, depois=None,
              usuario=None, processo=None):
    """Grava um registro. O autor é o usuário logado, salvo quando informado (ex.: comando no servidor)."""
    if usuario is None and request is not None and request.user.is_authenticated:
        usuario = request.user
    return LogAuditoria.objects.create(
        usuario=usuario,
        usuario_nome=usuario.nome if usuario else "",
        acao=acao,
        entidade=entidade,
        entidade_id=entidade_id,
        processo=processo,
        descricao=descricao[:255],
        antes=antes,
        depois=depois,
        ip=_ip(request) if request is not None else "",
    )
