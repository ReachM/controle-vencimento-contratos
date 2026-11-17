"""Telas de processos: permissões, cadastro, filtros, privacidade de valores e auditoria."""
from datetime import timedelta
from decimal import Decimal as D

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import consultas
from contratos.models import Configuracao, Processo

from .test_modelos import criar_processo


def vence_em(dias, **campos):
    hoje = timezone.localdate()
    fim = hoje + timedelta(days=dias)
    return criar_processo(data_inicio=fim - timedelta(days=400), data_fim=fim, **campos)


def dados_form(**extras):
    hoje = timezone.localdate()
    return {
        "numero_processo": "2026/27000/000123", "numero_contrato": "030/2026", "objeto": "Consultoria",
        "contratada": "Empresa Ltda", "cnpj": "11222333000144", "modalidade": "pregao", "setor": "Gerência",
        "data_inicio": hoje.isoformat(), "data_fim": (hoje + timedelta(days=240)).isoformat(),
        "dia_pagamento": "5", "valor_inicial": "2000000.00", "valor_parcela": "250000.00", "valor_pago_antes": "0",
        "gestor_usuario": "", "gestor_nome": "Patrícia Gomes", "fiscal": "Juliana", "observacoes": "",
        **extras,
    }


class BaseTelas(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.cadastrador = criar_usuario("cadastrador")
        self.autorizado = criar_usuario("autorizado")
        self.outro = criar_usuario("outro")
        self.processo = vence_em(200, gestor_usuario=self.gestor, cadastrado_por=self.cadastrador,
                                 cadastrado_por_nome=self.cadastrador.nome)
        self.processo.editores.add(self.autorizado)
        self.client.force_login(self.outro)

    def como(self, usuario):
        self.client.force_login(usuario)


class CadastroTests(BaseTelas):
    def test_qualquer_servidor_cadastra_e_fica_como_responsavel(self):
        resposta = self.client.post(reverse("contratos:novo"), dados_form())
        novo = Processo.objects.get(numero_processo="2026/27000/000123")
        self.assertRedirects(resposta, reverse("contratos:detalhe", args=[novo.pk]))
        self.assertEqual(novo.cadastrado_por, self.outro)
        self.assertEqual(novo.cadastrado_por_nome, self.outro.nome)
        self.assertEqual(novo.valor_inicial, D("2000000.00"))
        self.assertTrue(novo.pode_editar(self.outro))

    def test_responsavel_nao_pode_ser_forjado(self):
        self.client.post(reverse("contratos:novo"), dados_form(cadastrado_por=self.admin.pk, cadastrado_por_nome="Falso"))
        novo = Processo.objects.get(numero_processo="2026/27000/000123")
        self.assertEqual(novo.cadastrado_por_nome, self.outro.nome)

    def test_cnpj_e_padronizado_e_aceita_alfanumerico(self):
        self.client.post(reverse("contratos:novo"), dados_form())
        self.assertEqual(Processo.objects.get(numero_processo="2026/27000/000123").cnpj, "11.222.333/0001-44")
        self.client.post(reverse("contratos:novo"), dados_form(numero_processo="B", cnpj="12.abc.345/01de-35"))
        self.assertEqual(Processo.objects.get(numero_processo="B").cnpj, "12.ABC.345/01DE-35")

    def test_cnpj_incompleto_e_recusado(self):
        resposta = self.client.post(reverse("contratos:novo"), dados_form(cnpj="123"))
        self.assertContains(resposta, "Informe o CNPJ completo")

    def test_validacoes(self):
        hoje = timezone.localdate()
        casos = {
            "data_fim": (hoje - timedelta(days=1)).isoformat(),
            "dia_pagamento": "32",
            "valor_inicial": "-1",
            "numero_processo": "",
            "objeto": "",
            "contratada": "",
        }
        for campo, valor in casos.items():
            with self.subTest(campo=campo):
                resposta = self.client.post(reverse("contratos:novo"), dados_form(**{campo: valor}))
                self.assertEqual(resposta.status_code, 200)
                self.assertFalse(Processo.objects.filter(contratada="Empresa Ltda").exists())

    def test_numero_repetido_pede_confirmacao(self):
        self.client.post(reverse("contratos:novo"), dados_form())
        resposta = self.client.post(reverse("contratos:novo"), dados_form())
        self.assertContains(resposta, "Já existe um processo com esse número")
        self.assertEqual(Processo.objects.filter(numero_processo="2026/27000/000123").count(), 1)
        self.client.post(reverse("contratos:novo"), dados_form(confirmar_duplicado="on"))
        self.assertEqual(Processo.objects.filter(numero_processo="2026/27000/000123").count(), 2)

    def test_editar_nao_acusa_o_proprio_numero_como_repetido(self):
        self.como(self.cadastrador)
        dados = dados_form(numero_processo=self.processo.numero_processo)
        self.assertEqual(self.client.post(reverse("contratos:editar", args=[self.processo.pk]), dados).status_code, 302)

    def test_gestor_com_conta_limpa_o_nome_digitado(self):
        self.client.post(reverse("contratos:novo"), dados_form(gestor_usuario=self.gestor.pk))
        novo = Processo.objects.get(numero_processo="2026/27000/000123")
        self.assertEqual(novo.gestor_usuario, self.gestor)
        self.assertEqual(novo.gestor_nome, "")

    def test_formulario_nao_oferece_inativo_como_gestor(self):
        inativo = criar_usuario("inativo", situacao="inativo")
        resposta = self.client.post(reverse("contratos:novo"), dados_form(gestor_usuario=inativo.pk))
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Processo.objects.filter(numero_processo="2026/27000/000123").exists())

    def test_valores_chegam_ao_formulario_com_ponto_decimal(self):
        self.como(self.cadastrador)
        processo = Processo.objects.get(pk=self.processo.pk)
        resposta = self.client.get(reverse("contratos:editar", args=[processo.pk]))
        self.assertContains(resposta, 'value="2000000.00"')
        self.assertContains(resposta, f'value="{processo.data_fim.isoformat()}"')


class PermissaoTelasTests(BaseTelas):
    def test_todos_veem_o_processo(self):
        for usuario in (self.admin, self.gestor, self.cadastrador, self.autorizado, self.outro):
            self.como(usuario)
            self.assertEqual(self.client.get(reverse("contratos:detalhe", args=[self.processo.pk])).status_code, 200)

    def test_quem_pode_editar(self):
        url = reverse("contratos:editar", args=[self.processo.pk])
        for usuario in (self.admin, self.gestor, self.cadastrador, self.autorizado):
            self.como(usuario)
            self.assertEqual(self.client.get(url).status_code, 200, usuario.login)
        self.como(self.outro)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, dados_form()).status_code, 403)
        self.assertEqual(self.client.post(reverse("contratos:encerrar", args=[self.processo.pk])).status_code, 403)

    def test_sem_permissao_nao_ve_botoes_de_edicao(self):
        resposta = self.client.get(reverse("contratos:detalhe", args=[self.processo.pk]))
        self.assertContains(resposta, "Você pode consultar este processo")
        self.assertNotContains(resposta, reverse("contratos:editar", args=[self.processo.pk]))
        lista = self.client.get(reverse("contratos:processos"))
        self.assertNotContains(lista, reverse("contratos:editar", args=[self.processo.pk]))

    def test_excluir_so_administrador(self):
        url = reverse("contratos:excluir", args=[self.processo.pk])
        for usuario in (self.gestor, self.cadastrador, self.autorizado, self.outro):
            self.como(usuario)
            self.assertEqual(self.client.post(url).status_code, 403, usuario.login)
        self.como(self.admin)
        self.assertRedirects(self.client.post(url), reverse("contratos:processos"))
        self.assertFalse(Processo.objects.filter(pk=self.processo.pk).exists())
        self.assertTrue(Processo.com_excluidos.filter(pk=self.processo.pk).exists())

    def test_processo_excluido_some_das_telas(self):
        self.como(self.admin)
        self.client.post(reverse("contratos:excluir", args=[self.processo.pk]))
        self.assertEqual(self.client.get(reverse("contratos:detalhe", args=[self.processo.pk])).status_code, 404)
        self.client.get(reverse("contratos:painel"))  # consome a mensagem "Processo ... excluído"
        self.assertNotContains(self.client.get(reverse("contratos:processos")), self.processo.numero_processo)

    def test_acoes_exigem_post(self):
        self.como(self.admin)
        for nome in ("contratos:encerrar", "contratos:excluir"):
            self.assertEqual(self.client.get(reverse(nome, args=[self.processo.pk])).status_code, 405)

    def test_gerenciar_editores(self):
        url = reverse("contratos:editores", args=[self.processo.pk])
        for usuario in (self.autorizado, self.outro):
            self.como(usuario)
            self.assertEqual(self.client.get(url).status_code, 403, usuario.login)
        self.como(self.gestor)
        self.client.post(url, {"editores": [self.outro.pk]})
        self.assertEqual(list(self.processo.editores.all()), [self.outro])
        self.assertFalse(Processo.objects.get(pk=self.processo.pk).pode_editar(self.autorizado))
        registro = LogAuditoria.objects.get(acao="permissao")
        self.assertEqual(registro.processo_id, self.processo.pk)
        self.assertEqual(registro.depois["editores"], [self.outro.nome])

    def test_autorizado_nao_consegue_se_tornar_gestor(self):
        self.como(self.autorizado)
        dados = dados_form(numero_processo=self.processo.numero_processo, gestor_usuario=self.autorizado.pk,
                           gestor_nome="Forjado")
        self.client.post(reverse("contratos:editar", args=[self.processo.pk]), dados)
        processo = Processo.objects.get(pk=self.processo.pk)
        self.assertEqual(processo.gestor_usuario, self.gestor)
        self.assertEqual(processo.contratada, "Empresa Ltda")  # os demais campos foram salvos

    def test_gestor_pode_trocar_o_gestor(self):
        self.como(self.cadastrador)
        dados = dados_form(numero_processo=self.processo.numero_processo, gestor_usuario=self.outro.pk)
        self.client.post(reverse("contratos:editar", args=[self.processo.pk]), dados)
        self.assertEqual(Processo.objects.get(pk=self.processo.pk).gestor_usuario, self.outro)


class AuditoriaTelasTests(BaseTelas):
    def test_edicao_registra_so_o_que_mudou(self):
        self.como(self.cadastrador)
        dados = dados_form(
            numero_processo=self.processo.numero_processo, numero_contrato=self.processo.numero_contrato,
            objeto=self.processo.objeto, contratada=self.processo.contratada, cnpj="", setor="",
            data_inicio=self.processo.data_inicio.isoformat(), data_fim=self.processo.data_fim.isoformat(),
            dia_pagamento="", valor_parcela="", gestor_usuario=self.gestor.pk, gestor_nome="", fiscal="",
            valor_inicial="2500000.00",
        )
        self.client.post(reverse("contratos:editar", args=[self.processo.pk]), dados)
        registro = LogAuditoria.objects.get(acao="edicao")
        self.assertEqual(registro.usuario_nome, self.cadastrador.nome)
        self.assertEqual(registro.antes, {"valor_inicial": "2000000.00"})
        self.assertEqual(registro.depois, {"valor_inicial": "2500000.00"})
        processo = Processo.objects.get(pk=self.processo.pk)
        self.assertEqual(processo.atualizado_por_nome, self.cadastrador.nome)
        tela = self.client.get(reverse("contratos:detalhe", args=[processo.pk]))
        self.assertContains(tela, "R$ 2.000.000,00 →")
        self.assertContains(tela, "Dados do processo alterados")

    def test_salvar_sem_mudancas_nao_registra(self):
        self.como(self.cadastrador)
        dados = dados_form(
            numero_processo=self.processo.numero_processo, numero_contrato=self.processo.numero_contrato,
            objeto=self.processo.objeto, contratada=self.processo.contratada, cnpj="", setor="",
            data_inicio=self.processo.data_inicio.isoformat(), data_fim=self.processo.data_fim.isoformat(),
            dia_pagamento="", valor_parcela="", gestor_usuario=self.gestor.pk, gestor_nome="", fiscal="",
        )
        self.client.post(reverse("contratos:editar", args=[self.processo.pk]), dados)
        self.assertFalse(LogAuditoria.objects.filter(acao="edicao").exists())

    def test_encerrar_e_reativar(self):
        self.como(self.gestor)
        url = reverse("contratos:encerrar", args=[self.processo.pk])
        self.client.post(url)
        self.assertEqual(Processo.objects.get(pk=self.processo.pk).situacao, "encerrado")
        self.client.post(url)
        self.assertEqual(Processo.objects.get(pk=self.processo.pk).situacao, "ativo")
        self.assertEqual(LogAuditoria.objects.filter(acao="situacao", processo=self.processo).count(), 2)

    def test_exclusao_fica_na_auditoria(self):
        self.como(self.admin)
        self.client.post(reverse("contratos:excluir", args=[self.processo.pk]))
        registro = LogAuditoria.objects.get(acao="exclusao", processo_id=self.processo.pk)
        self.assertEqual(registro.usuario_nome, self.admin.nome)


class PrivacidadeValoresTests(BaseTelas):
    def setUp(self):
        super().setUp()
        self.quase_pago = vence_em(10, valor_inicial=D("1000000.00"), valor_pago_antes=D("900000.00"),
                                   valor_parcela=D("50000.00"), dia_pagamento=5, cadastrado_por=self.outro)

    def test_painel_e_lista_nao_mostram_reais(self):
        for nome in ("contratos:painel", "contratos:processos"):
            with self.subTest(tela=nome):
                resposta = self.client.get(reverse(nome))
                self.assertNotContains(resposta, "R$")
                self.assertNotContains(resposta, "1.000.000")
                self.assertNotContains(resposta, "900000")

    def test_lista_filtrada_por_htmx_tambem_nao(self):
        resposta = self.client.get(reverse("contratos:processos"), headers={"HX-Request": "true"})
        self.assertNotContains(resposta, "R$")

    def test_busca_nao_encontra_por_valor(self):
        resposta = self.client.get(reverse("contratos:processos"), {"q": "900000"})
        self.assertNotContains(resposta, self.quase_pago.objeto + "</div>")
        self.assertContains(resposta, "Nenhum processo encontrado")

    def test_descricao_mostra_os_valores(self):
        resposta = self.client.get(reverse("contratos:detalhe", args=[self.quase_pago.pk]))
        self.assertContains(resposta, "R$ 1.000.000,00")
        self.assertContains(resposta, "R$ 100.000,00")
        self.assertContains(resposta, "90%")


class ListaTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)
        self.vencido = vence_em(-3, numero_processo="P-VENCIDO", objeto="Limpeza predial")
        self.critico = vence_em(10, numero_processo="P-CRITICO", contratada="João & Filhos")
        self.alerta = vence_em(50, numero_processo="P-ALERTA", fiscal="Fernanda")
        self.atencao = vence_em(80, numero_processo="P-ATENCAO", gestor_nome="Patrícia Gomes")
        self.regular = vence_em(200, numero_processo="P-REGULAR", valor_inicial=D("100.00"), valor_pago_antes=D("85.00"),
                                gestor_usuario=self.usuario)
        self.encerrado = vence_em(-500, numero_processo="P-ENCERRADO", situacao="encerrado")

    def _numeros(self, **parametros):
        resposta = self.client.get(reverse("contratos:processos"), parametros, headers={"HX-Request": "true"})
        linhas = resposta.content.decode()
        ordem = sorted(
            (linhas.index(n), n) for n in ("P-VENCIDO", "P-CRITICO", "P-ALERTA", "P-ATENCAO", "P-REGULAR", "P-ENCERRADO")
            if n in linhas
        )
        return [n for _, n in ordem]

    def test_padrao_lista_ativos_por_vencimento(self):
        self.assertEqual(self._numeros(), ["P-VENCIDO", "P-CRITICO", "P-ALERTA", "P-ATENCAO", "P-REGULAR"])

    def test_filtros(self):
        casos = {
            "vencido": ["P-VENCIDO"],
            "critico": ["P-CRITICO"],
            "alerta_atencao": ["P-ALERTA", "P-ATENCAO"],
            "regular": ["P-REGULAR"],
            "saldo": ["P-REGULAR"],
            "encerrado": ["P-ENCERRADO"],
            "atencao_geral": ["P-VENCIDO", "P-CRITICO", "P-ALERTA", "P-ATENCAO", "P-REGULAR"],
            "tudo": ["P-ENCERRADO", "P-VENCIDO", "P-CRITICO", "P-ALERTA", "P-ATENCAO", "P-REGULAR"],
            "sem_gestor": ["P-VENCIDO", "P-CRITICO", "P-ALERTA", "P-ATENCAO"],
            "invalido": [],
        }
        for filtro, esperado in casos.items():
            with self.subTest(filtro=filtro):
                self.assertEqual(self._numeros(situacao=filtro), esperado)

    def test_busca_ignora_acentos_e_maiusculas(self):
        self.assertEqual(self._numeros(q="joao"), ["P-CRITICO"])
        self.assertEqual(self._numeros(q="PATRICIA"), ["P-ATENCAO"])
        self.assertEqual(self._numeros(q="limpeza predial"), ["P-VENCIDO"])
        self.assertEqual(self._numeros(q="p-alerta"), ["P-ALERTA"])

    def test_ordenacao(self):
        self.assertEqual(self._numeros(ordem="pago")[0], "P-REGULAR")
        self.assertEqual(self._numeros(ordem="proc")[0], "P-ALERTA")
        self.assertEqual(self._numeros(ordem="valor")[-1], "P-REGULAR")
        self.assertEqual(self._numeros(ordem="invalida")[0], "P-VENCIDO")

    def test_coluna_de_parcelas(self):
        processo = vence_em(200, numero_processo="P-PARC", dia_pagamento=5)
        resumo = consultas.resumir(processo, Configuracao.obter(), timezone.localdate(), self.usuario)
        self.assertEqual(resumo.pagas, 0)
        self.assertGreater(resumo.parcelas, 0)
        resposta = self.client.get(reverse("contratos:processos"), {"q": "P-PARC"})
        self.assertContains(resposta, f"0 de {resumo.parcelas} parcelas pagas")
        self.assertContains(resposta, "pgto. dia 5")

    def test_largura_da_barra_usa_ponto_decimal(self):
        vence_em(200, numero_processo="P-BARRA", valor_inicial=D("100.00"), valor_pago_antes=D("37.50"))
        resposta = self.client.get(reverse("contratos:processos"), {"q": "P-BARRA"})
        self.assertContains(resposta, 'data-largura="37.5"')
        self.assertContains(resposta, "37,5% pago")

    def test_conteudo_digitado_e_escapado(self):
        vence_em(200, numero_processo="P-XSS", objeto="<script>alert(1)</script>")
        resposta = self.client.get(reverse("contratos:processos"), {"q": "P-XSS"})
        self.assertNotContains(resposta, "<script>alert(1)</script>")
        painel = vence_em(5, numero_processo="<img src=x>")
        self.assertNotContains(self.client.get(reverse("contratos:painel")), painel.numero_processo)


class PainelTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)

    def test_indicadores(self):
        vence_em(-1)
        vence_em(30)
        vence_em(31)
        vence_em(90)
        vence_em(91, valor_inicial=D("100.00"), valor_pago_antes=D("80.00"))
        vence_em(-1, situacao="encerrado")
        contexto = self.client.get(reverse("contratos:painel")).context
        self.assertEqual(contexto["total_ativos"], 5)
        self.assertEqual(contexto["vencidos"], 1)
        self.assertEqual(contexto["criticos"], 1)
        self.assertEqual(contexto["intermediarios"], 2)
        self.assertEqual(contexto["regulares"], 1)
        self.assertEqual(contexto["saldo_baixo"], 1)

    def test_atencao_em_ordem_de_vencimento_sem_encerrados_nem_regulares(self):
        vence_em(50, numero_processo="SEGUNDO")
        vence_em(-1, numero_processo="PRIMEIRO")
        vence_em(300, numero_processo="FORA")
        vence_em(-1, numero_processo="ENCERRADO", situacao="encerrado")
        contexto = self.client.get(reverse("contratos:painel")).context
        numeros = [i["resumo"].processo.numero_processo for i in contexto["atencao"]]
        self.assertEqual(numeros, ["PRIMEIRO", "SEGUNDO"])

    def test_aviso_de_gestor_sem_conta(self):
        vence_em(300, gestor_nome="Só o nome")
        vence_em(300, gestor_usuario=self.usuario)
        vence_em(300, situacao="encerrado")
        resposta = self.client.get(reverse("contratos:painel"))
        self.assertEqual(resposta.context["sem_gestor"], 1)
        self.assertContains(resposta, "1 processo(s) com gestor sem conta vinculada")

    def test_grafico_tem_12_meses_e_vira_o_ano(self):
        hoje = timezone.localdate()
        vence_em(0, numero_contrato="NESTE-MES")
        grafico = self.client.get(reverse("contratos:painel")).context["grafico"]
        self.assertEqual(len(grafico), 12)
        self.assertEqual(grafico[0]["quantidade"], 1)
        self.assertEqual(grafico[0]["contratos"], "NESTE-MES")
        self.assertEqual(grafico[0]["classe"], "now")
        self.assertEqual(grafico[0]["altura"], "100.0")
        self.assertEqual(grafico[1]["classe"], "hot")
        self.assertEqual(grafico[3]["classe"], "")
        self.assertTrue(grafico[11]["rotulo"].endswith(str((hoje.year + (1 if hoje.month > 1 else 0)))[2:]))

    def test_painel_sem_processos(self):
        resposta = self.client.get(reverse("contratos:painel"))
        self.assertContains(resposta, "Nenhum processo exige atenção")

    def test_numero_de_consultas_nao_cresce_com_os_processos(self):
        vence_em(5, gestor_usuario=self.usuario)
        url = reverse("contratos:processos")
        self.client.get(url)  # a primeira requisição cria a configuração inicial
        with CaptureQueriesContext(connection) as primeira:
            self.client.get(url)
        for _ in range(5):
            vence_em(5, gestor_usuario=self.usuario)
        with CaptureQueriesContext(connection) as segunda:
            self.client.get(url)
        self.assertEqual(len(primeira), len(segunda))
