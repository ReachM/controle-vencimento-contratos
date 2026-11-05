"""Alterações em processos. Cada uma grava o responsável e o registro de auditoria."""
from decimal import Decimal

from django.db import models, transaction
from django.utils import timezone

from auditoria.servicos import registrar

from . import regras
from .formatos import brl, mes_referencia
from .arquivos import nome_seguro
from .models import Configuracao, Lembrete, Pagamento, Processo, PublicacaoDOE

DETALHES_LEMBRETE_AUTOMATICO = (
    "Lembrete automático: avaliar prorrogação de prazo (termo aditivo de prazo) "
    "e saldo contratual (termo aditivo de valor)."
)


class RegraProcesso(Exception):
    """Ação recusada por regra de negócio; a mensagem é exibida ao usuário."""

CAMPOS_AUDITADOS = [
    "numero_processo", "numero_contrato", "objeto", "contratada", "cnpj", "modalidade", "setor", "fiscal",
    "data_inicio", "data_fim", "valor_inicial", "valor_parcela", "dia_pagamento", "valor_pago_antes",
    "situacao", "observacoes",
]
ROTULOS_EXTRAS = {
    "gestor": "Gestor do contrato", "editores": "Autorizados a editar", "valor_acrescido": "Valor acrescido",
    "valor_pago": "Valor pago", "ob": "Ordem bancária",
}
CAMPOS_DINHEIRO_EXTRAS = {"valor_acrescido", "valor_pago"}
ACOES_COM_DETALHE = ("edicao", "permissao", "aditivo", "aditivo_exclusao", "pagamento", "pagamento_desfeito")


def instantaneo(processo):
    dados = {campo: getattr(processo, campo) for campo in CAMPOS_AUDITADOS}
    dados["gestor"] = processo.gestor_exibicao
    return dados


def _so_diferencas(antes, depois):
    alterados = [campo for campo in depois if antes.get(campo) != depois[campo]]
    return {c: antes.get(c) for c in alterados}, {c: depois[c] for c in alterados}


@transaction.atomic
def criar_processo(request, form):
    processo = form.save(commit=False)
    processo.cadastrado_por = request.user
    processo.cadastrado_por_nome = request.user.nome
    processo.save()
    registrar(request, "criacao", "Processo", processo.pk, "Processo cadastrado",
              depois=instantaneo(processo), processo=processo)
    if form.cleaned_data.get("criar_lembretes"):
        gerar_lembretes_automaticos(request, processo)
    return processo


@transaction.atomic
def atualizar_processo(request, form, antes):
    """`antes` é o instantâneo feito antes de o formulário alterar a instância."""
    processo = form.save(commit=False)
    processo.atualizado_por = request.user
    processo.atualizado_por_nome = request.user.nome
    processo.atualizado_em = timezone.now()
    processo.save()
    valores_antes, valores_depois = _so_diferencas(antes, instantaneo(processo))
    if valores_depois:
        registrar(request, "edicao", "Processo", processo.pk, "Dados do processo alterados",
                  antes=valores_antes, depois=valores_depois, processo=processo)
    # Vencimento mudou: os automáticos pendentes passariam a avisar nas datas erradas.
    if "data_fim" in valores_depois and processo.lembretes.filter(automatico=True, concluido=False).exists():
        gerar_lembretes_automaticos(request, processo)
    return processo


@transaction.atomic
def alternar_encerramento(request, processo):
    antes = processo.situacao
    processo.situacao = (
        Processo.Situacao.ATIVO if processo.situacao == Processo.Situacao.ENCERRADO else Processo.Situacao.ENCERRADO
    )
    processo.atualizado_por = request.user
    processo.atualizado_por_nome = request.user.nome
    processo.atualizado_em = timezone.now()
    processo.save()
    descricao = "Contrato marcado como encerrado" if processo.situacao == "encerrado" else "Contrato reativado"
    registrar(request, "situacao", "Processo", processo.pk, descricao,
              antes={"situacao": antes}, depois={"situacao": processo.situacao}, processo=processo)
    return processo


@transaction.atomic
def excluir_processo(request, processo):
    """Exclusão lógica: o registro e o histórico permanecem no banco."""
    processo.excluido_em = timezone.now()
    processo.excluido_por_nome = request.user.nome
    processo.save()
    registrar(request, "exclusao", "Processo", processo.pk, f"Processo {processo.numero_processo} excluído",
              antes=instantaneo(processo), processo=processo)


@transaction.atomic
def definir_editores(request, processo, escolhidos):
    antes = sorted(u.nome for u in processo.editores.all())
    processo.editores.set(escolhidos)
    depois = sorted(u.nome for u in escolhidos)
    if antes != depois:
        registrar(request, "permissao", "Processo", processo.pk, "Autorizados a editar alterados",
                  antes={"editores": antes}, depois={"editores": depois}, processo=processo)


# ---------- Termos aditivos ----------

def _carimbar_atualizacao(request, processo):
    processo.atualizado_por = request.user
    processo.atualizado_por_nome = request.user.nome
    processo.atualizado_em = timezone.now()


def _instantaneo_aditivo(aditivo):
    return {
        "identificacao": aditivo.identificacao, "tipo": aditivo.tipo, "data_assinatura": aditivo.data_assinatura,
        "data_fim_anterior": aditivo.data_fim_anterior, "nova_data_fim": aditivo.nova_data_fim,
        "valor_acrescido": aditivo.valor_acrescido, "descricao": aditivo.descricao,
    }


@transaction.atomic
def registrar_aditivo(request, processo, form):
    # A trava evita que dois aditivos simultâneos guardem a mesma "data anterior".
    travado = Processo.objects.select_for_update().get(pk=processo.pk)
    aditivo = form.save(commit=False)
    aditivo.processo = travado
    aditivo.registrado_por = request.user
    aditivo.registrado_por_nome = request.user.nome
    antes = {}
    depois = _instantaneo_aditivo(aditivo)
    com_prazo = aditivo.tipo in regras.TIPOS_COM_PRAZO
    if com_prazo:
        aditivo.data_fim_anterior = travado.data_fim
        depois["data_fim_anterior"] = travado.data_fim
        antes["data_fim"] = travado.data_fim
        depois["data_fim"] = aditivo.nova_data_fim
        travado.data_fim = aditivo.nova_data_fim
        _carimbar_atualizacao(request, travado)
        travado.save()
    if aditivo.tipo not in regras.TIPOS_COM_VALOR:
        depois.pop("valor_acrescido")
    aditivo.save()
    registrar(request, "aditivo", "TermoAditivo", aditivo.pk, f"{aditivo.identificacao} registrado",
              antes=antes or None, depois=depois, processo=travado)
    if com_prazo and form.cleaned_data.get("regerar_lembretes"):
        gerar_lembretes_automaticos(request, travado)
    return aditivo


@transaction.atomic
def excluir_aditivo(request, aditivo):
    """Só o aditivo de prazo mais recente pode sair: excluir um anterior deixaria a vigência errada."""
    travado = Processo.objects.select_for_update().get(pk=aditivo.processo_id)
    antes = _instantaneo_aditivo(aditivo)
    depois = None
    restaurada = None
    if aditivo.tipo in regras.TIPOS_COM_PRAZO:
        ultimo = travado.aditivos.filter(tipo__in=regras.TIPOS_COM_PRAZO).order_by("-pk").first()
        if ultimo.pk != aditivo.pk:
            raise RegraProcesso(f"Exclua primeiro o {ultimo.identificacao}, o aditivo de prazo mais recente.")
        # Se o vencimento foi alterado à mão depois do aditivo, a data atual é mantida.
        if aditivo.data_fim_anterior and travado.data_fim == aditivo.nova_data_fim:
            if aditivo.data_fim_anterior < travado.data_inicio:
                raise RegraProcesso("A data anterior é anterior ao início da vigência. Corrija o início primeiro.")
            antes["data_fim"] = travado.data_fim
            restaurada = aditivo.data_fim_anterior
            depois = {"data_fim": restaurada}
            travado.data_fim = restaurada
            _carimbar_atualizacao(request, travado)
            travado.save()
    registrar(request, "aditivo_exclusao", "TermoAditivo", aditivo.pk, f"{aditivo.identificacao} excluído",
              antes=antes, depois=depois, processo=travado)
    aditivo.publicacoes.update(referente_a=PublicacaoDOE.Referente.OUTRO)
    aditivo.delete()
    if restaurada and travado.lembretes.filter(automatico=True, concluido=False).exists():
        gerar_lembretes_automaticos(request, travado)
    return restaurada


# ---------- Pagamentos ----------

def _instantaneo_pagamento(pagamento):
    dados = {
        "mes_referencia": pagamento.mes_referencia, "data_vencimento": pagamento.data_vencimento,
        "valor_pago": pagamento.valor_pago, "data_pagamento": pagamento.data_pagamento,
        "documento": pagamento.documento,
    }
    if pagamento.ob_arquivo:
        dados["ob"] = pagamento.ob_nome_original
    return dados


def _apagar_do_disco_depois(arquivo):
    """O arquivo só sai do disco depois que a alteração foi gravada no banco."""
    nome, armazenamento = arquivo.name, arquivo.storage
    if nome:
        transaction.on_commit(lambda: armazenamento.delete(nome))


def _preencher_ob(request, pagamento, arquivo, tipo):
    pagamento.ob_arquivo = arquivo
    pagamento.ob_nome_original = nome_seguro(arquivo.name)
    pagamento.ob_tipo = tipo
    pagamento.ob_tamanho = arquivo.size
    pagamento.ob_anexada_por_nome = request.user.nome
    pagamento.ob_anexada_em = timezone.now()


@transaction.atomic
def registrar_pagamento(request, processo, form, mes, vencimento):
    travado = Processo.objects.select_for_update().get(pk=processo.pk)
    if travado.pagamentos.filter(mes_referencia=mes).exists():
        raise RegraProcesso(f"A parcela de {mes_referencia(mes)} já foi registrada.")
    pagamento = form.save(commit=False)
    pagamento.processo = travado
    pagamento.mes_referencia = mes
    pagamento.data_vencimento = vencimento
    pagamento.registrado_por = request.user
    pagamento.registrado_por_nome = request.user.nome
    arquivo = form.cleaned_data.get("ob")
    if arquivo:
        _preencher_ob(request, pagamento, arquivo, form.tipo_ob)
    pagamento.save()
    registrar(request, "pagamento", "Pagamento", pagamento.pk, f"Pagamento de {mes_referencia(mes)} registrado",
              depois=_instantaneo_pagamento(pagamento), processo=travado)
    return pagamento


@transaction.atomic
def desfazer_pagamento(request, pagamento):
    registrar(request, "pagamento_desfeito", "Pagamento", pagamento.pk,
              f"Pagamento de {mes_referencia(pagamento.mes_referencia)} desfeito",
              antes=_instantaneo_pagamento(pagamento), processo=pagamento.processo)
    arquivo = pagamento.ob_arquivo
    pagamento.delete()
    _apagar_do_disco_depois(arquivo)


@transaction.atomic
def anexar_ob(request, pagamento, form):
    """Anexa a OB a um pagamento já registrado ou troca a atual. Retorna se houve troca."""
    travado = Pagamento.objects.select_for_update().get(pk=pagamento.pk)
    anterior = travado.ob_arquivo
    nome_anterior = travado.ob_nome_original if anterior else None
    _preencher_ob(request, travado, form.cleaned_data["ob"], form.tipo_ob)
    travado.save()
    registrar(request, "pagamento", "Pagamento", travado.pk,
              f"OB {'trocada' if nome_anterior else 'anexada'}: parcela de {mes_referencia(travado.mes_referencia)}",
              antes={"ob": nome_anterior} if nome_anterior else None, depois={"ob": travado.ob_nome_original},
              processo=pagamento.processo)
    _apagar_do_disco_depois(anterior)
    return bool(nome_anterior)


# ---------- Publicações do Diário Oficial ----------

def _instantaneo_publicacao(publicacao):
    return {
        "referente_a": publicacao.referente_a, "aditivo": publicacao.aditivo_id, "tipo": publicacao.tipo,
        "edicao": publicacao.edicao, "data_publicacao": publicacao.data_publicacao, "pagina": publicacao.pagina,
        "link": publicacao.link, "arquivo": publicacao.arquivo_nome_original, "observacao": publicacao.observacao,
    }


@transaction.atomic
def anexar_publicacao(request, processo, form):
    publicacao = form.save(commit=False)
    publicacao.processo = processo
    referencia = form.cleaned_data["referencia"]
    if referencia in form.aditivos:
        publicacao.referente_a = PublicacaoDOE.Referente.ADITIVO
        publicacao.aditivo = form.aditivos[referencia]
    else:
        publicacao.referente_a = referencia
    arquivo = form.cleaned_data.get("arquivo")
    if arquivo:
        publicacao.arquivo_nome_original = nome_seguro(arquivo.name)
        publicacao.arquivo_tipo = form.tipo_arquivo
        publicacao.arquivo_tamanho = arquivo.size
    publicacao.anexado_por = request.user
    publicacao.anexado_por_nome = request.user.nome
    publicacao.save()
    registrar(request, "publicacao", "PublicacaoDOE", publicacao.pk,
              f"Publicação anexada: {publicacao.get_tipo_display()}",
              depois=_instantaneo_publicacao(publicacao), processo=processo)
    return publicacao


@transaction.atomic
def excluir_publicacao(request, publicacao):
    registrar(request, "publicacao", "PublicacaoDOE", publicacao.pk,
              f"Publicação excluída: {publicacao.get_tipo_display()}",
              antes=_instantaneo_publicacao(publicacao), processo=publicacao.processo)
    arquivo = publicacao.arquivo
    publicacao.delete()
    _apagar_do_disco_depois(arquivo)


# ---------- Lembretes ----------

@transaction.atomic
def gerar_lembretes_automaticos(request, processo):
    """Troca os automáticos pendentes pelos da vigência atual. Os já concluídos ficam, e não se repetem."""
    hoje = timezone.localdate()
    config = Configuracao.obter()
    processo.lembretes.filter(automatico=True, concluido=False).delete()
    ja_concluidos = set(processo.lembretes.filter(automatico=True, concluido=True).values_list("data", flat=True))
    novos = [
        Lembrete(processo=processo, automatico=True, data=data, titulo=regras.titulo_lembrete_automatico(dias),
                 detalhes=DETALHES_LEMBRETE_AUTOMATICO)
        for dias, data in regras.lembretes_automaticos(processo.data_fim, config.dias_lembretes_auto, hoje)
        if data not in ja_concluidos
    ]
    Lembrete.objects.bulk_create(novos)
    registrar(request, "lembrete", "Lembrete", None, f"Lembretes automáticos gerados: {len(novos)}",
              depois={"datas": [lembrete.data for lembrete in novos]}, processo=processo)
    return len(novos)


def _instantaneo_lembrete(lembrete):
    return {"titulo": lembrete.titulo, "data": lembrete.data, "detalhes": lembrete.detalhes,
            "automatico": lembrete.automatico, "concluido": lembrete.concluido}


@transaction.atomic
def salvar_lembrete(request, form, processo, antes=None):
    lembrete = form.save(commit=False)
    lembrete.processo = processo
    lembrete.save()
    descricao = f"Lembrete {'alterado' if antes else 'criado'}: {lembrete.titulo}"
    registrar(request, "lembrete", "Lembrete", lembrete.pk, descricao, antes=antes,
              depois=_instantaneo_lembrete(lembrete), processo=processo)
    return lembrete


@transaction.atomic
def alternar_lembrete(request, lembrete):
    lembrete.concluido = not lembrete.concluido
    lembrete.save(update_fields=["concluido"])
    descricao = f"Lembrete {'concluído' if lembrete.concluido else 'reaberto'}: {lembrete.titulo}"
    registrar(request, "lembrete", "Lembrete", lembrete.pk, descricao, processo=lembrete.processo)


@transaction.atomic
def excluir_lembrete(request, lembrete):
    registrar(request, "lembrete", "Lembrete", lembrete.pk, f"Lembrete excluído: {lembrete.titulo}",
              antes=_instantaneo_lembrete(lembrete), processo=lembrete.processo)
    lembrete.delete()


# ---------- Histórico para exibição ----------

def _rotulo(campo):
    if campo in ROTULOS_EXTRAS:
        return ROTULOS_EXTRAS[campo]
    return str(Processo._meta.get_field(campo).verbose_name).capitalize()


def _valor_legivel(campo, valor):
    if valor in (None, "", []):
        return "—"
    if isinstance(valor, list):
        return ", ".join(valor)
    if campo in CAMPOS_DINHEIRO_EXTRAS:
        return brl(Decimal(str(valor)))
    if campo in ROTULOS_EXTRAS:
        return str(valor)
    modelo = Processo._meta.get_field(campo)
    if isinstance(modelo, models.DecimalField):
        return brl(Decimal(str(valor)))
    if isinstance(modelo, models.DateField):
        ano, mes, dia = str(valor).split("-")
        return f"{dia}/{mes}/{ano}"
    if modelo.choices:
        return dict(modelo.choices).get(valor, valor)
    return str(valor)


def historico(processo, limite=50):
    """Registros de auditoria do processo, em texto legível, do mais recente ao mais antigo."""
    linhas = []
    for log in processo.logs.all()[:limite]:
        alteracoes = []
        if log.acao in ACOES_COM_DETALHE and log.depois:
            antes = log.antes or {}
            for campo, novo in log.depois.items():
                if campo not in CAMPOS_AUDITADOS and campo not in ROTULOS_EXTRAS:
                    continue  # ex.: identificação do aditivo, que já está na descrição
                alteracoes.append({
                    "campo": _rotulo(campo),
                    "antes": _valor_legivel(campo, antes.get(campo)),
                    "depois": _valor_legivel(campo, novo),
                })
        linhas.append({"quando": log.quando, "quem": log.usuario_nome, "descricao": log.descricao,
                       "alteracoes": alteracoes})
    return linhas
