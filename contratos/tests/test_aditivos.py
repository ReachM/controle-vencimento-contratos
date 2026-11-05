"""Termos aditivos: vigência, valores, permissões e auditoria."""
from datetime import date, timedelta
from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import regras
from contratos.models import Lembrete, Processo, TermoAditivo

from .test_telas import vence_em


class SomarMesesTests(SimpleTestCase):
    def test_soma_simples_e_virada_do_ano(self):
        self.assertEqual(regras.somar_meses(date(2026, 11, 5), 12), date(2027, 11, 5))
        self.assertEqual(regras.somar_meses(date(2026, 11, 5), 3), date(2027, 2, 5))

    def test_nao_transborda_para_o_mes_seguinte(self):
        # No protótipo, 31/01 + 1 mês virava 03/03.
        self.assertEqual(regras.somar_meses(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(regras.somar_meses(date(2028, 2, 29), 12), date(2029, 2, 28))

    def test_subtrai_meses(self):
        self.assertEqual(regras.somar_meses(date(2026, 3, 31), -1), date(2026, 2, 28))


class BaseAditivo(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.outro = criar_usuario("outro")
        self.processo = vence_em(100, gestor_usuario=self.gestor)
        self.fim_original = self.processo.data_fim
        self.client.force_login(self.gestor)

    def registrar(self, **campos):
        dados = {
            "identificacao": "1º Termo Aditivo", "tipo": "prazo", "data_assinatura": timezone.localdate().isoformat(),
            "nova_data_fim": (self.fim_original + timedelta(days=365)).isoformat(), "valor_acrescido": "",
            "descricao": "", **campos,
        }
        return self.client.post(reverse("contratos:novo_aditivo", args=[self.processo.pk]), dados)

    def recarregar(self):
        return Processo.objects.get(pk=self.processo.pk)


class RegistrarAditivoTests(BaseAditivo):
    def test_prazo_atualiza_a_vigencia_e_guarda_a_anterior(self):
        self.registrar()
        aditivo = TermoAditivo.objects.get()
        self.assertEqual(aditivo.data_fim_anterior, self.fim_original)
        self.assertEqual(self.recarregar().data_fim, self.fim_original + timedelta(days=365))
        self.assertEqual(aditivo.registrado_por_nome, self.gestor.nome)
        self.assertEqual(self.recarregar().atualizado_por_nome, self.gestor.nome)

    def test_prazo_ignora_valor_informado(self):
        self.registrar(valor_acrescido="500.00")
        self.assertEqual(TermoAditivo.objects.get().valor_acrescido, D("0.00"))
        self.assertEqual(regras.valor_total(self.recarregar()), self.processo.valor_inicial)

    def test_valor_nao_mexe_na_vigencia_e_soma_no_total(self):
        self.registrar(tipo="valor", valor_acrescido="1000.50", nova_data_fim="2040-01-01")
        aditivo = TermoAditivo.objects.get()
        self.assertIsNone(aditivo.nova_data_fim)
        self.assertIsNone(aditivo.data_fim_anterior)
        processo = self.recarregar()
        self.assertEqual(processo.data_fim, self.fim_original)
        self.assertEqual(regras.valor_total(processo), self.processo.valor_inicial + D("1000.50"))
        self.assertEqual(regras.soma_acrescimos(processo), D("1000.50"))

    def test_prazo_e_valor_faz_os_dois_mas_nao_conta_no_limite(self):
        self.registrar(tipo="prazo_valor", valor_acrescido="1000.00")
        processo = self.recarregar()
        self.assertEqual(processo.data_fim, self.fim_original + timedelta(days=365))
        self.assertEqual(regras.valor_total(processo), self.processo.valor_inicial + D("1000.00"))
        self.assertEqual(regras.soma_acrescimos(processo), D("0.00"))

    def test_exigencias_por_tipo(self):
        self.assertContains(self.registrar(nova_data_fim=""), "Informe a nova data de vencimento")
        self.assertContains(self.registrar(tipo="valor", valor_acrescido=""), "Informe o valor acrescido")
        self.assertContains(self.registrar(tipo="valor", valor_acrescido="0"), "Informe o valor acrescido")
        self.assertEqual(self.registrar(tipo="valor", valor_acrescido="-5").status_code, 200)
        self.assertFalse(TermoAditivo.objects.exists())

    def test_data_nao_posterior_pede_confirmacao(self):
        anterior = (self.fim_original - timedelta(days=10)).isoformat()
        self.assertContains(self.registrar(nova_data_fim=anterior), "anterior ou igual ao vencimento atual")
        self.assertFalse(TermoAditivo.objects.exists())
        self.registrar(nova_data_fim=anterior, confirmar_data="on")
        self.assertEqual(self.recarregar().data_fim, self.fim_original - timedelta(days=10))

    def test_data_antes_do_inicio_e_recusada_mesmo_confirmando(self):
        cedo = (self.processo.data_inicio - timedelta(days=1)).isoformat()
        resposta = self.registrar(nova_data_fim=cedo, confirmar_data="on")
        self.assertContains(resposta, "anterior ao início da vigência")
        self.assertEqual(self.recarregar().data_fim, self.fim_original)

    def test_formulario_sugere_numero_e_doze_meses(self):
        url = reverse("contratos:novo_aditivo", args=[self.processo.pk])
        self.assertContains(self.client.get(url), 'value="1º Termo Aditivo"')
        self.assertContains(self.client.get(url), regras.somar_meses(self.fim_original, 12).isoformat())
        self.registrar()
        self.assertContains(self.client.get(url), 'value="2º Termo Aditivo"')

    def test_auditoria_e_historico(self):
        self.registrar(tipo="prazo_valor", valor_acrescido="1000.00")
        registro = LogAuditoria.objects.get(acao="aditivo")
        self.assertEqual(registro.processo_id, self.processo.pk)
        self.assertEqual(registro.antes["data_fim"], self.fim_original.isoformat())
        tela = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        self.assertContains(tela, "1º Termo Aditivo registrado")
        self.assertContains(tela, f"{self.fim_original:%d/%m/%Y} →")
        self.assertContains(tela, "R$ 1.000,00")


class RegerarLembretesTests(BaseAditivo):
    def test_prorrogacao_recria_automaticos_quando_pedido(self):
        Lembrete.objects.create(processo=self.processo, titulo="velho", data=timezone.localdate(), automatico=True)
        self.registrar(regerar_lembretes="on")
        titulos = list(self.processo.lembretes.values_list("titulo", flat=True))
        self.assertNotIn("velho", titulos)
        self.assertEqual(len(titulos), 4)

    def test_sem_marcar_nao_mexe_nos_lembretes(self):
        Lembrete.objects.create(processo=self.processo, titulo="velho", data=timezone.localdate(), automatico=True)
        self.registrar()
        self.assertEqual(list(self.processo.lembretes.values_list("titulo", flat=True)), ["velho"])

    def test_aditivo_so_de_valor_nao_recria(self):
        Lembrete.objects.create(processo=self.processo, titulo="velho", data=timezone.localdate(), automatico=True)
        self.registrar(tipo="valor", valor_acrescido="10.00", regerar_lembretes="on")
        self.assertEqual(list(self.processo.lembretes.values_list("titulo", flat=True)), ["velho"])


class ExcluirAditivoTests(BaseAditivo):
    def excluir(self, aditivo):
        self.client.force_login(self.admin)
        return self.client.post(reverse("contratos:excluir_aditivo", args=[aditivo.pk]), follow=True)

    def test_excluir_restaura_a_data_anterior(self):
        self.registrar()
        resposta = self.excluir(TermoAditivo.objects.get())
        self.assertEqual(self.recarregar().data_fim, self.fim_original)
        self.assertFalse(TermoAditivo.objects.exists())
        self.assertContains(resposta, f"A vigência voltou para {self.fim_original:%d/%m/%Y}")

    def test_so_o_de_prazo_mais_recente_pode_sair(self):
        self.registrar(identificacao="1º")
        segundo_fim = self.fim_original + timedelta(days=700)
        self.registrar(identificacao="2º", nova_data_fim=segundo_fim.isoformat())
        primeiro, segundo = TermoAditivo.objects.order_by("pk")
        resposta = self.excluir(primeiro)
        self.assertContains(resposta, "Exclua primeiro o 2º")
        self.assertEqual(TermoAditivo.objects.count(), 2)
        self.assertEqual(self.recarregar().data_fim, segundo_fim)
        self.excluir(segundo)
        self.assertEqual(self.recarregar().data_fim, primeiro.nova_data_fim)
        self.excluir(primeiro)
        self.assertEqual(self.recarregar().data_fim, self.fim_original)

    def test_aditivo_de_valor_sai_sem_mexer_na_vigencia(self):
        self.registrar(identificacao="1º")
        fim = self.recarregar().data_fim
        self.registrar(identificacao="2º", tipo="valor", valor_acrescido="10.00")
        self.excluir(TermoAditivo.objects.get(tipo="valor"))
        self.assertEqual(self.recarregar().data_fim, fim)
        self.assertEqual(TermoAditivo.objects.count(), 1)

    def test_vencimento_alterado_a_mao_nao_e_sobrescrito(self):
        self.registrar()
        aditivo = TermoAditivo.objects.get()
        manual = self.fim_original + timedelta(days=30)
        Processo.objects.filter(pk=self.processo.pk).update(data_fim=manual)
        self.excluir(aditivo)
        self.assertEqual(self.recarregar().data_fim, manual)

    def test_excluir_atualiza_lembretes_automaticos_pendentes(self):
        self.registrar(regerar_lembretes="on")
        self.excluir(TermoAditivo.objects.get())
        datas = set(self.processo.lembretes.filter(automatico=True).values_list("data", flat=True))
        self.assertIn(self.fim_original - timedelta(days=30), datas)
        self.assertNotIn(self.fim_original + timedelta(days=335), datas)

    def test_excluir_fica_na_auditoria(self):
        self.registrar()
        self.excluir(TermoAditivo.objects.get())
        registro = LogAuditoria.objects.get(acao="aditivo_exclusao")
        self.assertEqual(registro.antes["identificacao"], "1º Termo Aditivo")
        self.assertEqual(registro.depois["data_fim"], self.fim_original.isoformat())


class PermissaoAditivoTests(BaseAditivo):
    def test_sem_permissao_nao_registra(self):
        self.client.force_login(self.outro)
        self.assertEqual(self.registrar().status_code, 403)
        url = reverse("contratos:novo_aditivo", args=[self.processo.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(TermoAditivo.objects.exists())
        self.assertEqual(self.recarregar().data_fim, self.fim_original)

    def test_autorizado_registra(self):
        self.processo.editores.add(self.outro)
        self.client.force_login(self.outro)
        self.assertEqual(self.registrar().status_code, 302)

    def test_excluir_so_administrador(self):
        self.registrar()
        aditivo = TermoAditivo.objects.get()
        url = reverse("contratos:excluir_aditivo", args=[aditivo.pk])
        self.assertEqual(self.client.post(url).status_code, 403)  # nem o gestor
        self.assertNotContains(self.client.get(reverse("contratos:detalhe", args=[self.processo.pk])), url)
        self.assertTrue(TermoAditivo.objects.exists())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_processo_excluido_da_404(self):
        Processo.objects.filter(pk=self.processo.pk).update(excluido_em=timezone.now())
        self.assertEqual(self.registrar().status_code, 404)

    def test_descricao_mostra_o_valor_do_aditivo(self):
        self.registrar(tipo="valor", valor_acrescido="1234.56")
        tela = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        self.assertContains(tela, "R$ 1.234,56")
