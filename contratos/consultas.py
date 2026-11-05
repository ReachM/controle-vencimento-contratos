"""Leituras para as telas: lista de processos, filtros e dados do Painel."""
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from . import regras
from .formatos import MESES, largura_css, mes_referencia, percentual
from .models import Lembrete, Processo

MESES_LONGOS = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro",
                "Outubro", "Novembro", "Dezembro"]
FILTROS_LEMBRETE = {"pendentes": "Pendentes", "atrasados": "Atrasados", "concluidos": "Concluídos", "todos": "Todos"}
LIMITE_EVENTOS_DIA = 3
ORDENS = {
    "venc": "Ordenar: vencimento",
    "pago": "Ordenar: % pago",
    "proc": "Ordenar: nº processo",
    "valor": "Ordenar: valor",
}


@dataclass
class Resumo:
    """Um processo com os números calculados. Nenhum atributo aqui é valor em R$."""

    processo: Processo
    situacao: str
    rotulo: str
    texto_dias: str
    perc_pago: Decimal
    perc_texto: str
    largura: str
    classe_barra: str
    pagas: int
    parcelas: int
    pode_editar: bool
    atencao: bool
    gestor_sem_conta: bool
    atrasadas: int
    proximo: date | None
    proximo_atrasado: bool


def _base():
    return (
        Processo.objects.select_related("gestor_usuario", "cadastrado_por")
        .prefetch_related("aditivos", "pagamentos", "editores", "publicacoes")
    )


def classe_barra(perc, config):
    if perc >= regras.PERC_BARRA_VERMELHA:
        return "bad"
    return "warn" if perc >= config.perc_saldo_baixo else ""


def resumir(processo, config, hoje, usuario):
    codigo = regras.situacao(processo, config, hoje)
    pago = regras.perc_pago(processo)
    pagas, parcelas = regras.contagem_parcelas(processo)
    proximo = regras.proximo_pagamento(processo)
    return Resumo(
        processo=processo,
        situacao=codigo,
        rotulo=regras.rotulo_situacao(codigo, config),
        texto_dias=regras.texto_dias(processo.data_fim, hoje),
        perc_pago=pago,
        perc_texto=percentual(pago),
        largura=largura_css(pago),
        classe_barra=classe_barra(pago, config),
        pagas=pagas,
        parcelas=parcelas,
        pode_editar=processo.pode_editar(usuario),
        atencao=regras.precisa_atencao(processo, config, hoje),
        gestor_sem_conta=regras.gestor_sem_conta(processo),
        atrasadas=len(regras.parcelas_atrasadas(processo, hoje)),
        proximo=proximo,
        proximo_atrasado=bool(proximo and proximo < hoje),
    )


def resumos(config, hoje, usuario):
    return [resumir(p, config, hoje, usuario) for p in _base()]


def opcoes_filtro(config):
    return [
        ("todos", "Todos os ativos"),
        ("atencao_geral", "Precisam de atenção"),
        ("vencido", "Vencidos"),
        ("critico", f"Até {config.dias_critico} dias"),
        ("alerta_atencao", f"{config.dias_critico + 1} a {config.dias_atencao} dias"),
        ("regular", "Regulares"),
        ("saldo", "Saldo baixo"),
        ("sem_gestor", "Gestor sem conta vinculada"),
        ("encerrado", "Encerrados"),
        ("tudo", "Todos (inclui encerrados)"),
    ]


def _sem_acento(texto):
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


def _texto_busca(p):
    return _sem_acento(" ".join(str(v) for v in (
        p.numero_processo, p.numero_contrato, p.objeto, p.contratada, p.cnpj, p.gestor_exibicao,
        p.fiscal, p.setor, p.cadastrado_por_nome,
    )))


def _passa_no_filtro(r, filtro, config):
    ativo = r.situacao != regras.ENCERRADO
    regras_filtro = {
        "todos": ativo,
        "atencao_geral": r.atencao,
        "alerta_atencao": r.situacao in (regras.ALERTA, regras.ATENCAO),
        "saldo": ativo and r.perc_pago >= config.perc_saldo_baixo,
        "sem_gestor": ativo and r.gestor_sem_conta,
        "tudo": True,
    }
    return regras_filtro.get(filtro, r.situacao == filtro)


def filtrar(lista, config, busca="", filtro="todos", ordem="venc"):
    termos = _sem_acento(busca).split()
    filtrados = [
        r for r in lista
        if _passa_no_filtro(r, filtro, config) and all(t in _texto_busca(r.processo) for t in termos)
    ]
    chaves = {
        "pago": lambda r: -r.perc_pago,
        "proc": lambda r: r.processo.numero_processo,
        "valor": lambda r: -regras.valor_total(r.processo),
    }
    return sorted(filtrados, key=chaves.get(ordem, lambda r: r.processo.data_fim))


def grafico_vencimentos(ativos, hoje):
    """Quantidade de contratos ativos que vencem em cada um dos próximos 12 meses. Sem valores em R$."""
    colunas = []
    ano, mes = hoje.year, hoje.month
    for indice in range(12):
        do_mes = [r.processo for r in ativos if (r.processo.data_fim.year, r.processo.data_fim.month) == (ano, mes)]
        colunas.append({
            "rotulo": f"{MESES[mes - 1]}/{str(ano)[2:]}",
            "mes": MESES[mes - 1],
            "ano": str(ano)[2:],
            "quantidade": len(do_mes),
            "contratos": ", ".join(p.numero_contrato for p in do_mes),
            "classe": "now" if indice == 0 else "hot" if indice < 3 else "",
        })
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    maior = max(1, *(c["quantidade"] for c in colunas))
    for coluna in colunas:
        coluna["altura"] = f"{coluna['quantidade'] / maior * 100:.1f}"
    return colunas


def lembretes_visiveis():
    """Lembretes que contam nos alertas: processo não excluído e não encerrado."""
    return Lembrete.objects.filter(processo__excluido_em__isnull=True, processo__situacao="ativo")


@dataclass
class ItemLembrete:
    lembrete: Lembrete
    dia: str
    mes: str
    quando: str
    classe: str
    pode_editar: bool

    @property
    def processo(self):
        return self.lembrete.processo


def item_lembrete(lembrete, hoje, usuario):
    pendente = not lembrete.concluido
    classe = ""
    if pendente and lembrete.data < hoje:
        classe = "late"
    elif pendente and lembrete.data == hoje:
        classe = "today"
    return ItemLembrete(
        lembrete=lembrete,
        dia=f"{lembrete.data.day:02d}",
        mes=MESES[lembrete.data.month - 1],
        quando=regras.quando_lembrete(lembrete.data, lembrete.concluido, hoje),
        classe=classe,
        pode_editar=lembrete.processo.pode_editar(usuario),
    )


def _com_processo(consulta):
    return consulta.select_related("processo").prefetch_related("processo__editores")


def dados_lembretes(filtro, hoje, usuario):
    """Lista da aba Lembretes e a contagem de cada filtro."""
    todos = lembretes_visiveis()
    consultas_filtro = {
        "pendentes": todos.filter(concluido=False),
        "atrasados": todos.filter(concluido=False, data__lt=hoje),
        "concluidos": todos.filter(concluido=True).order_by("-data", "-pk"),
        "todos": todos,
    }
    filtro = filtro if filtro in consultas_filtro else "pendentes"
    return {
        "filtro": filtro,
        "abas": [
            {"valor": valor, "rotulo": rotulo, "quantidade": consultas_filtro[valor].count()}
            for valor, rotulo in FILTROS_LEMBRETE.items()
        ],
        "itens": [item_lembrete(l, hoje, usuario) for l in _com_processo(consultas_filtro[filtro])],
    }


def lembretes_do_processo(processo, hoje, usuario):
    """Pendentes primeiro, por data. Vale também para contrato encerrado."""
    ordenados = sorted(processo.lembretes.all(), key=lambda l: (l.concluido, l.data, l.pk))
    for lembrete in ordenados:
        lembrete.processo = processo
    return [item_lembrete(l, hoje, usuario) for l in ordenados]


def _mes_valido(texto, hoje):
    try:
        ano, mes = (int(parte) for parte in str(texto).split("-"))
    except ValueError:
        return hoje.year, hoje.month
    return (ano, mes) if 2000 <= ano <= 2100 and 1 <= mes <= 12 else (hoje.year, hoje.month)


def _vizinho(ano, mes, passo):
    indice = ano * 12 + (mes - 1) + passo
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}"


def dados_calendario(texto_mes, hoje):
    """Grade mensal com vencimentos, parcelas e lembretes dos contratos ativos. Sem valores em R$."""
    ano, mes = _mes_valido(texto_mes, hoje)
    grade = regras.grade_do_mes(ano, mes)
    eventos = {dia: [] for dia in grade}

    ativos = Processo.objects.filter(situacao="ativo").prefetch_related("pagamentos")
    for p in ativos:
        if p.data_fim in eventos:
            eventos[p.data_fim].append({
                "classe": "venc", "processo": p.pk, "texto": f"⏰ {p.numero_contrato} vence",
                "titulo": f"Vencimento: {p.numero_contrato} — {p.objeto}",
            })
        pagos = {pagamento.mes_referencia for pagamento in p.pagamentos.all()}
        for referencia, vencimento in regras.parcelas_na_vigencia(p.data_inicio, p.data_fim, p.dia_pagamento):
            if vencimento in eventos:
                situacao = "confirmado" if referencia in pagos else "previsto"
                eventos[vencimento].append({
                    "classe": "pag done" if referencia in pagos else "pag", "processo": p.pk,
                    "texto": f"💰 Pgto {p.numero_contrato}",
                    "titulo": f"Pagamento {situacao}: contrato {p.numero_contrato} — {p.contratada}",
                })

    periodo = lembretes_visiveis().filter(data__range=(grade[0], grade[-1])).select_related("processo")
    for l in periodo:
        eventos[l.data].append({
            "classe": "lem done" if l.concluido else "lem", "processo": l.processo_id,
            "texto": f"🔔 {l.titulo}", "titulo": f"{l.titulo} ({l.processo.numero_processo})",
        })

    dias = [{
        "numero": dia.day,
        "fora": dia.month != mes,
        "hoje": dia == hoje,
        "eventos": eventos[dia][:LIMITE_EVENTOS_DIA],
        "demais": eventos[dia][LIMITE_EVENTOS_DIA:],
    } for dia in grade]
    return {
        "titulo_mes": f"{MESES_LONGOS[mes - 1]} de {ano}",
        "dias": dias,
        "anterior": _vizinho(ano, mes, -1),
        "proximo": _vizinho(ano, mes, 1),
    }


def pagamentos_a_confirmar(ativos, config, hoje):
    """Parcelas atrasadas e as que vencem dentro da antecedência configurada, por data. Sem valores."""
    limite = hoje + timedelta(days=config.antecedencia_pagamento)
    itens = []
    for r in ativos:
        for mes, vencimento in regras.parcelas_restantes(r.processo):
            if vencimento > limite:
                continue
            classe = "late" if vencimento < hoje else "today" if vencimento == hoje else ""
            itens.append({
                "processo": r.processo, "mes": mes, "rotulo_mes": mes_referencia(mes), "vencimento": vencimento,
                "dia": f"{vencimento.day:02d}", "nome_mes": MESES[vencimento.month - 1], "classe": classe,
                "quando": regras.quando_lembrete(vencimento, False, hoje), "pode_editar": r.pode_editar,
            })
    return sorted(itens, key=lambda item: item["vencimento"])


def dados_painel(config, hoje, usuario):
    ativos = [r for r in resumos(config, hoje, usuario) if r.situacao != regras.ENCERRADO]
    contagem = {regras.VENCIDO: 0, regras.CRITICO: 0, regras.ALERTA: 0, regras.ATENCAO: 0, regras.REGULAR: 0}
    for r in ativos:
        contagem[r.situacao] += 1

    atencao = sorted((r for r in ativos if r.atencao), key=lambda r: r.processo.data_fim)
    pendentes = lembretes_visiveis().filter(concluido=False)
    lembretes_hoje = pendentes.filter(data=hoje).count()
    lembretes_atrasados = pendentes.filter(data__lt=hoje).count()
    pagamentos = pagamentos_a_confirmar(ativos, config, hoje)
    return {
        "total_ativos": len(ativos),
        "vencidos": contagem[regras.VENCIDO],
        "criticos": contagem[regras.CRITICO],
        "intermediarios": contagem[regras.ALERTA] + contagem[regras.ATENCAO],
        "regulares": contagem[regras.REGULAR],
        "saldo_baixo": sum(r.perc_pago >= config.perc_saldo_baixo for r in ativos),
        "sem_gestor": sum(r.gestor_sem_conta for r in ativos),
        "atencao": [
            {"resumo": r, "recomendacoes": regras.recomendacoes(r.processo, config, hoje, com_valores=False)}
            for r in atencao
        ],
        "grafico": grafico_vencimentos(ativos, hoje),
        "pagamentos": pagamentos,
        "pagamentos_hoje": sum(item["vencimento"] == hoje for item in pagamentos),
        "pagamentos_atrasados": sum(item["vencimento"] < hoje for item in pagamentos),
        "lembretes_hoje": lembretes_hoje,
        "lembretes_atrasados": lembretes_atrasados,
        "lembretes_kpi": lembretes_hoje + lembretes_atrasados,
        "proximos_lembretes": [item_lembrete(l, hoje, usuario) for l in _com_processo(pendentes)[:8]],
    }
