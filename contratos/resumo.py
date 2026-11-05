"""E-mail diário de pendências. Nunca inclui valores em R$."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings

from contas.models import Usuario

from . import regras
from .consultas import lembretes_visiveis
from .formatos import data_br, mes_referencia
from .models import Configuracao, Processo


@dataclass
class Resumo:
    vencimentos: list = field(default_factory=list)
    lembretes: list = field(default_factory=list)
    pagamentos: list = field(default_factory=list)
    solicitacoes: int = 0

    def __bool__(self):
        return bool(self.vencimentos or self.lembretes or self.pagamentos or self.solicitacoes)


def _com_email(usuario):
    return usuario if usuario is not None and usuario.is_active and usuario.email else None


def destinatarios(processo, admins):
    """O gestor; sem gestor com conta ativa, quem cadastrou; sem nenhum dos dois, os administradores."""
    responsavel = _com_email(processo.gestor_usuario) or _com_email(processo.cadastrado_por)
    return [responsavel] if responsavel else admins


def montar_resumos(hoje):
    """{usuário: Resumo} só com quem tem alguma pendência."""
    config = Configuracao.obter()
    limite_pagamento = hoje + timedelta(days=config.antecedencia_pagamento)
    admins = list(Usuario.objects.filter(perfil=Usuario.Perfil.ADMIN, situacao=Usuario.Situacao.ATIVO)
                  .exclude(email=""))
    resumos = defaultdict(Resumo)

    processos = Processo.objects.filter(situacao="ativo").select_related("gestor_usuario", "cadastrado_por") \
        .prefetch_related("pagamentos")
    por_processo = {}
    for p in processos:
        alvos = destinatarios(p, admins)
        por_processo[p.pk] = alvos
        codigo = regras.situacao(p, config, hoje)
        if codigo in (regras.VENCIDO, regras.CRITICO):
            texto = f"Contrato {p.numero_contrato} ({p.numero_processo}): {regras.texto_dias(p.data_fim, hoje)}"
            for alvo in alvos:
                resumos[alvo].vencimentos.append(texto)
        for mes, vencimento in regras.parcelas_restantes(p):
            if vencimento <= limite_pagamento:
                quando = regras.quando_lembrete(vencimento, False, hoje)
                texto = f"Contrato {p.numero_contrato}: parcela de {mes_referencia(mes)}, {data_br(vencimento)} ({quando})"
                for alvo in alvos:
                    resumos[alvo].pagamentos.append(texto)

    pendentes = lembretes_visiveis().filter(concluido=False, data__lte=hoje).select_related("processo")
    for lembrete in pendentes:
        quando = regras.quando_lembrete(lembrete.data, False, hoje)
        texto = f"{lembrete.titulo} — processo {lembrete.processo.numero_processo} ({quando})"
        for alvo in por_processo.get(lembrete.processo_id, []):
            resumos[alvo].lembretes.append(texto)

    solicitacoes = Usuario.objects.filter(situacao=Usuario.Situacao.PENDENTE).count()
    if solicitacoes:
        for admin in admins:
            resumos[admin].solicitacoes = solicitacoes
    return {usuario: resumo for usuario, resumo in resumos.items() if resumo}


def _secao(titulo, itens):
    return [titulo, *(f"  - {item}" for item in itens), ""] if itens else []


def corpo_email(usuario, resumo):
    partes = [f"Olá, {usuario.nome}.", "", "Pendências de hoje no Controle de Vencimentos de Contratos:", ""]
    partes += _secao("Contratos vencidos ou com prazo crítico:", resumo.vencimentos)
    partes += _secao("Lembretes para hoje e atrasados:", resumo.lembretes)
    partes += _secao("Pagamentos a confirmar:", resumo.pagamentos)
    if resumo.solicitacoes:
        partes += [f"Solicitações de cadastro aguardando autorização: {resumo.solicitacoes}", ""]
    if settings.URL_SISTEMA:
        partes.append(f"Acesse: {settings.URL_SISTEMA}")
    return "\n".join(partes).rstrip()
