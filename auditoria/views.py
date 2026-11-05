"""Consulta do log de auditoria. Só administradores: é a única tela de log com valores em R$."""
import json
from datetime import datetime

from django.core.paginator import Paginator
from django.shortcuts import render

from contas.utils import admin_obrigatorio

from .models import LogAuditoria

ACOES = {
    "login": "Entrada", "logout": "Saída", "login_falha": "Falha de login", "login_negado": "Login negado",
    "instalacao_falha": "Código de instalação incorreto", "solicitacao": "Solicitação de cadastro",
    "autorizacao": "Autorização", "recusa": "Recusa", "criacao": "Criação", "edicao": "Edição",
    "exclusao": "Exclusão", "situacao": "Mudança de situação", "perfil": "Mudança de perfil", "senha": "Senha",
    "permissao": "Permissão de edição", "aditivo": "Termo aditivo", "aditivo_exclusao": "Exclusão de aditivo",
    "pagamento": "Pagamento", "pagamento_desfeito": "Pagamento desfeito", "publicacao": "Publicação",
    "download": "Abertura de arquivo", "lembrete": "Lembrete", "configuracao": "Configurações",
    "exportacao": "Exportação", "importacao": "Importação",
}
POR_PAGINA = 50


def _data(texto):
    try:
        return datetime.strptime(texto or "", "%Y-%m-%d").date()
    except ValueError:
        return None


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, indent=1) if valor else ""


@admin_obrigatorio
def consultar(request):
    registros = LogAuditoria.objects.select_related("processo")
    usuario = request.GET.get("usuario", "").strip()
    processo = request.GET.get("processo", "").strip()
    acao = request.GET.get("acao", "").strip()
    de, ate = _data(request.GET.get("de")), _data(request.GET.get("ate"))
    if usuario:
        registros = registros.filter(usuario_nome=usuario)
    if processo:
        registros = registros.filter(processo__numero_processo__icontains=processo)
    if acao:
        registros = registros.filter(acao=acao)
    if de:
        registros = registros.filter(quando__date__gte=de)
    if ate:
        registros = registros.filter(quando__date__lte=ate)

    pagina = Paginator(registros, POR_PAGINA).get_page(request.GET.get("pagina"))
    linhas = [{
        "log": log,
        "acao": ACOES.get(log.acao, log.acao),
        "antes": _json(log.antes),
        "depois": _json(log.depois),
    } for log in pagina]
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    nomes = LogAuditoria.objects.exclude(usuario_nome="").order_by("usuario_nome") \
        .values_list("usuario_nome", flat=True).distinct()
    return render(request, "auditoria/consultar.html", {
        "linhas": linhas, "pagina": pagina, "filtros_url": filtros.urlencode(), "nomes": nomes,
        "acoes": sorted(ACOES.items(), key=lambda item: item[1]), "usuario": usuario, "processo": processo,
        "acao": acao, "de": request.GET.get("de", ""), "ate": request.GET.get("ate", ""),
    })
