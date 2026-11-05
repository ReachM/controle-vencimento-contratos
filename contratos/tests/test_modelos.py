"""Modelo de dados: restrições do banco, exclusão lógica e permissão de edição por processo."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.models import Usuario
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos.models import Configuracao, Pagamento, Processo


def criar_processo(**campos):
    padrao = {
        "numero_processo": "2026/27000/000001", "numero_contrato": "001/2026", "objeto": "Objeto",
        "contratada": "Empresa", "data_inicio": date(2026, 1, 1), "data_fim": date(2026, 12, 31),
        "valor_inicial": Decimal("2000000.00"),
    }
    return Processo.objects.create(**{**padrao, **campos})


class ConfiguracaoTests(TestCase):
    def test_valores_padrao(self):
        c = Configuracao.obter()
        self.assertEqual(
            (c.dias_critico, c.dias_alerta, c.dias_atencao, c.perc_saldo_baixo, c.limite_acrescimo,
             c.dias_lembretes_auto, c.antecedencia_pagamento),
            (30, 60, 90, 80, 25, "120,90,60,30", 5),
        )

    def test_existe_uma_unica_linha(self):
        Configuracao.obter()
        Configuracao(dias_critico=10).save()
        self.assertEqual(Configuracao.objects.count(), 1)
        self.assertEqual(Configuracao.obter().dias_critico, 10)

    def test_prazos_devem_ser_crescentes(self):
        with self.assertRaises(ValidationError):
            Configuracao(dias_critico=60, dias_alerta=60, dias_atencao=90).full_clean()


class ProcessoTests(TestCase):
    def test_dinheiro_e_decimal_exato(self):
        processo = criar_processo(valor_inicial=Decimal("0.10") + Decimal("0.20"))
        processo.refresh_from_db()
        self.assertEqual(processo.valor_inicial, Decimal("0.30"))

    def test_banco_recusa_dia_de_pagamento_invalido(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            criar_processo(dia_pagamento=32)

    def test_banco_recusa_vigencia_invertida(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            criar_processo(data_inicio=date(2026, 2, 1), data_fim=date(2026, 1, 1))

    def test_pagamento_unico_por_mes(self):
        processo = criar_processo()
        dados = dict(processo=processo, mes_referencia="2026-02", data_vencimento=date(2026, 2, 28),
                     valor_pago=Decimal("250000.00"), data_pagamento=date(2026, 2, 28))
        Pagamento.objects.create(**dados)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pagamento.objects.create(**dados)

    def test_exclusao_logica_esconde_mas_mantem(self):
        processo = criar_processo(excluido_em=timezone.now())
        self.assertFalse(Processo.objects.filter(pk=processo.pk).exists())
        self.assertTrue(Processo.com_excluidos.filter(pk=processo.pk).exists())


class PermissaoEdicaoTests(TestCase):
    def setUp(self):
        self.gestor = criar_usuario("gestor")
        self.cadastrador = criar_usuario("cadastrador")
        self.autorizado = criar_usuario("autorizado")
        self.outro = criar_usuario("outro")
        self.admin = criar_admin()
        self.processo = criar_processo(gestor_usuario=self.gestor, cadastrado_por=self.cadastrador)
        self.processo.editores.add(self.autorizado)

    def test_quem_pode_editar(self):
        for usuario in (self.gestor, self.cadastrador, self.autorizado, self.admin):
            self.assertTrue(self.processo.pode_editar(usuario), usuario.login)
        self.assertFalse(self.processo.pode_editar(self.outro))

    def test_quem_pode_gerenciar_editores(self):
        for usuario in (self.gestor, self.cadastrador, self.admin):
            self.assertTrue(self.processo.pode_gerenciar_editores(usuario), usuario.login)
        for usuario in (self.autorizado, self.outro):
            self.assertFalse(self.processo.pode_gerenciar_editores(usuario), usuario.login)

    def test_desativado_perde_a_permissao(self):
        for usuario in (self.gestor, self.autorizado):
            usuario.situacao = Usuario.Situacao.INATIVO
            self.assertFalse(self.processo.pode_editar(usuario), usuario.login)

    def test_gestor_sem_conta_usa_o_nome_digitado(self):
        processo = criar_processo(gestor_nome="Patrícia Gomes")
        self.assertEqual(processo.gestor_exibicao, "Patrícia Gomes")
        self.assertEqual(self.processo.gestor_exibicao, self.gestor.nome)


class AuditoriaImutavelTests(TestCase):
    def test_registro_nao_pode_ser_alterado_nem_excluido(self):
        registro = LogAuditoria.objects.create(acao="teste", entidade="X")
        registro.descricao = "alterado"
        with self.assertRaises(TypeError):
            registro.save()
        with self.assertRaises(TypeError):
            registro.delete()
