"""Dados de exemplo opcionais."""
from decimal import Decimal as D
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contas.tests.auxiliares import criar_usuario
from contratos import regras
from contratos.models import Configuracao, Processo, TermoAditivo


class CarregarExemploTests(TestCase):
    def setUp(self):
        call_command("carregar_exemplo", stdout=StringIO())
        self.hoje = timezone.localdate()

    def test_doze_processos_sendo_um_encerrado(self):
        self.assertEqual(Processo.objects.count(), 12)
        self.assertEqual(Processo.objects.filter(situacao="encerrado").count(), 1)

    def test_contrato_dos_dois_milhoes(self):
        p = Processo.objects.get(numero_contrato="030/2025")
        self.assertEqual(p.valor_inicial, D("2000000.00"))
        self.assertEqual(p.valor_parcela, D("250000.00"))
        pagas, total = regras.contagem_parcelas(p)
        self.assertEqual(total, 8)
        self.assertEqual(regras.valor_devedor(p), D("2000000.00") - pagas * D("250000.00"))

    def test_todo_aditivo_de_prazo_pode_restaurar_a_vigencia(self):
        # No protótipo, parte deles não tinha a data anterior.
        prazo = TermoAditivo.objects.filter(tipo__in=regras.TIPOS_COM_PRAZO)
        self.assertEqual(prazo.count(), 4)
        self.assertFalse(prazo.filter(data_fim_anterior__isnull=True).exists())

    def test_ha_um_pagamento_em_atraso(self):
        p = Processo.objects.get(numero_contrato="044/2024")
        self.assertEqual(len(regras.parcelas_atrasadas(p, self.hoje)), 1)

    def test_recusa_carregar_por_cima_de_dados_existentes(self):
        with self.assertRaises(CommandError):
            call_command("carregar_exemplo", stdout=StringIO())
        self.assertEqual(Processo.objects.count(), 12)

    def test_telas_abrem_com_os_dados_de_exemplo(self):
        self.client.force_login(criar_usuario())
        Configuracao.obter()
        for nome in ("contratos:painel", "contratos:processos", "contratos:lembretes", "contratos:calendario"):
            resposta = self.client.get(reverse(nome))
            self.assertEqual(resposta.status_code, 200)
            self.assertNotContains(resposta, "R$")
        for p in Processo.objects.all():
            self.assertEqual(self.client.get(reverse("contratos:detalhe", args=[p.pk])).status_code, 200)
