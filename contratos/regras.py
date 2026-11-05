"""Regras de negócio dos contratos.

As funções recebem a data de "hoje" como parâmetro, para que os testes não dependam do relógio.
Todo cálculo de dinheiro usa Decimal.
"""
import calendar
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone
from django.utils.html import format_html

from .formatos import brl, data_br, mes_referencia, percentual

ZERO = Decimal("0.00")
CEM = Decimal("100")
PERC_BARRA_VERMELHA = Decimal("95")
TOLERANCIA_PROJECAO = Decimal("0.01")

VENCIDO = "vencido"
CRITICO = "critico"
ALERTA = "alerta"
ATENCAO = "atencao"
REGULAR = "regular"
ENCERRADO = "encerrado"

TIPOS_COM_VALOR = ("valor", "prazo_valor")
TIPOS_COM_PRAZO = ("prazo", "prazo_valor")


# ---------- Situação ----------

def dias_para_vencer(data_fim, hoje):
    return (data_fim - hoje).days


def situacao(processo, config, hoje):
    if processo.situacao == "encerrado":
        return ENCERRADO
    dias = dias_para_vencer(processo.data_fim, hoje)
    if dias < 0:
        return VENCIDO
    if dias <= config.dias_critico:
        return CRITICO
    if dias <= config.dias_alerta:
        return ALERTA
    if dias <= config.dias_atencao:
        return ATENCAO
    return REGULAR


def rotulo_situacao(codigo, config):
    return {
        VENCIDO: "Vencido",
        CRITICO: f"Até {config.dias_critico} dias",
        ALERTA: f"Até {config.dias_alerta} dias",
        ATENCAO: f"Até {config.dias_atencao} dias",
        REGULAR: "Regular",
        ENCERRADO: "Encerrado",
    }[codigo]


def texto_dias(data_fim, hoje):
    dias = dias_para_vencer(data_fim, hoje)
    if dias == 0:
        return "vence hoje"
    if dias == 1:
        return "vence amanhã"
    if dias > 0:
        return f"vence em {dias} dias"
    if dias == -1:
        return "venceu ontem"
    return f"vencido há {-dias} dias"


# ---------- Valores ----------

def soma_aditivos_valor(processo):
    return sum((a.valor_acrescido for a in processo.aditivos.all() if a.tipo in TIPOS_COM_VALOR), ZERO)


def soma_acrescimos(processo):
    """Só aditivos do tipo "valor" contam para o limite do art. 125 da Lei 14.133/2021."""
    return sum((a.valor_acrescido for a in processo.aditivos.all() if a.tipo == "valor"), ZERO)


def valor_total(processo):
    return processo.valor_inicial + soma_aditivos_valor(processo)


def total_pago(processo):
    return processo.valor_pago_antes + sum((p.valor_pago for p in processo.pagamentos.all()), ZERO)


def valor_devedor(processo):
    return valor_total(processo) - total_pago(processo)


def perc_pago(processo):
    total = valor_total(processo)
    return total_pago(processo) / total * CEM if total else ZERO


def perc_acrescimos(processo):
    return soma_acrescimos(processo) / processo.valor_inicial * CEM if processo.valor_inicial else ZERO


def parcelas_equivalentes(devedor, parcela):
    """Quantas parcelas o valor devedor representa, arredondando para cima."""
    if not parcela or devedor <= 0:
        return 0
    return math.ceil(devedor / parcela)


# ---------- Parcelas ----------

def vencimento_no_mes(dia, ano, mes):
    """O dia informado; se o mês tiver menos dias, o último dia do mês."""
    return date(ano, mes, min(dia, calendar.monthrange(ano, mes)[1]))


def parcelas_na_vigencia(data_inicio, data_fim, dia):
    """Parcelas [(mês de referência "AAAA-MM", vencimento)] que caem dentro da vigência."""
    if not dia:
        return []
    parcelas = []
    ano, mes = data_inicio.year, data_inicio.month
    while (ano, mes) <= (data_fim.year, data_fim.month):
        vencimento = vencimento_no_mes(dia, ano, mes)
        if data_inicio <= vencimento <= data_fim:
            parcelas.append((f"{ano:04d}-{mes:02d}", vencimento))
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return parcelas


def contagem_parcelas(processo):
    """(pagas, total). Pagamento fora da vigência atual (ex.: aditivo excluído) continua contando."""
    meses = {mes for mes, _ in parcelas_na_vigencia(processo.data_inicio, processo.data_fim, processo.dia_pagamento)}
    pagas = {p.mes_referencia for p in processo.pagamentos.all()}
    return len(pagas), len(meses | pagas)


def inicio_cobranca(processo):
    """Não se acusa atraso de parcelas anteriores à data de cadastro do processo no sistema."""
    return max(processo.data_inicio, timezone.localtime(processo.cadastrado_em).date())


def _pagamentos_por_mes(processo):
    return {pagamento.mes_referencia: pagamento for pagamento in processo.pagamentos.all()}


def parcelas_restantes(processo):
    """Parcelas [(mês, vencimento)] sem pagamento até o fim da vigência; inclui as atrasadas."""
    if processo.situacao == "encerrado":
        return []
    pagas = _pagamentos_por_mes(processo)
    desde = inicio_cobranca(processo)
    return [
        (mes, vencimento)
        for mes, vencimento in parcelas_na_vigencia(processo.data_inicio, processo.data_fim, processo.dia_pagamento)
        if mes not in pagas and vencimento >= desde
    ]


def parcelas_atrasadas(processo, hoje):
    return [(mes, vencimento) for mes, vencimento in parcelas_restantes(processo) if vencimento < hoje]


def divida_em_atraso(processo, hoje):
    """Parcelas atrasadas × valor da parcela."""
    return len(parcelas_atrasadas(processo, hoje)) * (processo.valor_parcela or ZERO)


def proximo_pagamento(processo):
    restantes = parcelas_restantes(processo)
    return restantes[0][1] if restantes else None


def valor_sugerido(processo):
    """A parcela ou, se for menor, o valor devedor."""
    parcela = processo.valor_parcela
    if not parcela:
        return None
    devedor = valor_devedor(processo)
    return min(parcela, devedor) if devedor > 0 else parcela


@dataclass(frozen=True)
class Projecao:
    parcelas: int
    necessario: Decimal
    devedor: Decimal
    falta: Decimal


def projecao(processo):
    """O valor devedor cobre as parcelas restantes? Diferença menor que 1% da parcela é arredondamento."""
    parcela = processo.valor_parcela or ZERO
    quantidade = len(parcelas_restantes(processo))
    necessario = quantidade * parcela
    devedor = valor_devedor(processo)
    falta = max(ZERO, necessario - devedor)
    if falta < parcela * TOLERANCIA_PROJECAO:
        falta = ZERO
    return Projecao(quantidade, necessario, devedor, falta)


# ---------- Extrato ----------

PAGA = "paga"
VENCE_HOJE = "vence_hoje"
ATRASADA = "atrasada"
PREVISTA = "prevista"
ANTES_DO_CADASTRO = "antes_do_cadastro"
NAO_PAGA = "nao_paga"


@dataclass(frozen=True)
class LinhaExtrato:
    numero: int
    mes: str
    rotulo_mes: str
    vencimento: date
    situacao: str
    dias_atraso: int
    pagamento: object
    previsto: Decimal
    saldo: Decimal


@dataclass(frozen=True)
class Extrato:
    linhas: list
    total: int
    pagas: int


def _situacao_parcela(processo, vencimento, desde, hoje):
    if vencimento < desde:
        return ANTES_DO_CADASTRO
    if processo.situacao == "encerrado":
        return NAO_PAGA
    if vencimento == hoje:
        return VENCE_HOJE
    return ATRASADA if vencimento < hoje else PREVISTA


def extrato(processo, hoje):
    """Valor total, menos cada parcela paga, igual ao valor devedor.

    Parcela anterior ao cadastro e sem registro não é subtraída da previsão: ela já está
    representada no "valor pago antes do cadastro". (O protótipo descontava duas vezes.)
    """
    pagas = _pagamentos_por_mes(processo)
    parcelas = dict(parcelas_na_vigencia(processo.data_inicio, processo.data_fim, processo.dia_pagamento))
    # Pagamento fora da vigência atual (ex.: aditivo excluído) continua no extrato.
    meses = sorted(set(parcelas) | set(pagas))
    desde = inicio_cobranca(processo)
    parcela = processo.valor_parcela or ZERO
    real = previsto_acumulado = valor_total(processo) - processo.valor_pago_antes

    linhas = []
    for numero, mes in enumerate(meses, start=1):
        pagamento = pagas.get(mes)
        if pagamento:
            vencimento = pagamento.data_vencimento
            real -= pagamento.valor_pago
            previsto_acumulado -= pagamento.valor_pago
            situacao, previsto, saldo, atraso = PAGA, ZERO, real, 0
        else:
            vencimento = parcelas[mes]
            situacao = _situacao_parcela(processo, vencimento, desde, hoje)
            atraso = (hoje - vencimento).days if situacao == ATRASADA else 0
            if situacao == ANTES_DO_CADASTRO:
                previsto, saldo = ZERO, previsto_acumulado
            else:
                previsto = max(ZERO, min(parcela, previsto_acumulado))
                previsto_acumulado -= parcela
                saldo = previsto_acumulado
        linhas.append(LinhaExtrato(numero, mes, mes_referencia(mes), vencimento, situacao, atraso,
                                   pagamento, previsto, saldo))
    return Extrato(linhas, len(meses), len(pagas))


def somar_meses(data, meses):
    """Soma meses mantendo o dia; se o mês de destino for mais curto, usa o último dia dele."""
    indice = data.year * 12 + (data.month - 1) + meses
    ano, mes = indice // 12, indice % 12 + 1
    return vencimento_no_mes(data.day, ano, mes)


# ---------- Lembretes ----------

def dias_lembretes(texto):
    """Interpreta "120,90,60,30": só números positivos, sem repetição, do maior para o menor."""
    numeros = {int(n) for n in re.split(r"[,; ]+", str(texto or "").strip()) if n.isdigit() and int(n) > 0}
    return sorted(numeros, reverse=True)


def lembretes_automaticos(data_fim, texto_dias, hoje):
    """Lembretes [(dias antes, data)] da vigência informada. Só datas de hoje em diante."""
    datas = ((dias, data_fim - timedelta(days=dias)) for dias in dias_lembretes(texto_dias))
    return [(dias, data) for dias, data in datas if data >= hoje]


def titulo_lembrete_automatico(dias):
    return f"Verificar necessidade de aditivo — faltam {dias} dias para o vencimento"


def quando_lembrete(data, concluido, hoje):
    if concluido:
        return "concluído"
    dias = (data - hoje).days
    if dias < 0:
        return f"atrasado {-dias} dia(s)"
    if dias == 0:
        return "hoje"
    return "amanhã" if dias == 1 else f"em {dias} dias"


# ---------- Calendário ----------

def grade_do_mes(ano, mes):
    """As 42 datas da grade mensal, começando no domingo."""
    primeiro = date(ano, mes, 1)
    inicio = primeiro - timedelta(days=(primeiro.weekday() + 1) % 7)
    return [inicio + timedelta(days=i) for i in range(42)]


# ---------- Recomendações ----------

@dataclass(frozen=True)
class Recomendacao:
    codigo: str
    classe: str
    texto: str
    documental: bool = False


def recomendacoes(processo, config, hoje, com_valores=True):
    """Recomendações do processo. Com com_valores=False, o texto não traz nenhum valor em R$.

    Os avisos documentais (Diário Oficial) não colocam o processo na lista de atenção.
    """
    if processo.situacao == "encerrado":
        return []
    lista = []
    dias = dias_para_vencer(processo.data_fim, hoje)
    fim = data_br(processo.data_fim)

    if dias < 0:
        lista.append(Recomendacao("vencido", "r-red", format_html(
            "Contrato <b>vencido em {}</b> ({} dia(s)). Verificar se houve aditivo de prazo não registrado "
            "ou providenciar a regularização / nova contratação.", fim, -dias)))
    elif dias <= config.dias_critico:
        lista.append(Recomendacao("critico", "r-orange", format_html(
            "Vigência termina em <b>{} dia(s)</b> ({}). Prazo crítico para formalizar <b>termo aditivo de prazo</b>.",
            dias, fim)))
    elif dias <= config.dias_atencao:
        lista.append(Recomendacao("atencao", "r-yellow", format_html(
            "Vigência termina em <b>{} dias</b> ({}). Avaliar necessidade de <b>termo aditivo de prazo</b> "
            "e iniciar a instrução do processo.", dias, fim)))

    pago = perc_pago(processo)
    if pago >= config.perc_saldo_baixo:
        detalhe = f" (valor devedor de {brl(valor_devedor(processo))})" if com_valores else ""
        lista.append(Recomendacao(
            "saldo", "r-red" if pago >= PERC_BARRA_VERMELHA else "r-orange",
            format_html("<b>{}</b> do valor do contrato já pago{}. Avaliar <b>termo aditivo de valor</b>.",
                        percentual(pago), detalhe)))

    calculo = projecao(processo)
    if calculo.falta > 0 and dias >= 0:
        if com_valores:
            texto = format_html(
                "O valor devedor ({}) <b>não cobre as {} parcela(s) restantes</b> até o vencimento ({}). "
                "Faltam <b>{}</b> — avaliar <b>termo aditivo de valor</b>.",
                brl(calculo.devedor), calculo.parcelas, brl(calculo.necessario), brl(calculo.falta))
        else:
            texto = format_html(
                "O valor devedor <b>não cobre as {} parcela(s) restantes</b> até o vencimento — "
                "avaliar <b>termo aditivo de valor</b>.", calculo.parcelas)
        lista.append(Recomendacao("projecao", "r-red", texto))

    atrasadas = parcelas_atrasadas(processo, hoje)
    if atrasadas:
        meses = ", ".join(mes_referencia(mes) for mes, _ in atrasadas)
        detalhe = f" — dívida de {brl(divida_em_atraso(processo, hoje))} com a contratada" if com_valores else ""
        lista.append(Recomendacao("atraso", "r-orange", format_html(
            "<b>{} pagamento(s) em atraso</b> ({}){}.", len(atrasadas), meses, detalhe)))

    acrescimos = perc_acrescimos(processo)
    if acrescimos >= config.limite_acrescimo:
        lista.append(Recomendacao("acrescimos", "r-blue", format_html(
            "Acréscimos já somam <b>{}</b> do valor inicial — limite de {}% atingido. "
            "Novo acréscimo de valor pode não ser possível.", percentual(acrescimos), config.limite_acrescimo)))

    publicacoes = processo.publicacoes.all()
    publicados = {pub.aditivo_id for pub in publicacoes if pub.aditivo_id}
    sem_publicacao = [a.identificacao for a in processo.aditivos.all() if a.pk not in publicados]
    if sem_publicacao:
        lista.append(Recomendacao("aditivo_sem_publicacao", "r-blue", format_html(
            "Sem publicação no Diário Oficial anexada: <b>{}</b>.", ", ".join(sem_publicacao)), documental=True))
    if not any(pub.referente_a == "contrato" for pub in publicacoes):
        lista.append(Recomendacao("extrato_nao_anexado", "r-blue", format_html(
            "Extrato do contrato no Diário Oficial ainda <b>não anexado</b>."), documental=True))
    return lista


def precisa_atencao(processo, config, hoje):
    """Avisos documentais não colocam o processo na lista de atenção."""
    return any(not r.documental for r in recomendacoes(processo, config, hoje, com_valores=False))


def gestor_sem_conta(processo):
    """Sem gestor com conta ativa, o aviso por e-mail vai para quem cadastrou o processo."""
    gestor = processo.gestor_usuario
    return gestor is None or not gestor.is_active
