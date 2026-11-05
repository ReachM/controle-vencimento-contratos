"""Formatação em português do Brasil: dinheiro, porcentagem e datas."""
from decimal import ROUND_HALF_UP, Decimal

MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def brl(valor):
    """Formato R$ 1.234,56."""
    if valor is None:
        return "—"
    centavos = Decimal(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    numero = f"{abs(centavos):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-R$ {numero}" if centavos < 0 else f"R$ {numero}"


def percentual(valor):
    """Até uma casa decimal: 37,5% e 100%."""
    arredondado = Decimal(valor).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    texto = f"{arredondado:f}".rstrip("0").rstrip(".") if arredondado % 1 else f"{int(arredondado)}"
    return f"{texto.replace('.', ',')}%"


def data_br(data):
    return data.strftime("%d/%m/%Y") if data else "—"


def largura_css(valor):
    """Porcentagem entre 0 e 100, com ponto decimal, para uso em CSS."""
    return f"{min(Decimal(100), max(Decimal(0), Decimal(valor))):.1f}"


def mes_referencia(texto):
    """De "2026-11" para "nov/2026"."""
    ano, mes = str(texto).split("-")
    return f"{MESES[int(mes) - 1]}/{ano}"
