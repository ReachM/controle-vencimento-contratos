"""Exportação dos contratos, com valores, para CSV e Excel."""
import csv
import html
import io
from datetime import date
from decimal import Decimal

from django.utils.html import strip_tags
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import regras
from .models import Processo

COLUNAS = [
    "Processo SGD", "Contrato", "Objeto", "Contratada", "CNPJ", "Modalidade", "Setor", "Gestor", "Fiscal",
    "Início", "Vencimento", "Dias p/ vencer", "Situação", "Valor inicial", "Aditivos de valor", "Valor total",
    "Total pago", "% pago", "Valor devedor", "Parcela mensal", "Dívida em atraso", "Publicações DOE", "Qtd aditivos",
    "Lembretes pendentes", "Dia do pagamento", "Próximo pagamento", "Servidor responsável", "Cadastrado em",
    "Recomendações",
]
_INICIO_PERIGOSO = ("=", "+", "-", "@", "\t", "\r")


def proteger_texto(texto):
    """Impede que um texto digitado vire fórmula ao abrir a planilha."""
    texto = str(texto or "")
    return "'" + texto if texto.startswith(_INICIO_PERIGOSO) else texto


def linhas(config, hoje):
    """Uma linha por processo não excluído, com os tipos reais: data, Decimal, int ou texto."""
    processos = Processo.objects.select_related("gestor_usuario").prefetch_related(
        "aditivos", "pagamentos", "publicacoes", "lembretes",
    ).order_by("data_fim")
    for p in processos:
        recomendacoes = " | ".join(
            html.unescape(strip_tags(r.texto)) for r in regras.recomendacoes(p, config, hoje)
        )
        yield [
            proteger_texto(p.numero_processo), proteger_texto(p.numero_contrato), proteger_texto(p.objeto),
            proteger_texto(p.contratada), proteger_texto(p.cnpj), p.get_modalidade_display(),
            proteger_texto(p.setor), proteger_texto(p.gestor_exibicao), proteger_texto(p.fiscal),
            p.data_inicio, p.data_fim, regras.dias_para_vencer(p.data_fim, hoje),
            regras.rotulo_situacao(regras.situacao(p, config, hoje), config),
            p.valor_inicial, regras.soma_aditivos_valor(p), regras.valor_total(p), regras.total_pago(p),
            round(regras.perc_pago(p), 2), regras.valor_devedor(p), p.valor_parcela or regras.ZERO,
            regras.divida_em_atraso(p, hoje), len(p.publicacoes.all()), len(p.aditivos.all()),
            sum(not l.concluido for l in p.lembretes.all()), p.dia_pagamento or "",
            regras.proximo_pagamento(p) or "", proteger_texto(p.cadastrado_por_nome),
            regras.timezone.localtime(p.cadastrado_em).date(), proteger_texto(recomendacoes),
        ]


def _texto_csv(valor):
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, Decimal):
        return f"{valor:.2f}".replace(".", ",")
    return valor


def gerar_csv(config, hoje):
    """Separado por ponto e vírgula, com BOM: abre direto no Excel em português."""
    saida = io.StringIO(newline="")
    escritor = csv.writer(saida, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    escritor.writerow(COLUNAS)
    for linha in linhas(config, hoje):
        escritor.writerow([_texto_csv(valor) for valor in linha])
    return ("﻿" + saida.getvalue()).encode("utf-8")


def gerar_excel(config, hoje):
    livro = Workbook()
    aba = livro.active
    aba.title = "Contratos"
    aba.append(COLUNAS)
    for celula in aba[1]:
        celula.font = Font(bold=True)
    for linha in linhas(config, hoje):
        aba.append(linha)
        for celula in aba[aba.max_row]:
            if isinstance(celula.value, Decimal):
                celula.number_format = "#,##0.00"
            elif isinstance(celula.value, date):
                celula.number_format = "dd/mm/yyyy"
    aba.freeze_panes = "A2"
    for indice, coluna in enumerate(COLUNAS, start=1):
        aba.column_dimensions[get_column_letter(indice)].width = max(14, len(coluna) + 2)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()
