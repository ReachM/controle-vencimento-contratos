"""Validação dos arquivos anexados (Diário Oficial e OB): confere o conteúdo real, não só o nome ou o tipo informado."""
from pathlib import PurePosixPath, PureWindowsPath

from django.core.exceptions import ValidationError

TAMANHO_MAXIMO = 20 * 1024 * 1024  # 20 MB

# tipo: (assinatura no início do arquivo, extensões aceitas)
TIPOS_PERMITIDOS = {
    "application/pdf": (b"%PDF-", {".pdf"}),
    "image/jpeg": (b"\xff\xd8\xff", {".jpg", ".jpeg"}),
    "image/png": (b"\x89PNG\r\n\x1a\n", {".png"}),
}
EXTENSOES_ACEITAS = ".pdf,.jpg,.jpeg,.png"


def nome_seguro(nome):
    """Só o nome do arquivo, sem pastas, para exibir e devolver no download."""
    return PurePosixPath(PureWindowsPath(str(nome)).name).name[:255] or "arquivo"


def identificar_tipo(arquivo):
    """Tipo real pelo conteúdo, ou None se não for PDF, JPG ou PNG."""
    arquivo.seek(0)
    inicio = arquivo.read(16)
    arquivo.seek(0)
    for tipo, (assinatura, _) in TIPOS_PERMITIDOS.items():
        if inicio.startswith(assinatura):
            return tipo
    return None


def validar_arquivo(arquivo):
    """Retorna o tipo real do arquivo ou recusa com uma mensagem para o usuário."""
    if arquivo.size > TAMANHO_MAXIMO:
        raise ValidationError("Arquivo muito grande (máximo de 20 MB).")
    tipo = identificar_tipo(arquivo)
    if tipo is None:
        raise ValidationError("Envie um arquivo PDF, JPG ou PNG válido.")
    extensao = PurePosixPath(nome_seguro(arquivo.name)).suffix.lower()
    if extensao not in TIPOS_PERMITIDOS[tipo][1]:
        raise ValidationError("A extensão do arquivo não corresponde ao seu conteúdo.")
    return tipo
