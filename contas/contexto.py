"""Dados disponíveis em todos os templates."""
from .models import Usuario


def sistema(request):
    usuario = getattr(request, "user", None)
    pendentes = 0
    if usuario is not None and usuario.is_authenticated and usuario.e_admin:
        pendentes = Usuario.objects.filter(situacao=Usuario.Situacao.PENDENTE).count()
    return {"solicitacoes_pendentes": pendentes}
