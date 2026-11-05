"""Auxiliares de views: janelas (modais) via HTMX e checagem de perfil."""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme


def e_htmx(request):
    return request.headers.get("HX-Request") == "true"


def redirecionar(request, destino):
    """Redireciona a página inteira, inclusive quando a chamada veio de uma janela HTMX."""
    if e_htmx(request):
        return HttpResponse(status=204, headers={"HX-Redirect": destino})
    return redirect(destino)


def destino_seguro(request, padrao):
    """Endereço de volta informado pelo formulário, desde que seja deste próprio sistema."""
    destino = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()},
                                       require_https=request.is_secure()):
        return destino
    return padrao


def recarregar(request, destino):
    """Depois de uma ação em linha (ex.: marcar lembrete), recarrega a tela em que a pessoa está."""
    if e_htmx(request):
        return HttpResponse(status=204, headers={"HX-Refresh": "true"})
    return redirect(destino)


def render_janela(request, template, contexto=None):
    """Formulário em janela. Sem JavaScript (ou com URL aberta direto), vira uma página normal."""
    contexto = dict(contexto or {})
    contexto["em_janela"] = e_htmx(request)
    if contexto["em_janela"]:
        return render(request, template, contexto)
    contexto["parcial"] = template
    return render(request, "pagina_janela.html", contexto)


def admin_obrigatorio(view):
    """Checagem no servidor: esconder o botão não basta."""

    @wraps(view)
    def interna(request, *args, **kwargs):
        if not request.user.e_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return interna
