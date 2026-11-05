"""Regras de negócio: situação, valores, parcelas e recomendações."""
from datetime import date, timedelta
from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase

from contas.models import Usuario
from contas.tests.auxiliares import criar_usuario
from contratos import formatos, regras
from contratos.models import Configuracao, Pagamento, TermoAditivo

from .test_modelos import criar_processo

HOJE = date(2026, 11, 5)


class FormatosTests(SimpleTestCase):
    def test_dinheiro(self):
        self.assertEqual(formatos.brl(D("1234.56")), "R$ 1.234,56")
        self.assertEqual(formatos.brl(D("2000000")), "R$ 2.000.000,00")
        self.assertEqual(formatos.brl(D("0")), "R$ 0,00")
        self.assertEqual(formatos.brl(D("-10.5")), "-R$ 10,50")
        self.assertEqual(formatos.brl(None), "—")

    def test_arredondamento_de_centavo_e_comercial(self):
        self.assertEqual(formatos.brl(D("0.125")), "R$ 0,13")

    def test_percentual(self):
        self.assertEqual(formatos.percentual(D("37.5")), "37,5%")
        self.assertEqual(formatos.percentual(D("100")), "100%")
        self.assertEqual(formatos.percentual(D("91.666")), "91,7%")
        self.assertEqual(formatos.percentual(D("0")), "0%")

    def test_largura_css_usa_ponto_e_limita_a_100(self):
        self.assertEqual(formatos.largura_css(D("37.5")), "37.5")
        self.assertEqual(formatos.largura_css(D("130")), "100.0")


class SituacaoTests(TestCase):
    def setUp(self):
        self.config = Configuracao.obter()

    def _situacao(self, dias):
        processo = criar_processo(data_inicio=date(2020, 1, 1), data_fim=HOJE + timedelta(days=dias))
        return regras.situacao(processo, self.config, HOJE)

    def test_limites_de_cada_faixa(self):
        casos = {-1: "vencido", 0: "critico", 30: "critico", 31: "alerta", 60: "alerta",
                 61: "atencao", 90: "atencao", 91: "regular"}
        for dias, esperado in casos.items():
            with self.subTest(dias=dias):
                self.assertEqual(self._situacao(dias), esperado)

    def test_limites_sao_configuraveis(self):
        self.config.dias_critico, self.config.dias_alerta, self.config.dias_atencao = 10, 20, 40
        self.assertEqual(self._situacao(11), "alerta")
        self.assertEqual(self._situacao(41), "regular")
        self.assertEqual(regras.rotulo_situacao("critico", self.config), "Até 10 dias")

    def test_encerrado_fica_fora_mesmo_vencido(self):
        processo = criar_processo(data_fim=date(2026, 1, 31), situacao="encerrado")
        self.assertEqual(regras.situacao(processo, self.config, HOJE), "encerrado")
        self.assertEqual(regras.recomendacoes(processo, self.config, HOJE), [])
        self.assertFalse(regras.precisa_atencao(processo, self.config, HOJE))

    def test_textos_de_dias(self):
        casos = {date(2026, 11, 5): "vence hoje", date(2026, 11, 6): "vence amanhã", date(2026, 11, 12): "vence em 7 dias",
                 date(2026, 11, 4): "venceu ontem", date(2026, 11, 1): "vencido há 4 dias"}
        for fim, texto in casos.items():
            self.assertEqual(regras.texto_dias(fim, HOJE), texto)


class ValoresTests(TestCase):
    def setUp(self):
        self.processo = criar_processo(valor_inicial=D("2000000.00"), valor_parcela=D("250000.00"), dia_pagamento=5)

    def _pagar(self, mes):
        Pagamento.objects.create(processo=self.processo, mes_referencia=mes, data_vencimento=date(2026, 1, 5),
                                 valor_pago=D("250000.00"), data_pagamento=date(2026, 1, 5))

    def _aditivo(self, tipo, valor):
        TermoAditivo.objects.create(processo=self.processo, identificacao="T", tipo=tipo,
                                    data_assinatura=date(2026, 1, 1), valor_acrescido=D(valor))

    def test_exemplo_dos_dois_milhoes(self):
        self.assertEqual(regras.valor_devedor(self.processo), D("2000000.00"))
        esperado = {"2026-01": "1750000.00", "2026-02": "1500000.00", "2026-03": "1250000.00"}
        for mes, devedor in esperado.items():
            self._pagar(mes)
            self.assertEqual(regras.valor_devedor(self.processo), D(devedor))
        self.assertEqual(regras.perc_pago(self.processo), D("37.5"))
        self.assertEqual(regras.parcelas_equivalentes(regras.valor_devedor(self.processo), D("250000")), 5)

    def test_chega_a_zero_apos_a_ultima_parcela(self):
        for mes in range(1, 9):
            self._pagar(f"2026-{mes:02d}")
        self.assertEqual(regras.valor_devedor(self.processo), D("0.00"))
        self.assertEqual(regras.perc_pago(self.processo), D("100"))

    def test_pago_antes_do_cadastro_entra_no_total(self):
        self.processo.valor_pago_antes = D("500000.00")
        self.assertEqual(regras.total_pago(self.processo), D("500000.00"))
        self.assertEqual(regras.valor_devedor(self.processo), D("1500000.00"))

    def test_total_soma_valor_e_prazo_e_valor_mas_nao_prazo(self):
        self._aditivo("valor", "100.00")
        self._aditivo("prazo_valor", "200.00")
        self._aditivo("prazo", "999.00")
        self.assertEqual(regras.valor_total(self.processo), D("2000300.00"))

    def test_limite_de_acrescimo_so_conta_tipo_valor(self):
        self._aditivo("prazo_valor", "1000000.00")
        self.assertEqual(regras.perc_acrescimos(self.processo), D("0"))
        self._aditivo("valor", "500000.00")
        self.assertEqual(regras.perc_acrescimos(self.processo), D("25"))

    def test_centavos_sem_erro_de_ponto_flutuante(self):
        processo = criar_processo(valor_inicial=D("0.30"), valor_pago_antes=D("0.10"))
        self.assertEqual(regras.valor_devedor(processo), D("0.20"))

    def test_valor_zero_nao_divide_por_zero(self):
        processo = criar_processo(valor_inicial=D("0.00"))
        self.assertEqual(regras.perc_pago(processo), D("0.00"))
        self.assertEqual(regras.perc_acrescimos(processo), D("0.00"))


class ParcelasTests(SimpleTestCase):
    def test_dia_31_usa_o_ultimo_dia_do_mes(self):
        self.assertEqual(regras.vencimento_no_mes(31, 2026, 2), date(2026, 2, 28))
        self.assertEqual(regras.vencimento_no_mes(31, 2026, 4), date(2026, 4, 30))
        self.assertEqual(regras.vencimento_no_mes(31, 2026, 1), date(2026, 1, 31))

    def test_fevereiro_bissexto(self):
        self.assertEqual(regras.vencimento_no_mes(30, 2028, 2), date(2028, 2, 29))
        self.assertEqual(regras.vencimento_no_mes(29, 2027, 2), date(2027, 2, 28))

    def test_vigencia_de_um_ano_com_dia_31(self):
        parcelas = regras.parcelas_na_vigencia(date(2026, 1, 1), date(2026, 12, 31), 31)
        self.assertEqual(len(parcelas), 12)
        self.assertEqual(parcelas[1], ("2026-02", date(2026, 2, 28)))

    def test_so_existem_parcelas_dentro_da_vigencia(self):
        parcelas = regras.parcelas_na_vigencia(date(2026, 1, 15), date(2026, 3, 9), 10)
        self.assertEqual(parcelas, [("2026-02", date(2026, 2, 10))])

    def test_limites_da_vigencia_contam(self):
        parcelas = regras.parcelas_na_vigencia(date(2026, 1, 10), date(2026, 3, 10), 10)
        self.assertEqual([m for m, _ in parcelas], ["2026-01", "2026-02", "2026-03"])

    def test_atravessa_a_virada_do_ano(self):
        parcelas = regras.parcelas_na_vigencia(date(2026, 11, 1), date(2027, 2, 28), 5)
        self.assertEqual([m for m, _ in parcelas], ["2026-11", "2026-12", "2027-01", "2027-02"])

    def test_oito_meses_com_parcela_mensal_sao_oito_parcelas(self):
        parcelas = regras.parcelas_na_vigencia(date(2026, 8, 2), date(2027, 4, 1), 5)
        self.assertEqual(len(parcelas), 8)

    def test_sem_dia_nao_ha_parcelas(self):
        self.assertEqual(regras.parcelas_na_vigencia(date(2026, 1, 1), date(2026, 12, 31), None), [])


class ContagemParcelasTests(TestCase):
    def test_pagamento_fora_da_vigencia_continua_contando(self):
        processo = criar_processo(data_inicio=date(2026, 1, 1), data_fim=date(2026, 3, 31), dia_pagamento=10)
        self.assertEqual(regras.contagem_parcelas(processo), (0, 3))
        Pagamento.objects.create(processo=processo, mes_referencia="2026-02", data_vencimento=date(2026, 2, 10),
                                 valor_pago=D("1.00"), data_pagamento=date(2026, 2, 10))
        self.assertEqual(regras.contagem_parcelas(processo), (1, 3))
        Pagamento.objects.create(processo=processo, mes_referencia="2026-06", data_vencimento=date(2026, 6, 10),
                                 valor_pago=D("1.00"), data_pagamento=date(2026, 6, 10))
        self.assertEqual(regras.contagem_parcelas(processo), (2, 4))


class RecomendacoesTests(TestCase):
    def setUp(self):
        self.config = Configuracao.obter()

    def _codigos(self, processo):
        return [r.codigo for r in regras.recomendacoes(processo, self.config, HOJE) if not r.documental]

    def _fim(self, fim, **campos):
        return criar_processo(data_inicio=date(2020, 1, 1), data_fim=fim, **campos)

    def test_prazo_por_faixa(self):
        self.assertEqual(self._codigos(self._fim(date(2026, 11, 1))), ["vencido"])
        self.assertEqual(self._codigos(self._fim(date(2026, 12, 5))), ["critico"])
        self.assertEqual(self._codigos(self._fim(date(2026, 12, 25))), ["atencao"])  # faixa de alerta
        self.assertEqual(self._codigos(self._fim(date(2027, 2, 3))), ["atencao"])
        self.assertEqual(self._codigos(self._fim(date(2027, 2, 4))), [])

    def test_saldo_a_partir_de_80_por_cento(self):
        fim = date(2030, 1, 1)
        abaixo = self._fim(fim, valor_inicial=D("100.00"), valor_pago_antes=D("79.99"))
        limite = self._fim(fim, valor_inicial=D("100.00"), valor_pago_antes=D("80.00"))
        self.assertEqual(self._codigos(abaixo), [])
        self.assertEqual(self._codigos(limite), ["saldo"])

    def test_cor_do_saldo_muda_em_95_por_cento(self):
        fim = date(2030, 1, 1)
        classe = lambda p: regras.recomendacoes(p, self.config, HOJE)[0].classe
        self.assertEqual(classe(self._fim(fim, valor_inicial=D("100.00"), valor_pago_antes=D("94.99"))), "r-orange")
        self.assertEqual(classe(self._fim(fim, valor_inicial=D("100.00"), valor_pago_antes=D("95.00"))), "r-red")

    def test_acrescimos_no_limite_de_25_por_cento(self):
        processo = self._fim(date(2030, 1, 1), valor_inicial=D("1000.00"))
        TermoAditivo.objects.create(processo=processo, identificacao="1", tipo="valor",
                                    data_assinatura=HOJE, valor_acrescido=D("249.99"))
        self.assertEqual(self._codigos(processo), [])
        TermoAditivo.objects.create(processo=processo, identificacao="2", tipo="valor",
                                    data_assinatura=HOJE, valor_acrescido=D("0.01"))
        self.assertEqual(self._codigos(processo), ["acrescimos"])

    def test_sem_valores_nao_mostra_reais(self):
        processo = self._fim(date(2030, 1, 1), valor_inicial=D("100.00"), valor_pago_antes=D("90.00"))
        com = regras.recomendacoes(processo, self.config, HOJE, com_valores=True)[0].texto
        sem = regras.recomendacoes(processo, self.config, HOJE, com_valores=False)[0].texto
        self.assertIn("R$ 10,00", com)
        self.assertNotIn("R$", sem)

    def test_precisa_atencao(self):
        self.assertTrue(regras.precisa_atencao(self._fim(date(2026, 11, 1)), self.config, HOJE))
        self.assertFalse(regras.precisa_atencao(self._fim(date(2030, 1, 1)), self.config, HOJE))

    def test_gestor_sem_conta(self):
        self.assertTrue(regras.gestor_sem_conta(self._fim(date(2030, 1, 1), gestor_nome="Nome Digitado")))
        gestor = criar_usuario("gestor")
        processo = self._fim(date(2030, 1, 1), gestor_usuario=gestor)
        self.assertFalse(regras.gestor_sem_conta(processo))
        gestor.situacao = Usuario.Situacao.INATIVO
        self.assertTrue(regras.gestor_sem_conta(processo))
