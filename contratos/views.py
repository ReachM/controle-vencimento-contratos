"""Telas de contratos. Regra de privacidade: valores em R$ só na descrição do contrato e nos seus formulários."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from auditoria.servicos import registrar
from contas.utils import admin_obrigatorio, destino_seguro, e_htmx, recarregar, redirecionar, render_janela

from . import consultas, exportacao, importacao, regras, servicos
from .formatos import largura_css, mes_referencia, percentual
from .forms import (
    SUGESTOES_LEMBRETE,
    AditivoForm,
    AnexoObForm,
    ConfiguracaoForm,
    EditoresForm,
    ImportarForm,
    LembreteForm,
    PagamentoForm,
    ProcessoForm,
    PublicacaoForm,
    ValorPagoAntesForm,
)
from .models import Configuracao, Lembrete, Pagamento, Processo, PublicacaoDOE, TermoAditivo


def _obter(pk):
    return get_object_or_404(
        Processo.objects.select_related("gestor_usuario", "cadastrado_por").prefetch_related(
            "aditivos", "pagamentos", "editores", "lembretes", "publicacoes", "publicacoes__aditivo",
        ),
        pk=pk,
    )


def _exigir_edicao(request, processo):
    if not processo.pode_editar(request.user):
        raise PermissionDenied


def painel(request):
    hoje = timezone.localdate()
    config = Configuracao.obter()
    contexto = consultas.dados_painel(config, hoje, request.user)
    contexto.update(hoje=hoje, config=config, proximo_faixa=config.dias_critico + 1)
    return render(request, "contratos/painel.html", contexto)


def processos(request):
    config = Configuracao.obter()
    hoje = timezone.localdate()
    filtro = request.GET.get("situacao", "todos")
    ordem = request.GET.get("ordem", "venc")
    busca = request.GET.get("q", "").strip()
    linhas = consultas.filtrar(consultas.resumos(config, hoje, request.user), config, busca, filtro, ordem)
    if e_htmx(request):
        return render(request, "contratos/_linhas_processos.html", {"linhas": linhas})
    return render(request, "contratos/processos.html", {
        "linhas": linhas, "busca": busca, "filtro": filtro, "ordem": ordem,
        "opcoes_filtro": consultas.opcoes_filtro(config), "opcoes_ordem": consultas.ORDENS.items(),
    })


def detalhe(request, pk):
    processo = _obter(pk)
    config = Configuracao.obter()
    hoje = timezone.localdate()
    pago = regras.perc_pago(processo)
    devedor = regras.valor_devedor(processo)
    pagas, parcelas = regras.contagem_parcelas(processo)
    publicacoes = list(processo.publicacoes.all())
    aditivos = list(processo.aditivos.all())
    for aditivo in aditivos:
        aditivo.publicacao = next((pub for pub in publicacoes if pub.aditivo_id == aditivo.pk), None)
    proximo = regras.proximo_pagamento(processo)
    return render(request, "contratos/detalhe.html", {
        "p": processo,
        "resumo": consultas.resumir(processo, config, hoje, request.user),
        "recomendacoes": regras.recomendacoes(processo, config, hoje),
        "pode_editar": processo.pode_editar(request.user),
        "pode_gerenciar": processo.pode_gerenciar_editores(request.user),
        "gestor_sem_conta": regras.gestor_sem_conta(processo),
        "valor_total": regras.valor_total(processo),
        "aditivos_valor": regras.soma_aditivos_valor(processo),
        "total_pago": regras.total_pago(processo),
        "valor_devedor": devedor,
        "equivalente": regras.parcelas_equivalentes(devedor, processo.valor_parcela),
        "perc_pago": percentual(pago),
        "largura": largura_css(pago),
        "classe_barra": consultas.classe_barra(pago, config),
        "pagas": pagas,
        "parcelas": parcelas,
        "historico": servicos.historico(processo),
        "aditivos": aditivos,
        "publicacoes": publicacoes,
        "extrato": regras.extrato(processo, hoje),
        "extrato_inicial": regras.valor_total(processo) - processo.valor_pago_antes,
        "atrasadas": len(regras.parcelas_atrasadas(processo, hoje)),
        "divida": regras.divida_em_atraso(processo, hoje),
        "projecao": regras.projecao(processo),
        "proximo": proximo,
        "proximo_quando": regras.quando_lembrete(proximo, False, hoje) if proximo else "",
        "proximo_atrasado": bool(proximo and proximo < hoje),
        "lembretes": consultas.lembretes_do_processo(processo, hoje, request.user),
        "lembretes_pendentes": sum(not l.concluido for l in processo.lembretes.all()),
    })


def novo(request):
    form = ProcessoForm(request.POST or None, usuario=request.user)
    if request.method == "POST" and form.is_valid():
        processo = servicos.criar_processo(request, form)
        messages.success(request, "Processo cadastrado.")
        return redirecionar(request, reverse("contratos:detalhe", args=[processo.pk]))
    return render_janela(request, "contratos/_form_processo.html", {
        "form": form, "url_form": reverse("contratos:novo"), "titulo_janela": "Novo processo",
        "url_cancelar": reverse("contratos:processos"),
    })


def editar(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    antes = servicos.instantaneo(processo)  # antes de o formulário alterar a instância
    form = ProcessoForm(request.POST or None, instance=processo, usuario=request.user)
    if request.method == "POST" and form.is_valid():
        servicos.atualizar_processo(request, form, antes)
        messages.success(request, "Processo atualizado.")
        return redirecionar(request, reverse("contratos:detalhe", args=[pk]))
    return render_janela(request, "contratos/_form_processo.html", {
        "form": form, "url_form": reverse("contratos:editar", args=[pk]), "titulo_janela": "Editar processo",
        "url_cancelar": reverse("contratos:detalhe", args=[pk]),
    })


@require_POST
def encerrar(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    servicos.alternar_encerramento(request, processo)
    messages.success(
        request, "Contrato marcado como encerrado." if processo.situacao == "encerrado" else "Contrato reativado."
    )
    return redirect("contratos:detalhe", pk=pk)


@require_POST
@admin_obrigatorio
def excluir(request, pk):
    processo = _obter(pk)
    servicos.excluir_processo(request, processo)
    messages.success(request, f"Processo {processo.numero_processo} excluído.")
    return redirect("contratos:processos")


def editores(request, pk):
    processo = _obter(pk)
    if not processo.pode_gerenciar_editores(request.user):
        raise PermissionDenied
    form = EditoresForm(request.POST or None, processo=processo)
    if request.method == "POST" and form.is_valid():
        servicos.definir_editores(request, processo, form.cleaned_data["editores"])
        messages.success(request, "Autorizados a editar atualizados.")
        return redirecionar(request, reverse("contratos:detalhe", args=[pk]))
    return render_janela(request, "contratos/_form_editores.html", {
        "form": form, "p": processo, "url_cancelar": reverse("contratos:detalhe", args=[pk]),
    })


# ---------- Termos aditivos ----------

def novo_aditivo(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    form = AditivoForm(request.POST or None, processo=processo)
    if request.method == "POST" and form.is_valid():
        aditivo = servicos.registrar_aditivo(request, processo, form)
        messages.success(request, f"{aditivo.identificacao} registrado.")
        return redirecionar(request, reverse("contratos:detalhe", args=[pk]))
    return render_janela(request, "contratos/_form_aditivo.html", {
        "form": form, "p": processo, "url_cancelar": reverse("contratos:detalhe", args=[pk]),
    })


@require_POST
@admin_obrigatorio
def excluir_aditivo(request, pk):
    aditivo = get_object_or_404(TermoAditivo.objects.select_related("processo"), pk=pk,
                                processo__excluido_em__isnull=True)
    try:
        restaurada = servicos.excluir_aditivo(request, aditivo)
    except servicos.RegraProcesso as erro:
        messages.error(request, str(erro))
    else:
        texto = f"{aditivo.identificacao} excluído."
        if restaurada:
            texto += f" A vigência voltou para {restaurada:%d/%m/%Y}."
        messages.success(request, texto)
    return redirect("contratos:detalhe", pk=aditivo.processo_id)


# ---------- Pagamentos ----------

def registrar_pagamento(request, pk, mes):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    voltar = reverse("contratos:detalhe", args=[pk])
    parcelas = dict(regras.parcelas_na_vigencia(processo.data_inicio, processo.data_fim, processo.dia_pagamento))
    if mes not in parcelas:
        raise Http404
    if any(p.mes_referencia == mes for p in processo.pagamentos.all()):
        messages.error(request, f"A parcela de {mes_referencia(mes)} já foi registrada.")
        return redirecionar(request, voltar)
    form = PagamentoForm(request.POST or None, request.FILES or None, processo=processo)
    if request.method == "POST" and form.is_valid():
        try:
            servicos.registrar_pagamento(request, processo, form, mes, parcelas[mes])
        except servicos.RegraProcesso as erro:
            messages.error(request, str(erro))
        else:
            messages.success(request, f"Pagamento de {mes_referencia(mes)} registrado e subtraído do valor devedor.")
        return redirecionar(request, voltar)
    devedor = regras.valor_devedor(processo)
    sugerido = regras.valor_sugerido(processo) or regras.ZERO
    return render_janela(request, "contratos/_form_pagamento.html", {
        "form": form, "url_form": reverse("contratos:registrar_pagamento", args=[pk, mes]),
        "titulo_janela": f"Registrar pagamento — {mes_referencia(mes)}",
        "subtitulo_janela": f"Contrato {processo.numero_contrato} · {processo.contratada}",
        "url_cancelar": voltar, "vencimento": parcelas[mes], "devedor": devedor, "devedor_js": f"{devedor:.2f}",
        "devedor_apos": devedor - sugerido,
    })


def _obter_pagamento(pk):
    return get_object_or_404(Pagamento.objects.select_related("processo").prefetch_related("processo__editores"),
                             pk=pk, processo__excluido_em__isnull=True)


def _entregar_arquivo(request, campo, tipo, nome, modelo, pk, processo):
    """Download protegido: exige login, e o registro precisa pertencer a um processo não excluído."""
    if not campo:
        raise Http404
    try:
        conteudo = campo.open("rb")
    except FileNotFoundError as erro:
        raise Http404 from erro
    registrar(request, "download", modelo, pk, f"Arquivo aberto: {nome}", processo=processo)
    resposta = FileResponse(conteudo, content_type=tipo, filename=nome)
    resposta["Cache-Control"] = "private, no-store"
    return resposta


@require_POST
def desfazer_pagamento(request, pk):
    pagamento = _obter_pagamento(pk)
    _exigir_edicao(request, pagamento.processo)
    servicos.desfazer_pagamento(request, pagamento)
    messages.success(request, f"Pagamento de {mes_referencia(pagamento.mes_referencia)} desfeito.")
    return redirect("contratos:detalhe", pk=pagamento.processo_id)


def anexar_ob(request, pk):
    pagamento = _obter_pagamento(pk)
    _exigir_edicao(request, pagamento.processo)
    voltar = reverse("contratos:detalhe", args=[pagamento.processo_id])
    form = AnexoObForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        trocada = servicos.anexar_ob(request, pagamento, form)
        messages.success(request, "OB trocada." if trocada else "OB anexada.")
        return redirecionar(request, voltar)
    return render_janela(request, "contratos/_form_ob.html", {
        "form": form, "pagamento": pagamento, "url_cancelar": voltar,
        "rotulo_mes": f"Parcela de {mes_referencia(pagamento.mes_referencia)}",
    })


def arquivo_ob(request, pk):
    pagamento = _obter_pagamento(pk)
    return _entregar_arquivo(request, pagamento.ob_arquivo, pagamento.ob_tipo, pagamento.ob_nome_original,
                             "Pagamento", pagamento.pk, pagamento.processo)


def valor_antes(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    voltar = reverse("contratos:detalhe", args=[pk])
    antes = servicos.instantaneo(processo)
    pagos_no_sistema = regras.total_pago(processo) - processo.valor_pago_antes
    total = regras.valor_total(processo)
    form = ValorPagoAntesForm(request.POST or None, instance=processo)
    if request.method == "POST" and form.is_valid():
        servicos.atualizar_processo(request, form, antes)
        messages.success(request, "Valor atualizado.")
        return redirecionar(request, voltar)
    return render_janela(request, "contratos/_form_valor_antes.html", {
        "form": form, "p": processo, "url_cancelar": voltar, "valor_total": total,
        "pagos_no_sistema": pagos_no_sistema,
    })


# ---------- Publicações do Diário Oficial ----------

def nova_publicacao(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    voltar = reverse("contratos:detalhe", args=[pk])
    form = PublicacaoForm(request.POST or None, request.FILES or None, processo=processo,
                          referencia=request.GET.get("ref"))
    if request.method == "POST" and form.is_valid():
        servicos.anexar_publicacao(request, processo, form)
        messages.success(request, "Publicação anexada.")
        return redirecionar(request, voltar)
    return render_janela(request, "contratos/_form_publicacao.html", {"form": form, "p": processo,
                                                                      "url_cancelar": voltar})


def _obter_publicacao(pk):
    return get_object_or_404(PublicacaoDOE.objects.select_related("processo"), pk=pk,
                             processo__excluido_em__isnull=True)


def arquivo_publicacao(request, pk):
    publicacao = _obter_publicacao(pk)
    return _entregar_arquivo(request, publicacao.arquivo, publicacao.arquivo_tipo, publicacao.arquivo_nome_original,
                             "PublicacaoDOE", publicacao.pk, publicacao.processo)


@require_POST
@admin_obrigatorio
def excluir_publicacao(request, pk):
    publicacao = _obter_publicacao(pk)
    processo_id = publicacao.processo_id
    servicos.excluir_publicacao(request, publicacao)
    messages.success(request, "Publicação excluída.")
    return redirect("contratos:detalhe", pk=processo_id)


# ---------- Lembretes ----------

def lembretes(request):
    contexto = consultas.dados_lembretes(request.GET.get("filtro"), timezone.localdate(), request.user)
    return render(request, "contratos/lembretes.html", contexto)


def _obter_lembrete(pk):
    return get_object_or_404(Lembrete.objects.select_related("processo").prefetch_related("processo__editores"),
                             pk=pk, processo__excluido_em__isnull=True)


def _render_form_lembrete(request, form, url_form, titulo, subtitulo, voltar):
    return render_janela(request, "contratos/_form_lembrete.html", {
        "form": form, "url_form": url_form, "titulo_janela": titulo, "subtitulo_janela": subtitulo,
        "url_cancelar": voltar, "next": voltar, "sugestoes": SUGESTOES_LEMBRETE,
    })


def novo_lembrete(request):
    """Lembrete sem processo definido: a pessoa escolhe entre os que pode editar."""
    voltar = destino_seguro(request, reverse("contratos:lembretes"))
    form = LembreteForm(request.POST or None, escolher_processo_de=request.user)
    if request.method == "POST" and form.is_valid():
        servicos.salvar_lembrete(request, form, form.cleaned_data["processo"])
        messages.success(request, "Lembrete salvo.")
        return redirecionar(request, voltar)
    return _render_form_lembrete(request, form, reverse("contratos:novo_lembrete"), "Novo lembrete",
                                 "Lembrete para um processo específico", voltar)


def novo_lembrete_processo(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    voltar = reverse("contratos:detalhe", args=[pk])
    form = LembreteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        servicos.salvar_lembrete(request, form, processo)
        messages.success(request, "Lembrete salvo.")
        return redirecionar(request, voltar)
    return _render_form_lembrete(request, form, reverse("contratos:novo_lembrete_processo", args=[pk]),
                                 "Novo lembrete", f"{processo.numero_processo} · {processo.contratada}", voltar)


def editar_lembrete(request, pk):
    lembrete = _obter_lembrete(pk)
    _exigir_edicao(request, lembrete.processo)
    voltar = reverse("contratos:detalhe", args=[lembrete.processo_id])
    antes = servicos._instantaneo_lembrete(lembrete)
    form = LembreteForm(request.POST or None, instance=lembrete)
    if request.method == "POST" and form.is_valid():
        servicos.salvar_lembrete(request, form, lembrete.processo, antes=antes)
        messages.success(request, "Lembrete salvo.")
        return redirecionar(request, voltar)
    return _render_form_lembrete(request, form, reverse("contratos:editar_lembrete", args=[pk]), "Editar lembrete",
                                 f"{lembrete.processo.numero_processo} · {lembrete.processo.contratada}", voltar)


@require_POST
def alternar_lembrete(request, pk):
    lembrete = _obter_lembrete(pk)
    _exigir_edicao(request, lembrete.processo)
    servicos.alternar_lembrete(request, lembrete)
    messages.success(request, "Lembrete concluído." if lembrete.concluido else "Lembrete reaberto.")
    return recarregar(request, destino_seguro(request, reverse("contratos:lembretes")))


@require_POST
def excluir_lembrete(request, pk):
    lembrete = _obter_lembrete(pk)
    _exigir_edicao(request, lembrete.processo)
    processo_id = lembrete.processo_id
    servicos.excluir_lembrete(request, lembrete)
    messages.success(request, "Lembrete excluído.")
    return redirect("contratos:detalhe", pk=processo_id)


@require_POST
def recriar_automaticos(request, pk):
    processo = _obter(pk)
    _exigir_edicao(request, processo)
    quantidade = servicos.gerar_lembretes_automaticos(request, processo)
    messages.success(request, f"Lembretes automáticos recriados: {quantidade}.")
    return redirect("contratos:detalhe", pk=pk)


# ---------- Configurações e dados ----------

@admin_obrigatorio
def editar_configuracao(request):
    config = Configuracao.obter()
    campos = ConfiguracaoForm.Meta.fields
    antes = {campo: getattr(config, campo) for campo in campos}
    form = ConfiguracaoForm(request.POST or None, instance=config)
    if request.method == "POST" and form.is_valid():
        form.save()
        depois = {campo: getattr(config, campo) for campo in campos}
        if antes != depois:
            registrar(request, "configuracao", "Configuracao", config.pk, "Configurações alteradas",
                      antes=antes, depois=depois)
        messages.success(request, "Configurações salvas.")
        return redirecionar(request, reverse("contas:configuracoes"))
    return render_janela(request, "contratos/_form_configuracao.html", {"form": form})


def _baixar(conteudo, tipo, nome):
    return HttpResponse(conteudo, content_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


def exportar(request, formato):
    """Inclui valores em R$; por isso cada exportação fica registrada na auditoria."""
    hoje = timezone.localdate()
    config = Configuracao.obter()
    registrar(request, "exportacao", "Processo", None, f"Exportação dos contratos ({formato})")
    nome = f"contratos-{hoje:%Y-%m-%d}.{formato}"
    if formato == "csv":
        return _baixar(exportacao.gerar_csv(config, hoje), "text/csv; charset=utf-8", nome)
    return _baixar(
        exportacao.gerar_excel(config, hoje),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", nome,
    )


@admin_obrigatorio
def importar(request):
    form = ImportarForm(request.POST or None, request.FILES or None)
    erros = []
    if request.method == "POST" and form.is_valid():
        resultado = importacao.importar(request, form.cleaned_data["arquivo"])
        erros = resultado.erros
        if not erros:
            registrar(request, "importacao", "Processo", None, f"Planilha importada: {resultado.criados} processo(s)")
            messages.success(request, f"{resultado.criados} processo(s) importado(s).")
            return redirecionar(request, reverse("contratos:processos"))
    return render_janela(request, "contratos/_form_importar.html", {"form": form, "erros": erros[:100]})


@admin_obrigatorio
def modelo_planilha(request):
    return _baixar(importacao.gerar_modelo(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   "modelo-processos.xlsx")


# ---------- Calendário ----------

def calendario(request):
    return render(request, "contratos/calendario.html", {
        **consultas.dados_calendario(request.GET.get("mes"), timezone.localdate()),
        "dias_semana": ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"],
    })
