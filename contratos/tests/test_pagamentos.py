"""Parcelas, pagamentos, extrato, dívida em atraso e projeção."""
from datetime import date, datetime, timedelta, timezone as tz
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import regras
from contratos.models import Configuracao, Pagamento, Processo

from .test_modelos import criar_processo
from .test_telas import vence_em

HOJE = date(2026, 11, 5)


def contrato(cadastro=date(2026, 8, 1), **campos):
    """Contrato de R$ 2.000.000,00 com 8 parcelas de R$ 250.000,00 no dia 5."""
    padrao = dict(data_inicio=date(2026, 8, 2), data_fim=date(2027, 4, 1), valor_inicial=D("2000000.00"),
                  valor_parcela=D("250000.00"), dia_pagamento=5)
    processo = criar_processo(**{**padrao, **campos})
    Processo.objects.filter(pk=processo.pk).update(
        cadastrado_em=datetime(cadastro.year, cadastro.month, cadastro.day, 15, tzinfo=tz.utc))
    return Processo.objects.get(pk=processo.pk)


def pagar(processo, mes, valor="250000.00"):
    ano, numero = (int(x) for x in mes.split("-"))
    vencimento = regras.vencimento_no_mes(processo.dia_pagamento or 1, ano, numero)
    return Pagamento.objects.create(processo=processo, mes_referencia=mes, data_vencimento=vencimento,
                                    valor_pago=D(valor), data_pagamento=vencimento)


class ExtratoTests(TestCase):
    def test_exemplo_completo_dos_dois_milhoes(self):
        p = contrato()
        pagar(p, "2026-08"), pagar(p, "2026-09"), pagar(p, "2026-10")
        extrato = regras.extrato(p, HOJE)
        self.assertEqual((extrato.total, extrato.pagas), (8, 3))
        self.assertEqual([x.saldo for x in extrato.linhas], [D(v) for v in (
            "1750000", "1500000", "1250000", "1000000", "750000", "500000", "250000", "0")])
        self.assertEqual(regras.valor_devedor(p), D("1250000.00"))

    def test_situacoes_de_cada_parcela(self):
        p = contrato()
        pagar(p, "2026-08")
        linhas = regras.extrato(p, date(2026, 10, 5)).linhas
        self.assertEqual([x.situacao for x in linhas[:4]], ["paga", "atrasada", "vence_hoje", "prevista"])
        self.assertEqual(linhas[1].dias_atraso, 30)

    def test_previsto_nao_passa_do_devedor(self):
        p = contrato(valor_inicial=D("300000.00"))
        linhas = regras.extrato(p, date(2026, 8, 1)).linhas
        self.assertEqual(linhas[0].previsto, D("250000.00"))
        self.assertEqual(linhas[1].previsto, D("50000.00"))
        self.assertEqual(linhas[2].previsto, D("0.00"))
        self.assertLess(linhas[2].saldo, 0)

    def test_valor_pago_antes_entra_na_primeira_linha(self):
        p = contrato(valor_pago_antes=D("500000.00"))
        self.assertEqual(regras.extrato(p, HOJE).linhas[0].saldo, D("1250000"))

    def test_parcela_anterior_ao_cadastro_nao_desconta_duas_vezes(self):
        # 8 parcelas; o processo entrou no sistema depois de 3 pagas, informadas como "pago antes".
        p = contrato(cadastro=date(2026, 10, 20), valor_pago_antes=D("750000.00"))
        linhas = regras.extrato(p, HOJE).linhas
        self.assertEqual([x.situacao for x in linhas[:3]], ["antes_do_cadastro"] * 3)
        self.assertEqual(linhas[2].saldo, D("1250000"))
        self.assertEqual(linhas[-1].saldo, D("0"))

    def test_pagamento_fora_da_vigencia_continua_no_extrato(self):
        p = contrato()
        Pagamento.objects.create(processo=p, mes_referencia="2027-09", data_vencimento=date(2027, 9, 5),
                                 valor_pago=D("100.00"), data_pagamento=date(2027, 9, 5))
        extrato = regras.extrato(p, HOJE)
        self.assertEqual(extrato.total, 9)
        self.assertEqual(extrato.linhas[-1].mes, "2027-09")

    def test_dia_31_em_meses_curtos(self):
        p = contrato(data_inicio=date(2026, 1, 1), data_fim=date(2026, 3, 31), dia_pagamento=31, cadastro=date(2026, 1, 1))
        self.assertEqual([x.vencimento for x in regras.extrato(p, HOJE).linhas],
                         [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)])

    def test_encerrado_nao_marca_atraso(self):
        p = contrato(situacao="encerrado")
        self.assertEqual(regras.extrato(p, HOJE).linhas[0].situacao, "nao_paga")
        self.assertEqual(regras.parcelas_atrasadas(p, HOJE), [])


class AtrasoTests(TestCase):
    def test_divida_e_atrasadas_vezes_parcela(self):
        p = contrato()
        pagar(p, "2026-08")
        self.assertEqual([m for m, _ in regras.parcelas_atrasadas(p, HOJE)], ["2026-09", "2026-10"])
        self.assertEqual(regras.divida_em_atraso(p, HOJE), D("500000.00"))

    def test_vence_hoje_nao_e_atraso(self):
        p = contrato()
        self.assertNotIn("2026-11", [m for m, _ in regras.parcelas_atrasadas(p, HOJE)])

    def test_nao_acusa_atraso_antes_do_cadastro(self):
        p = contrato(cadastro=date(2026, 10, 20))
        self.assertEqual(regras.parcelas_atrasadas(p, date(2026, 11, 6)), [("2026-11", date(2026, 11, 5))])

    def test_parcela_no_dia_do_cadastro_conta(self):
        p = contrato(cadastro=date(2026, 10, 5))
        self.assertEqual([m for m, _ in regras.parcelas_atrasadas(p, date(2026, 10, 6))], ["2026-10"])

    def test_atraso_antigo_nao_some_com_o_tempo(self):
        # O protótipo só olhava os últimos 3 meses.
        p = contrato(data_inicio=date(2025, 1, 2), data_fim=date(2027, 1, 1), cadastro=date(2025, 1, 2))
        self.assertEqual(len(regras.parcelas_atrasadas(p, HOJE)), 22)

    def test_sem_dia_ou_parcela(self):
        p = contrato(dia_pagamento=None)
        self.assertEqual(regras.parcelas_atrasadas(p, HOJE), [])
        p2 = contrato(valor_parcela=None)
        self.assertEqual(regras.divida_em_atraso(p2, HOJE), D("0.00"))


class ProjecaoTests(TestCase):
    def test_devedor_cobre_exatamente(self):
        self.assertEqual(regras.projecao(contrato()).falta, D("0.00"))

    def test_nao_cobre(self):
        p = contrato(valor_inicial=D("1500000.00"))
        calculo = regras.projecao(p)
        self.assertEqual(calculo.parcelas, 8)
        self.assertEqual(calculo.necessario, D("2000000.00"))
        self.assertEqual(calculo.falta, D("500000.00"))

    def test_diferenca_menor_que_1_por_cento_e_ignorada(self):
        p = contrato(valor_inicial=D("1997500.01"))  # falta 2.499,99; 1% da parcela = 2.500,00
        self.assertEqual(regras.projecao(p).falta, D("0.00"))

    def test_diferenca_de_exatamente_1_por_cento_avisa(self):
        p = contrato(valor_inicial=D("1997500.00"))
        self.assertEqual(regras.projecao(p).falta, D("2500.00"))

    def test_pagamentos_entram_na_conta(self):
        p = contrato(valor_inicial=D("1500000.00"))
        pagar(p, "2026-08")
        calculo = regras.projecao(p)
        self.assertEqual(calculo.parcelas, 7)
        self.assertEqual(calculo.falta, D("500000.00"))

    def test_sem_parcela_nao_avisa(self):
        self.assertEqual(regras.projecao(contrato(valor_parcela=None)).falta, D("0.00"))


class RecomendacoesPagamentoTests(TestCase):
    def setUp(self):
        self.config = Configuracao.obter()

    def _por_codigo(self, p, **opcoes):
        return {r.codigo: r for r in regras.recomendacoes(p, self.config, HOJE, **opcoes)}

    def test_projecao_com_e_sem_valores(self):
        p = contrato(valor_inicial=D("1500000.00"))
        self.assertIn("R$ 500.000,00", self._por_codigo(p)["projecao"].texto)
        sem = self._por_codigo(p, com_valores=False)["projecao"].texto
        self.assertIn("não cobre", sem)
        self.assertNotIn("R$", sem)

    def test_atraso_com_e_sem_valores(self):
        p = contrato()
        self.assertIn("R$ 750.000,00", self._por_codigo(p)["atraso"].texto)
        self.assertIn("ago/2026, set/2026, out/2026", self._por_codigo(p)["atraso"].texto)
        self.assertNotIn("R$", self._por_codigo(p, com_valores=False)["atraso"].texto)

    def test_vencido_nao_mostra_projecao(self):
        p = contrato(valor_inicial=D("100.00"), data_inicio=date(2026, 1, 1), data_fim=date(2026, 11, 1),
                     cadastro=date(2026, 1, 1))
        self.assertNotIn("projecao", self._por_codigo(p))

    def test_atraso_e_projecao_colocam_em_atencao(self):
        self.assertTrue(regras.precisa_atencao(contrato(), self.config, HOJE))


class TelaPagamentoTests(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.outro = criar_usuario("outro")
        hoje = timezone.localdate()
        self.hoje = hoje
        self.processo = criar_processo(
            data_inicio=hoje, data_fim=regras.somar_meses(hoje, 8), valor_inicial=D("2000000.00"),
            valor_parcela=D("250000.00"), dia_pagamento=28, gestor_usuario=self.gestor,
        )
        self.mes = regras.parcelas_na_vigencia(self.processo.data_inicio, self.processo.data_fim, 28)[0][0]
        self.url = reverse("contratos:registrar_pagamento", args=[self.processo.pk, self.mes])
        self.client.force_login(self.gestor)

    def dados(self, **extras):
        return {"valor_pago": "250000.00", "data_pagamento": self.hoje.isoformat(), "documento": "OB 123", **extras}

    def test_formulario_sugere_a_parcela_e_mostra_antes_e_depois(self):
        tela = self.client.get(self.url)
        self.assertContains(tela, 'value="250000.00"')
        self.assertContains(tela, "R$ 2.000.000,00")
        self.assertContains(tela, "R$ 1.750.000,00")

    def test_sugere_o_devedor_quando_menor_que_a_parcela(self):
        Processo.objects.filter(pk=self.processo.pk).update(valor_pago_antes=D("1900000.00"))
        self.assertContains(self.client.get(self.url), 'value="100000.00"')

    def test_registrar_subtrai_e_grava_responsavel(self):
        resposta = self.client.post(self.url, self.dados())
        self.assertRedirects(resposta, reverse("contratos:detalhe", args=[self.processo.pk]))
        pagamento = Pagamento.objects.get()
        self.assertEqual(pagamento.registrado_por_nome, self.gestor.nome)
        self.assertEqual(pagamento.mes_referencia, self.mes)
        self.assertEqual(pagamento.documento, "OB 123")
        self.assertEqual(regras.valor_devedor(Processo.objects.get(pk=self.processo.pk)), D("1750000.00"))

    def test_responsavel_nao_pode_ser_forjado(self):
        self.client.post(self.url, self.dados(registrado_por_nome="Falso", mes_referencia="2000-01"))
        pagamento = Pagamento.objects.get()
        self.assertEqual(pagamento.registrado_por_nome, self.gestor.nome)
        self.assertEqual(pagamento.mes_referencia, self.mes)

    def test_excesso_pede_confirmacao(self):
        self.assertContains(self.client.post(self.url, self.dados(valor_pago="2000000.01")), "maior que o valor devedor")
        self.assertFalse(Pagamento.objects.exists())
        self.client.post(self.url, self.dados(valor_pago="2000000.01", confirmar_excesso="on"))
        self.assertEqual(regras.valor_devedor(Processo.objects.get(pk=self.processo.pk)), D("-0.01"))

    def test_valor_invalido(self):
        for valor in ("0", "-1", "", "abc"):
            with self.subTest(valor=valor):
                self.assertEqual(self.client.post(self.url, self.dados(valor_pago=valor)).status_code, 200)
        self.assertFalse(Pagamento.objects.exists())

    def test_mes_fora_da_vigencia_ou_invalido_da_404(self):
        for mes in ("2000-01", "abc", "2026-13"):
            url = reverse("contratos:registrar_pagamento", args=[self.processo.pk, mes])
            self.assertEqual(self.client.get(url).status_code, 404, mes)

    def test_nao_registra_a_mesma_parcela_duas_vezes(self):
        self.client.post(self.url, self.dados())
        resposta = self.client.post(self.url, self.dados(), follow=True)
        self.assertContains(resposta, "já foi registrada")
        self.assertEqual(Pagamento.objects.count(), 1)

    def test_desfazer_volta_para_o_devedor(self):
        self.client.post(self.url, self.dados())
        pagamento = Pagamento.objects.get()
        self.client.post(reverse("contratos:desfazer_pagamento", args=[pagamento.pk]))
        self.assertFalse(Pagamento.objects.exists())
        self.assertEqual(regras.valor_devedor(Processo.objects.get(pk=self.processo.pk)), D("2000000.00"))
        registro = LogAuditoria.objects.get(acao="pagamento_desfeito")
        self.assertEqual(registro.antes["valor_pago"], "250000.00")

    def test_permissoes(self):
        self.client.post(self.url, self.dados())
        pagamento = Pagamento.objects.get()
        self.client.force_login(self.outro)
        desfazer = reverse("contratos:desfazer_pagamento", args=[pagamento.pk])
        outra = reverse("contratos:registrar_pagamento", args=[self.processo.pk, "2099-01"])
        self.assertEqual(self.client.post(desfazer).status_code, 403)
        self.assertEqual(self.client.post(outra, self.dados()).status_code, 403)
        self.assertEqual(self.client.get(reverse("contratos:valor_antes", args=[self.processo.pk])).status_code, 403)
        self.assertTrue(Pagamento.objects.exists())
        tela = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        self.assertNotContains(tela, "✔ Registrar")
        self.assertNotContains(tela, "Desfazer")
        self.assertEqual(self.client.get(desfazer).status_code, 405)

    def test_valor_pago_antes_pela_janela_propria(self):
        url = reverse("contratos:valor_antes", args=[self.processo.pk])
        self.client.post(url, {"valor_pago_antes": "500000.00"})
        processo = Processo.objects.get(pk=self.processo.pk)
        self.assertEqual(processo.valor_pago_antes, D("500000.00"))
        self.assertEqual(LogAuditoria.objects.get(acao="edicao").depois, {"valor_pago_antes": "500000.00"})

    def test_extrato_e_historico_na_descricao(self):
        self.client.post(self.url, self.dados())
        tela = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        self.assertContains(tela, "Valor total do contrato")
        self.assertContains(tela, "− R$ 250.000,00")
        self.assertContains(tela, "R$ 1.750.000,00")
        self.assertContains(tela, "de 8")
        self.assertContains(tela, "OB 123")
        self.assertContains(tela, "registrado")

    def test_sem_dia_pede_para_informar(self):
        processo = vence_em(200, cadastrado_por=self.gestor)
        tela = self.client.get(reverse("contratos:detalhe", args=[processo.pk]))
        self.assertContains(tela, "Informe o dia do pagamento para gerar as parcelas")
        self.assertContains(tela, "Informar parcela e dia do pagamento")


class PainelPagamentosTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)
        self.hoje = timezone.localdate()

    def _vencendo_em(self, dias, **campos):
        alvo = self.hoje + timedelta(days=dias)
        processo = vence_em(300, dia_pagamento=alvo.day, valor_parcela=D("100.00"), **campos)
        cadastro = self.hoje - timedelta(days=60)
        Processo.objects.filter(pk=processo.pk).update(
            cadastrado_em=datetime(cadastro.year, cadastro.month, cadastro.day, 15, tzinfo=tz.utc))
        return processo

    def test_lista_atrasados_e_proximos_sem_valores(self):
        self._vencendo_em(3, numero_contrato="PROXIMO")
        resposta = self.client.get(reverse("contratos:painel"))
        numeros = [x["processo"].numero_contrato for x in resposta.context["pagamentos"]]
        self.assertIn("PROXIMO", numeros)
        self.assertContains(resposta, "Pagamentos a confirmar")
        self.assertNotContains(resposta, "R$")

    def test_lista_de_processos_mostra_atraso_sem_valores(self):
        self._vencendo_em(-3, numero_processo="ATRASADO")
        resposta = self.client.get(reverse("contratos:processos"), {"q": "ATRASADO"})
        self.assertContains(resposta, "parcela(s) em atraso")
        self.assertContains(resposta, "atrasado")
        self.assertNotContains(resposta, "R$")

    def test_antecedencia_configurada(self):
        self._vencendo_em(4, numero_contrato="QUATRO")
        Configuracao.objects.update_or_create(pk=1, defaults={"antecedencia_pagamento": 1})
        itens = self.client.get(reverse("contratos:painel")).context["pagamentos"]
        # A parcela do mês anterior continua na lista por estar atrasada; a futura, além do limite, não.
        self.assertTrue(all(x["vencimento"] <= self.hoje + timedelta(days=1) for x in itens))

    def test_encerrado_fica_fora(self):
        self._vencendo_em(-1, situacao="encerrado")
        self.assertEqual(self.client.get(reverse("contratos:painel")).context["pagamentos"], [])

    def test_botao_pago_so_para_quem_edita(self):
        self._vencendo_em(1)
        self.assertNotContains(self.client.get(reverse("contratos:painel")), "✔ Pago")
        Processo.objects.update(cadastrado_por=self.usuario)
        self.assertContains(self.client.get(reverse("contratos:painel")), "✔ Pago")
