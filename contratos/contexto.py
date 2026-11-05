"""Contador de lembretes na aba do cabeçalho."""
from django.utils import timezone

from .consultas import lembretes_visiveis


def lembretes(request):
    usuario = getattr(request, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return {}
    pendentes = lembretes_visiveis().filter(concluido=False, data__lte=timezone.localdate())
    return {"lembretes_do_dia": pendentes.count()}
