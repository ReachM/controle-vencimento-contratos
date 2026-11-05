"""Lembretes automáticos e personalizados, Painel e calendário."""
from datetime import date, timedelta
from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import regras
from contratos.models import Configuracao, Lembrete, Pagamento, Processo

from .test_telas import dados_form, vence_em

HOJE = date(2026, 11, 5)


class RegrasLembreteTests(SimpleTestCase):
    def test_interpreta_os_dias(self):
        self.assertEqual(regras.dias_lembretes("120,90,60,30"), [120, 90, 60, 30])
        self.assertEqual(regras.dias_lembretes("30; 60 90,,0,abc,30"), [90, 60, 30])
        self.assertEqual(regras.dias_lembretes(""), [])

    def test_so_datas_de_hoje_em_diante(self):
        fim = HOJE + timedelta(days=90)
        self.assertEqual(
            regras.lembretes_automaticos(fim, "120,90,60,30", HOJE),
            [(90, HOJE), (60, HOJE + timedelta(days=30)), (30, HOJE + timedelta(days=60))],
        )

    def test_contrato_vencido_nao_gera_lembretes(self):
        self.assertEqual(regras.lembretes_automaticos(HOJE - timedelta(days=1), "120,90,60,30", HOJE), [])

    def test_titulo(self):
        self.assertEqual(regras.titulo_lembrete_automatico(90),
                         "Verificar necessidade de aditivo — faltam 90 dias para o vencimento")

    def test_quando(self):
        casos = {-3: "atrasado 3 dia(s)", 0: "hoje", 1: "amanhã", 7: "em 7 dias"}
        for dias, texto in casos.items():
            self.assertEqual(regras.quando_lembrete(HOJE + timedelta(days=dias), False, HOJE), texto)
        self.assertEqual(regras.quando_lembrete(HOJE - timedelta(days=3), True, HOJE), "concluído")


class GradeCalendarioTests(SimpleTestCase):
    def test_grade_comeca_no_domingo_e_tem_42_dias(self):
        grade = regras.grade_do_mes(2026, 11)  # 01/11/2026 é domingo
        self.assertEqual(grade[0], date(2026, 11, 1))
        self.assertEqual(len(grade), 42)

    def test_mes_que_nao_comeca_no_domingo(self):
        grade = regras.grade_do_mes(2026, 12)  # 01/12/2026 é terça
        self.assertEqual(grade[0], date(2026, 11, 29))
        self.assertEqual(grade[0].weekday(), 6)


class AutomaticosTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def cadastrar(self, **extras):
        self.client.post(reverse("contratos:novo"), dados_form(**extras))
        return Processo.objects.get(numero_processo="2026/27000/000123")

    def test_cadastro_cria_os_quatro_lembretes(self):
        processo = self.cadastrar(criar_lembretes="on")
        lembretes = list(processo.lembretes.order_by("data"))
        self.assertEqual(len(lembretes), 4)
        self.assertEqual(lembretes[0].data, processo.data_fim - timedelta(days=120))
        self.assertEqual(lembretes[0].titulo, "Verificar necessidade de aditivo — faltam 120 dias para o vencimento")
        self.assertTrue(all(l.automatico and not l.concluido for l in lembretes))

    def test_so_futuros_ao_cadastrar(self):
        hoje = timezone.localdate()
        processo = self.cadastrar(criar_lembretes="on", data_inicio=(hoje - timedelta(days=30)).isoformat(),
                                  data_fim=(hoje + timedelta(days=70)).isoformat())
        self.assertEqual(processo.lembretes.count(), 2)  # 60 e 30 dias

    def test_opcao_desmarcada_nao_cria(self):
        self.assertEqual(self.cadastrar().lembretes.count(), 0)

    def test_respeita_a_configuracao(self):
        Configuracao.objects.update_or_create(pk=1, defaults={"dias_lembretes_auto": "45"})
        self.assertEqual(self.cadastrar(criar_lembretes="on").lembretes.count(), 1)

    def test_formulario_mostra_a_opcao_so_no_cadastro(self):
        self.assertContains(self.client.get(reverse("contratos:novo")), "Criar lembretes automáticos")
        processo = vence_em(200, cadastrado_por=self.usuario)
        self.assertNotContains(self.client.get(reverse("contratos:editar", args=[processo.pk])),
                               "Criar lembretes automáticos")

    def test_mudar_o_vencimento_recria_os_pendentes(self):
        processo = self.cadastrar(criar_lembretes="on")
        novo_fim = processo.data_fim + timedelta(days=100)
        dados = dados_form(data_fim=novo_fim.isoformat())
        self.client.post(reverse("contratos:editar", args=[processo.pk]), dados)
        datas = set(processo.lembretes.values_list("data", flat=True))
        self.assertEqual(datas, {novo_fim - timedelta(days=d) for d in (120, 90, 60, 30)})

    def test_editar_sem_mudar_o_vencimento_nao_mexe(self):
        processo = self.cadastrar(criar_lembretes="on")
        antes = set(processo.lembretes.values_list("pk", flat=True))
        self.client.post(reverse("contratos:editar", args=[processo.pk]), dados_form(fiscal="Outra pessoa"))
        self.assertEqual(set(processo.lembretes.values_list("pk", flat=True)), antes)

    def test_processo_sem_automaticos_nao_ganha_ao_mudar_vencimento(self):
        processo = self.cadastrar()
        novo_fim = processo.data_fim + timedelta(days=100)
        self.client.post(reverse("contratos:editar", args=[processo.pk]), dados_form(data_fim=novo_fim.isoformat()))
        self.assertEqual(processo.lembretes.count(), 0)

    def test_botao_recriar_preserva_personalizados_e_concluidos(self):
        processo = self.cadastrar(criar_lembretes="on")
        concluido = processo.lembretes.order_by("data").first()
        concluido.concluido = True
        concluido.save()
        Lembrete.objects.create(processo=processo, titulo="Personalizado", data=timezone.localdate())
        self.client.post(reverse("contratos:recriar_automaticos", args=[processo.pk]))
        self.assertTrue(processo.lembretes.filter(titulo="Personalizado").exists())
        self.assertTrue(processo.lembretes.filter(pk=concluido.pk, concluido=True).exists())
        # 3 pendentes recriados + 1 concluído (não duplica) + 1 personalizado
        self.assertEqual(processo.lembretes.count(), 5)

    def test_recriar_e_auditado(self):
        processo = self.cadastrar(criar_lembretes="on")
        self.assertTrue(LogAuditoria.objects.filter(acao="lembrete", processo=processo).exists())


class BaseLembrete(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.outro = criar_usuario("outro")
        self.processo = vence_em(200, gestor_usuario=self.gestor, numero_processo="P-1")
        self.hoje = timezone.localdate()
        self.client.force_login(self.gestor)

    def criar(self, titulo="Lembrete", dias=0, processo=None, **campos):
        return Lembrete.objects.create(processo=processo or self.processo, titulo=titulo,
                                       data=self.hoje + timedelta(days=dias), **campos)


class CrudLembreteTests(BaseLembrete):
    def test_criar_a_partir_do_processo(self):
        url = reverse("contratos:novo_lembrete_processo", args=[self.processo.pk])
        data = (self.hoje + timedelta(days=15)).isoformat()
        resposta = self.client.post(url, {"titulo": "Solicitar certidões", "data": data, "detalhes": "Urgente"})
        self.assertRedirects(resposta, reverse("contratos:detalhe", args=[self.processo.pk]))
        lembrete = Lembrete.objects.get()
        self.assertFalse(lembrete.automatico)
        self.assertEqual(lembrete.detalhes, "Urgente")

    def test_criar_escolhendo_o_processo(self):
        url = reverse("contratos:novo_lembrete")
        self.client.post(url, {"processo": self.processo.pk, "titulo": "Geral", "data": self.hoje.isoformat(),
                               "detalhes": ""})
        self.assertEqual(Lembrete.objects.get().processo, self.processo)

    def test_so_oferece_processos_que_a_pessoa_pode_editar(self):
        alheio = vence_em(200, numero_processo="P-ALHEIO", gestor_usuario=self.outro)
        encerrado = vence_em(200, numero_processo="P-ENCERRADO", gestor_usuario=self.gestor, situacao="encerrado")
        tela = self.client.get(reverse("contratos:novo_lembrete"))
        self.assertContains(tela, "P-1")
        self.assertNotContains(tela, "P-ALHEIO")
        self.assertNotContains(tela, "P-ENCERRADO")
        for processo in (alheio, encerrado):
            self.client.post(reverse("contratos:novo_lembrete"),
                             {"processo": processo.pk, "titulo": "X", "data": self.hoje.isoformat(), "detalhes": ""})
        self.assertFalse(Lembrete.objects.exists())

    def test_formulario_traz_sugestoes_e_atalhos(self):
        tela = self.client.get(reverse("contratos:novo_lembrete"))
        self.assertContains(tela, "Enviar minuta para análise jurídica")
        self.assertContains(tela, (self.hoje + timedelta(days=30)).isoformat())

    def test_volta_para_a_tela_de_origem_sem_aceitar_endereco_externo(self):
        dados = {"processo": self.processo.pk, "titulo": "A", "data": self.hoje.isoformat(), "detalhes": ""}
        ok = self.client.post(reverse("contratos:novo_lembrete"), {**dados, "next": "/"})
        self.assertEqual(ok["Location"], "/")
        externo = self.client.post(reverse("contratos:novo_lembrete"), {**dados, "next": "https://site.example/"})
        self.assertEqual(externo["Location"], reverse("contratos:lembretes"))

    def test_editar(self):
        lembrete = self.criar("Antigo")
        self.client.post(reverse("contratos:editar_lembrete", args=[lembrete.pk]),
                         {"titulo": "Novo", "data": self.hoje.isoformat(), "detalhes": ""})
        lembrete.refresh_from_db()
        self.assertEqual(lembrete.titulo, "Novo")
        self.assertEqual(LogAuditoria.objects.get(acao="lembrete", descricao__startswith="Lembrete alterado").antes["titulo"], "Antigo")

    def test_concluir_e_reabrir(self):
        lembrete = self.criar()
        url = reverse("contratos:alternar_lembrete", args=[lembrete.pk])
        self.client.post(url)
        lembrete.refresh_from_db()
        self.assertTrue(lembrete.concluido)
        self.client.post(url)
        lembrete.refresh_from_db()
        self.assertFalse(lembrete.concluido)

    def test_marcar_em_htmx_recarrega_a_tela(self):
        lembrete = self.criar()
        resposta = self.client.post(reverse("contratos:alternar_lembrete", args=[lembrete.pk]),
                                    headers={"HX-Request": "true"})
        self.assertEqual(resposta.status_code, 204)
        self.assertEqual(resposta["HX-Refresh"], "true")

    def test_excluir_e_auditado(self):
        lembrete = self.criar("Sai")
        self.client.post(reverse("contratos:excluir_lembrete", args=[lembrete.pk]))
        self.assertFalse(Lembrete.objects.exists())
        self.assertEqual(LogAuditoria.objects.get(descricao__startswith="Lembrete excluído").antes["titulo"], "Sai")


class PermissaoLembreteTests(BaseLembrete):
    def test_sem_permissao_nao_altera_nada(self):
        lembrete = self.criar()
        self.client.force_login(self.outro)
        acoes = [
            ("get", reverse("contratos:novo_lembrete_processo", args=[self.processo.pk])),
            ("post", reverse("contratos:novo_lembrete_processo", args=[self.processo.pk])),
            ("get", reverse("contratos:editar_lembrete", args=[lembrete.pk])),
            ("post", reverse("contratos:editar_lembrete", args=[lembrete.pk])),
            ("post", reverse("contratos:alternar_lembrete", args=[lembrete.pk])),
            ("post", reverse("contratos:excluir_lembrete", args=[lembrete.pk])),
            ("post", reverse("contratos:recriar_automaticos", args=[self.processo.pk])),
        ]
        for metodo, url in acoes:
            with self.subTest(url=url, metodo=metodo):
                self.assertEqual(getattr(self.client, metodo)(url).status_code, 403)
        lembrete.refresh_from_db()
        self.assertFalse(lembrete.concluido)
        self.assertEqual(Lembrete.objects.count(), 1)

    def test_servidor_com_permissao_pode_excluir_lembrete(self):
        lembrete = self.criar()
        self.processo.editores.add(self.outro)
        self.client.force_login(self.outro)
        self.client.post(reverse("contratos:excluir_lembrete", args=[lembrete.pk]))
        self.assertFalse(Lembrete.objects.exists())

    def test_sem_permissao_ve_a_lista_com_a_caixa_desabilitada(self):
        lembrete = self.criar()
        self.client.force_login(self.outro)
        tela = self.client.get(reverse("contratos:lembretes"))
        self.assertContains(tela, lembrete.titulo)
        self.assertContains(tela, "Sem permissão para alterar")
        self.assertNotContains(tela, reverse("contratos:alternar_lembrete", args=[lembrete.pk]))

    def test_alternar_exige_post(self):
        lembrete = self.criar()
        self.assertEqual(self.client.get(reverse("contratos:alternar_lembrete", args=[lembrete.pk])).status_code, 405)

    def test_lembrete_de_processo_excluido_da_404(self):
        lembrete = self.criar()
        Processo.objects.filter(pk=self.processo.pk).update(excluido_em=timezone.now())
        self.assertEqual(self.client.post(reverse("contratos:alternar_lembrete", args=[lembrete.pk])).status_code, 404)


class AbaLembretesTests(BaseLembrete):
    def setUp(self):
        super().setUp()
        self.atrasado = self.criar("Atrasado", -2)
        self.de_hoje = self.criar("De hoje", 0)
        self.futuro = self.criar("Futuro", 5)
        self.feito = self.criar("Feito", -9, concluido=True)

    def titulos(self, filtro=None):
        parametros = {"filtro": filtro} if filtro else {}
        itens = self.client.get(reverse("contratos:lembretes"), parametros).context["itens"]
        return [i.lembrete.titulo for i in itens]

    def test_filtros(self):
        self.assertEqual(self.titulos(), ["Atrasado", "De hoje", "Futuro"])
        self.assertEqual(self.titulos("pendentes"), ["Atrasado", "De hoje", "Futuro"])
        self.assertEqual(self.titulos("atrasados"), ["Atrasado"])
        self.assertEqual(self.titulos("concluidos"), ["Feito"])
        self.assertEqual(self.titulos("todos"), ["Feito", "Atrasado", "De hoje", "Futuro"])
        self.assertEqual(self.titulos("invalido"), ["Atrasado", "De hoje", "Futuro"])

    def test_contadores(self):
        abas = self.client.get(reverse("contratos:lembretes")).context["abas"]
        self.assertEqual({a["valor"]: a["quantidade"] for a in abas},
                         {"pendentes": 3, "atrasados": 1, "concluidos": 1, "todos": 4})

    def test_contador_na_aba_do_cabecalho(self):
        self.assertEqual(self.client.get(reverse("contratos:painel")).context["lembretes_do_dia"], 2)

    def test_encerrado_e_excluido_ficam_fora_dos_alertas(self):
        encerrado = vence_em(200, situacao="encerrado")
        excluido = vence_em(200, excluido_em=timezone.now())
        self.criar("Do encerrado", -1, processo=encerrado)
        self.criar("Do excluído", -1, processo=excluido)
        self.assertNotIn("Do encerrado", self.titulos("todos"))
        self.assertNotIn("Do excluído", self.titulos("todos"))
        resposta = self.client.get(reverse("contratos:painel"))
        self.assertEqual(resposta.context["lembretes_do_dia"], 2)
        self.assertEqual(resposta.context["lembretes_atrasados"], 1)

    def test_encerrado_ainda_mostra_os_lembretes_na_descricao(self):
        encerrado = vence_em(200, situacao="encerrado")
        self.criar("Do encerrado", -1, processo=encerrado)
        self.assertContains(self.client.get(reverse("contratos:detalhe", args=[encerrado.pk])), "Do encerrado")

    def test_painel_avisa_e_lista_os_proximos(self):
        resposta = self.client.get(reverse("contratos:painel"))
        self.assertContains(resposta, "1 lembrete(s) para hoje")
        self.assertContains(resposta, "1 atrasado(s)")
        self.assertEqual(resposta.context["lembretes_kpi"], 2)
        titulos = [i.lembrete.titulo for i in resposta.context["proximos_lembretes"]]
        self.assertEqual(titulos, ["Atrasado", "De hoje", "Futuro"])

    def test_painel_limita_a_8_lembretes(self):
        for numero in range(10):
            self.criar(f"Extra {numero}", 10 + numero)
        self.assertEqual(len(self.client.get(reverse("contratos:painel")).context["proximos_lembretes"]), 8)

    def test_descricao_lista_pendentes_antes_dos_concluidos(self):
        tela = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        titulos = [i.lembrete.titulo for i in tela.context["lembretes"]]
        self.assertEqual(titulos, ["Atrasado", "De hoje", "Futuro", "Feito"])
        self.assertEqual(tela.context["lembretes_pendentes"], 3)

    def test_sem_valores_em_reais(self):
        self.assertNotContains(self.client.get(reverse("contratos:lembretes")), "R$")

    def test_titulo_digitado_e_escapado(self):
        self.criar("<script>alert(1)</script>")
        self.assertNotContains(self.client.get(reverse("contratos:lembretes")), "<script>alert(1)</script>")


class CalendarioTests(BaseLembrete):
    def _eventos(self, data, **parametros):
        contexto = self.client.get(reverse("contratos:calendario"), parametros).context
        for dia in contexto["dias"]:
            if dia["numero"] == data.day and not dia["fora"]:
                return dia["eventos"] + dia["demais"]
        return []

    def _mes(self, data):
        return {"mes": f"{data.year:04d}-{data.month:02d}"}

    def test_vencimento_vermelho(self):
        fim = self.processo.data_fim
        eventos = self._eventos(fim, **self._mes(fim))
        self.assertEqual(eventos[0]["classe"], "venc")

    def test_lembretes_azuis_e_riscado_quando_concluido(self):
        alvo = self.hoje.replace(day=15)
        Lembrete.objects.create(processo=self.processo, titulo="Pendente", data=alvo)
        Lembrete.objects.create(processo=self.processo, titulo="Feito", data=alvo, concluido=True)
        classes = {e["texto"]: e["classe"] for e in self._eventos(alvo, **self._mes(alvo))}
        self.assertEqual(classes["🔔 Pendente"], "lem")
        self.assertEqual(classes["🔔 Feito"], "lem done")

    def test_pagamento_verde_e_riscado_quando_pago(self):
        hoje = self.hoje
        processo = vence_em(200, dia_pagamento=20, numero_contrato="PG-1")
        alvo = hoje.replace(day=20)
        previsto = next(e for e in self._eventos(alvo, **self._mes(alvo)) if "PG-1" in e["texto"])
        self.assertEqual(previsto["classe"], "pag")
        Pagamento.objects.create(processo=processo, mes_referencia=f"{alvo:%Y-%m}", data_vencimento=alvo,
                                 valor_pago=D("1.00"), data_pagamento=alvo)
        pago = next(e for e in self._eventos(alvo, **self._mes(alvo)) if "PG-1" in e["texto"])
        self.assertEqual(pago["classe"], "pag done")

    def test_encerrados_e_excluidos_nao_aparecem(self):
        alvo = self.hoje + timedelta(days=200)
        vence_em(200, numero_contrato="ENCERRADO-1", situacao="encerrado")
        vence_em(200, numero_contrato="EXCLUIDO-1", excluido_em=timezone.now())
        textos = " ".join(e["texto"] for e in self._eventos(alvo, **self._mes(alvo)))
        self.assertNotIn("ENCERRADO-1", textos)
        self.assertNotIn("EXCLUIDO-1", textos)

    def test_tres_eventos_por_dia_e_demais_recolhidos(self):
        alvo = self.hoje.replace(day=10)
        for numero in range(5):
            Lembrete.objects.create(processo=self.processo, titulo=f"L{numero}", data=alvo)
        contexto = self.client.get(reverse("contratos:calendario"), self._mes(alvo)).context
        dia = next(d for d in contexto["dias"] if d["numero"] == 10 and not d["fora"])
        self.assertEqual(len(dia["eventos"]), 3)
        self.assertEqual(len(dia["demais"]), 2)

    def test_navegacao_entre_meses_e_virada_do_ano(self):
        contexto = self.client.get(reverse("contratos:calendario"), {"mes": "2026-12"}).context
        self.assertEqual(contexto["titulo_mes"], "Dezembro de 2026")
        self.assertEqual(contexto["anterior"], "2026-11")
        self.assertEqual(contexto["proximo"], "2027-01")
        contexto = self.client.get(reverse("contratos:calendario"), {"mes": "2027-01"}).context
        self.assertEqual(contexto["anterior"], "2026-12")

    def test_parametro_invalido_volta_ao_mes_atual(self):
        for valor in ("abc", "2026-13", "9999-01", "2026", "2026-1-1", ""):
            with self.subTest(valor=valor):
                resposta = self.client.get(reverse("contratos:calendario"), {"mes": valor})
                self.assertEqual(resposta.status_code, 200)
                self.assertIn(str(self.hoje.year), resposta.context["titulo_mes"])

    def test_sem_valores_em_reais(self):
        vence_em(5, dia_pagamento=self.hoje.day, valor_parcela=D("250000.00"))
        self.assertNotContains(self.client.get(reverse("contratos:calendario")), "R$")
