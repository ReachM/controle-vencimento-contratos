"""Importação de planilha (Excel ou CSV) para a carga inicial de processos.

É tudo ou nada: se qualquer linha tiver erro, nada é gravado e a pessoa recebe a lista de erros por linha.
"""
import csv
import io
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath

from django.db import transaction
from django.db.models import Q
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from contas.models import Usuario

from . import servicos
from .arquivos import nome_seguro
from .forms import ProcessoForm
from .models import Processo

TAMANHO_MAXIMO = 5 * 1024 * 1024
MAXIMO_LINHAS = 2000

# título da coluna no modelo: (campo do formulário, obrigatória)
COLUNAS = {
    "Processo SGD": ("numero_processo", True),
    "Contrato": ("numero_contrato", True),
    "Objeto": ("objeto", True),
    "Contratada": ("contratada", True),
    "CNPJ": ("cnpj", False),
    "Modalidade": ("modalidade", False),
    "Setor": ("setor", False),
    "Gestor": ("gestor", False),
    "Fiscal": ("fiscal", False),
    "Início": ("data_inicio", True),
    "Vencimento": ("data_fim", True),
    "Valor inicial": ("valor_inicial", True),
    "Parcela mensal": ("valor_parcela", False),
    "Dia do pagamento": ("dia_pagamento", False),
    "Pago antes do cadastro": ("valor_pago_antes", False),
    "Observações": ("observacoes", False),
}
CAMPOS_DINHEIRO = {"valor_inicial", "valor_parcela", "valor_pago_antes"}
CAMPOS_DATA = {"data_inicio", "data_fim"}


class ErroPlanilha(Exception):
    """Problema no arquivo como um todo."""


@dataclass
class Resultado:
    criados: int = 0
    erros: list = field(default_factory=list)


def _normalizar(texto):
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).replace("*", "").strip().casefold()


_CAMPO_POR_TITULO = {_normalizar(titulo): campo for titulo, (campo, _) in COLUNAS.items()}
_MODALIDADES = {_normalizar(rotulo): valor for valor, rotulo in Processo.Modalidade.choices}


def _ler_excel(conteudo):
    try:
        livro = load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
        return [list(linha) for linha in livro.worksheets[0].iter_rows(values_only=True)]
    except Exception as erro:
        raise ErroPlanilha("Não foi possível ler o arquivo Excel. Confira se ele não está corrompido.") from erro


def _ler_csv(conteudo):
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            texto = conteudo.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ErroPlanilha("Não foi possível ler o arquivo CSV.")
    separador = ";" if texto.split("\n", 1)[0].count(";") >= texto.split("\n", 1)[0].count(",") else ","
    return list(csv.reader(io.StringIO(texto), delimiter=separador))


def ler_planilha(arquivo):
    """Retorna [(número da linha, {campo: valor})], ignorando linhas vazias."""
    if arquivo.size > TAMANHO_MAXIMO:
        raise ErroPlanilha("Arquivo muito grande (máximo de 5 MB).")
    extensao = PurePosixPath(nome_seguro(arquivo.name)).suffix.lower()
    if extensao not in (".xlsx", ".csv"):
        raise ErroPlanilha("Envie um arquivo .xlsx ou .csv.")
    conteudo = arquivo.read()
    tabela = _ler_excel(conteudo) if extensao == ".xlsx" else _ler_csv(conteudo)
    if not tabela:
        raise ErroPlanilha("A planilha está vazia.")

    campos = [_CAMPO_POR_TITULO.get(_normalizar(titulo)) for titulo in tabela[0]]
    faltando = [titulo for titulo, (campo, obrigatoria) in COLUNAS.items() if obrigatoria and campo not in campos]
    if faltando:
        raise ErroPlanilha(f"Faltam as colunas: {', '.join(faltando)}. Use o modelo de planilha.")
    if len(tabela) - 1 > MAXIMO_LINHAS:
        raise ErroPlanilha(f"A planilha passa do limite de {MAXIMO_LINHAS} linhas.")

    linhas = []
    for numero, valores in enumerate(tabela[1:], start=2):
        if not any(str(v).strip() for v in valores if v is not None):
            continue
        linhas.append((numero, {c: v for c, v in zip(campos, valores) if c and v not in (None, "")}))
    if not linhas:
        raise ErroPlanilha("A planilha não tem nenhum processo.")
    return linhas


def _dinheiro(valor):
    """Aceita número do Excel, 1234.56, 1.234,56 e R$ 1.234,56."""
    if isinstance(valor, (int, float, Decimal)):
        return f"{Decimal(str(valor)):.2f}"
    texto = str(valor).replace("R$", "").replace(" ", "").strip()
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        return f"{Decimal(texto):.2f}"
    except InvalidOperation:
        return texto  # o formulário aponta o erro


def _texto(valor):
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def _data(valor):
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%Y-%m-%d")
    return _texto(valor)


def _gestor(valor, dados):
    """O texto da coluna Gestor pode ser o usuário ou o nome de alguém com conta ativa."""
    texto = _texto(valor)
    usuario = Usuario.objects.filter(
        Q(login=texto.lower()) | Q(nome__iexact=texto), situacao=Usuario.Situacao.ATIVO,
    ).first()
    if usuario:
        dados["gestor_usuario"] = usuario.pk
    else:
        dados["gestor_nome"] = texto


def _dados_do_formulario(linha):
    dados = {"criar_lembretes": "on", "valor_pago_antes": "0", "modalidade": Processo.Modalidade.PREGAO}
    for campo, valor in linha.items():
        if campo in CAMPOS_DINHEIRO:
            dados[campo] = _dinheiro(valor)
        elif campo in CAMPOS_DATA:
            dados[campo] = _data(valor)
        elif campo == "gestor":
            _gestor(valor, dados)
        elif campo == "modalidade":
            texto = _texto(valor)
            dados[campo] = _MODALIDADES.get(_normalizar(texto), texto)
        else:
            dados[campo] = _texto(valor)
    return dados


def importar(request, arquivo):
    resultado = Resultado()
    try:
        linhas = ler_planilha(arquivo)
    except ErroPlanilha as erro:
        resultado.erros.append(str(erro))
        return resultado

    formularios = []
    vistos = {}
    for numero, linha in linhas:
        form = ProcessoForm(_dados_do_formulario(linha), usuario=request.user)
        valido = form.is_valid()
        if not valido:
            for campo, mensagens in form.errors.items():
                rotulo = form.fields[campo].label if campo in form.fields else "Linha"
                for mensagem in mensagens:
                    resultado.erros.append(f"Linha {numero} — {rotulo}: {mensagem}")
        numero_processo = form.data.get("numero_processo", "").casefold()
        if numero_processo and numero_processo in vistos:
            resultado.erros.append(
                f"Linha {numero} — número do processo repetido na planilha (já está na linha {vistos[numero_processo]})."
            )
        vistos.setdefault(numero_processo, numero)
        formularios.append(form)

    if resultado.erros:
        return resultado
    with transaction.atomic():
        for form in formularios:
            servicos.criar_processo(request, form)
    resultado.criados = len(formularios)
    return resultado


def gerar_modelo():
    livro = Workbook()
    aba = livro.active
    aba.title = "Processos"
    aba.append([f"{titulo} *" if obrigatoria else titulo for titulo, (_, obrigatoria) in COLUNAS.items()])
    for celula in aba[1]:
        celula.font = Font(bold=True)
        aba.column_dimensions[celula.column_letter].width = max(14, len(str(celula.value)) + 2)
    instrucoes = livro.create_sheet("Instruções")
    for linha in (
        ["Preencha a aba Processos, uma linha por processo. Colunas com * são obrigatórias."],
        ["Datas: dd/mm/aaaa. Valores: 1.234,56 ou número do Excel."],
        ["Modalidade: " + ", ".join(rotulo for _, rotulo in Processo.Modalidade.choices) + ". Vazio = Pregão Eletrônico."],
        ["Gestor: usuário ou nome de quem tem conta no sistema; caso contrário, fica como nome sem conta vinculada."],
        ["Se alguma linha tiver erro, nada é importado: o sistema lista os erros para você corrigir e enviar de novo."],
        ["Os lembretes automáticos são criados para cada processo importado."],
    ):
        instrucoes.append(linha)
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()
