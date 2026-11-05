"""Configurações, auditoria, exportação, importação e resumo diário."""
import csv
import io
from datetime import date, timedelta
from decimal import Decimal as D
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from auditoria.models import LogAuditoria
from contas.models import Usuario
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import exportacao, importacao, resumo
from contratos.models import Configuracao, Lembrete, Processo

from .test_telas import vence_em


class ConfiguracaoTelaTests(TestCase):
    url = "/configuracoes/prazos/"
    dados = {"dias_critico": "15", "dias_alerta": "45", "dias_atencao": "75", "perc_saldo_baixo": "70",
             "limite_acrescimo": "50", "dias_lembretes_auto": "60,30", "antecedencia_pagamento": "3"}

    def setUp(self):
        self.admin = criar_admin()
        self.servidor = criar_usuario()
        self.client.force_login(self.admin)

    def test_admin_altera_e_o_sistema_passa_a_usar(self):
        self.client.post(self.url, self.dados)
        config = Configuracao.obter()
        self.assertEqual((config.dias_critico, config.limite_acrescimo), (15, 50))
        registro = LogAuditoria.objects.get(acao="configuracao")
        self.assertEqual(registro.antes["dias_critico"], 30)
        self.assertEqual(registro.depois["dias_critico"], 15)
        vence_em(20, cadastrado_por=self.admin)
        self.assertEqual(self.client.get(reverse("contratos:painel")).context["criticos"], 0)
        self.assertContains(self.client.get(reverse("contratos:painel")), "Vencem em até 15 dias")

    def test_servidor_nao_altera_mas_ve(self):
        self.client.force_login(self.servidor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.dados).status_code, 403)
        tela = self.client.get(reverse("contas:configuracoes"))
        self.assertContains(tela, "até 30 dias")
        self.assertNotContains(tela, self.url)
        self.assertEqual(Configuracao.obter().dias_critico, 30)

    def test_validacoes(self):
        for campo, valor in (("dias_critico", "0"), ("dias_alerta", "10"), ("dias_lembretes_auto", "abc"),
                             ("dias_lembretes_auto", "0"), ("perc_saldo_baixo", "101"), ("antecedencia_pagamento", "99")):
            with self.subTest(campo=campo, valor=valor):
                resposta = self.client.post(self.url, {**self.dados, campo: valor})
                self.assertEqual(resposta.status_code, 200)
        self.assertEqual(Configuracao.obter().dias_critico, 30)

    def test_salvar_sem_mudar_nao_registra(self):
        config = Configuracao.obter()
        self.client.post(self.url, {"dias_critico": config.dias_critico, "dias_alerta": config.dias_alerta,
                                    "dias_atencao": config.dias_atencao, "perc_saldo_baixo": config.perc_saldo_baixo,
                                    "limite_acrescimo": config.limite_acrescimo,
                                    "dias_lembretes_auto": config.dias_lembretes_auto,
                                    "antecedencia_pagamento": config.antecedencia_pagamento})
        self.assertFalse(LogAuditoria.objects.filter(acao="configuracao").exists())


class AuditoriaTelaTests(TestCase):
    url = "/auditoria/"

    def setUp(self):
        self.admin = criar_admin()
        self.servidor = criar_usuario(nome="Servidora Um")
        self.processo = vence_em(100, numero_processo="AUD-1")
        self.client.force_login(self.admin)
        self.log_a = LogAuditoria.objects.create(acao="edicao", entidade="Processo", usuario=self.servidor,
                                                 usuario_nome=self.servidor.nome, descricao="Com processo",
                                                 processo=self.processo, antes={"valor_inicial": "10.00"})
        self.log_b = LogAuditoria.objects.create(acao="login", entidade="Usuario", usuario=self.admin,
                                                 usuario_nome=self.admin.nome, descricao="Entrada")
        LogAuditoria.objects.filter(pk=self.log_b.pk).update(quando=timezone.now() - timedelta(days=40))

    def _descricoes(self, **filtros):
        return [l["log"].descricao for l in self.client.get(self.url, filtros).context["linhas"]]

    def test_so_administrador(self):
        self.client.force_login(self.servidor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_filtros(self):
        self.assertEqual(self._descricoes(usuario="Servidora Um"), ["Com processo"])
        self.assertEqual(self._descricoes(processo="aud-1"), ["Com processo"])
        self.assertEqual(self._descricoes(acao="login"), ["Entrada"])
        hoje = timezone.localdate()
        self.assertEqual(self._descricoes(de=hoje.isoformat()), ["Com processo"])
        self.assertEqual(self._descricoes(ate=(hoje - timedelta(days=10)).isoformat()), ["Entrada"])

    def test_filtro_invalido_e_ignorado(self):
        self.assertEqual(len(self._descricoes(de="abc", ate="31/31/2026", pagina="xyz")), 2)

    def test_mostra_valores_antes_e_depois(self):
        self.assertContains(self.client.get(self.url), "valor_inicial")

    def test_processo_excluido_continua_consultavel(self):
        Processo.objects.filter(pk=self.processo.pk).update(excluido_em=timezone.now())
        tela = self.client.get(self.url, {"processo": "AUD-1"})
        self.assertContains(tela, "(excluído)")

    def test_paginacao(self):
        for numero in range(60):
            LogAuditoria.objects.create(acao="login", entidade="Usuario", descricao=f"Extra {numero}")
        primeira = self.client.get(self.url, {"acao": "login"})
        self.assertEqual(len(primeira.context["linhas"]), 50)
        self.assertContains(primeira, "acao=login&amp;pagina=2")
        self.assertEqual(len(self.client.get(self.url, {"acao": "login", "pagina": 2}).context["linhas"]), 11)

    def test_acoes_reais_do_sistema_tem_rotulo(self):
        self.client.post(reverse("contas:sair"))
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.url, {"acao": "logout"}), "Saída")

    def test_conteudo_digitado_e_escapado(self):
        LogAuditoria.objects.create(acao="login", entidade="Usuario", descricao="<script>alert(1)</script>",
                                    depois={"x": "<script>alert(2)</script>"})
        tela = self.client.get(self.url)
        self.assertNotContains(tela, "<script>alert(1)</script>")
        self.assertNotContains(tela, "<script>alert(2)</script>")


class ExportacaoTests(TestCase):
    def setUp(self):
        self.usuario = criar_usuario()
        self.client.force_login(self.usuario)
        self.processo = vence_em(100, numero_processo="EXP-1", objeto="Limpeza", valor_inicial=D("1234.56"),
                                 valor_pago_antes=D("234.56"), valor_parcela=D("100.00"), dia_pagamento=5)
        vence_em(100, numero_processo="EXC-1", excluido_em=timezone.now())

    def _csv(self):
        resposta = self.client.get(reverse("contratos:exportar", args=["csv"]))
        self.assertIn('filename="contratos-', resposta["Content-Disposition"])
        texto = resposta.content.decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(texto), delimiter=";"))

    def test_csv_com_valores_e_datas_em_portugues(self):
        linha = self._csv()[0]
        self.assertEqual(linha["Processo SGD"], "EXP-1")
        self.assertEqual(linha["Valor inicial"], "1234,56")
        self.assertEqual(linha["Valor devedor"], "1000,00")
        self.assertEqual(linha["Vencimento"], self.processo.data_fim.strftime("%d/%m/%Y"))
        self.assertIn("Recomendações", linha)
        self.assertNotIn("<b>", linha["Recomendações"])

    def test_csv_comeca_com_bom(self):
        conteudo = self.client.get(reverse("contratos:exportar", args=["csv"])).content
        self.assertTrue(conteudo.startswith(b"\xef\xbb\xbf"))

    def test_excluido_nao_vai_para_a_exportacao(self):
        self.assertEqual([l["Processo SGD"] for l in self._csv()], ["EXP-1"])

    def test_excel_com_numeros_reais(self):
        resposta = self.client.get(reverse("contratos:exportar", args=["xlsx"]))
        aba = load_workbook(io.BytesIO(resposta.content)).active
        cabecalho = [c.value for c in aba[1]]
        linha = dict(zip(cabecalho, [c.value for c in aba[2]]))
        self.assertEqual(linha["Processo SGD"], "EXP-1")
        self.assertEqual(linha["Valor inicial"], 1234.56)
        self.assertEqual(linha["Vencimento"].date(), self.processo.data_fim)

    def test_texto_nao_vira_formula(self):
        vence_em(100, numero_processo="=2+2", objeto="@SOMA(A1)", contratada="-1+1", valor_inicial=D("1.00"))
        linhas = {l["Processo SGD"]: l for l in self._csv()}
        linha = linhas["'=2+2"]
        self.assertEqual(linha["Objeto"], "'@SOMA(A1)")
        self.assertEqual(linha["Contratada"], "'-1+1")
        resposta = self.client.get(reverse("contratos:exportar", args=["xlsx"]))
        aba = load_workbook(io.BytesIO(resposta.content)).active
        celulas = [c for linha in aba.iter_rows(min_row=2) for c in linha if c.data_type == "f"]
        self.assertEqual(celulas, [])

    def test_servidor_exporta_e_fica_registrado(self):
        self._csv()
        self.assertTrue(LogAuditoria.objects.filter(acao="exportacao", usuario=self.usuario).exists())

    def test_sem_login_nao_exporta(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("contratos:exportar", args=["csv"])).status_code, 302)

    def test_formato_invalido_da_404(self):
        self.assertEqual(self.client.get("/exportar/pdf/").status_code, 404)

    def test_protecao_de_texto(self):
        self.assertEqual(exportacao.proteger_texto("normal"), "normal")
        self.assertEqual(exportacao.proteger_texto("=FORMULA"), "'=FORMULA")
        self.assertEqual(exportacao.proteger_texto(None), "")


def planilha_xlsx(linhas, titulos=None):
    livro = Workbook()
    aba = livro.active
    aba.append(titulos or ["Processo SGD *", "Contrato *", "Objeto *", "Contratada *", "CNPJ", "Modalidade", "Gestor",
                           "Início *", "Vencimento *", "Valor inicial *", "Parcela mensal", "Dia do pagamento"])
    for linha in linhas:
        aba.append(linha)
    saida = io.BytesIO()
    livro.save(saida)
    return SimpleUploadedFile("carga.xlsx", saida.getvalue())


LINHA_OK = ["IMP-1", "010/2026", "Limpeza", "Limpa Bem", "11222333000144", "Dispensa Eletrônica", "",
            date(2026, 1, 1), date(2027, 12, 31), 1000000.5, 50000, 10]


class ImportacaoTests(TestCase):
    url = "/importar/"

    def setUp(self):
        self.admin = criar_admin()
        self.client.force_login(self.admin)

    def enviar(self, arquivo):
        return self.client.post(self.url, {"arquivo": arquivo})

    def test_importa_excel_com_responsavel_e_lembretes(self):
        resposta = self.enviar(planilha_xlsx([LINHA_OK]))
        self.assertRedirects(resposta, reverse("contratos:processos"))
        p = Processo.objects.get(numero_processo="IMP-1")
        self.assertEqual(p.valor_inicial, D("1000000.50"))
        self.assertEqual(p.modalidade, "dispensa")
        self.assertEqual(p.cnpj, "11.222.333/0001-44")
        self.assertEqual(p.cadastrado_por, self.admin)
        self.assertEqual(p.dia_pagamento, 10)
        self.assertEqual(p.lembretes.count(), 4)
        self.assertTrue(LogAuditoria.objects.filter(acao="importacao").exists())
        self.assertTrue(LogAuditoria.objects.filter(acao="criacao", processo=p).exists())

    def test_importa_csv_em_formato_brasileiro(self):
        texto = ("Processo SGD;Contrato;Objeto;Contratada;Início;Vencimento;Valor inicial;Parcela mensal\n"
                 "CSV-1;1/26;Água;Fonte;01/01/2026;31/12/2027;R$ 1.234,56;100,50\n")
        self.enviar(SimpleUploadedFile("carga.csv", ("﻿" + texto).encode("utf-8")))
        p = Processo.objects.get(numero_processo="CSV-1")
        self.assertEqual(p.valor_inicial, D("1234.56"))
        self.assertEqual(p.valor_parcela, D("100.50"))
        self.assertEqual(p.data_inicio, date(2026, 1, 1))

    def test_csv_em_windows_1252_e_virgula(self):
        texto = "Processo SGD,Contrato,Objeto,Contratada,Início,Vencimento,Valor inicial\nW-1,1,Papelaria,Ação,01/01/2026,31/12/2027,100\n"
        self.enviar(SimpleUploadedFile("carga.csv", texto.encode("cp1252")))
        self.assertEqual(Processo.objects.get(numero_processo="W-1").contratada, "Ação")

    def test_tudo_ou_nada(self):
        ruim = list(LINHA_OK)
        ruim[0] = "IMP-2"
        ruim[8] = date(2020, 1, 1)
        resposta = self.enviar(planilha_xlsx([LINHA_OK, ruim]))
        self.assertContains(resposta, "Nada foi importado")
        self.assertContains(resposta, "Linha 3")
        self.assertFalse(Processo.objects.exists())

    def test_numero_repetido_na_planilha_e_no_sistema(self):
        self.assertContains(self.enviar(planilha_xlsx([LINHA_OK, LINHA_OK])), "repetido na planilha")
        vence_em(100, numero_processo="IMP-1")
        self.assertContains(self.enviar(planilha_xlsx([LINHA_OK])), "Já existe um processo")
        self.assertEqual(Processo.objects.count(), 1)

    def test_gestor_com_conta_e_sem_conta(self):
        criar_usuario("gil", nome="Gil Gestor")
        com_login, com_nome, sem_conta = list(LINHA_OK), list(LINHA_OK), list(LINHA_OK)
        com_login[0], com_login[6] = "G-1", "gil"
        com_nome[0], com_nome[6] = "G-2", "gil gestor"
        sem_conta[0], sem_conta[6] = "G-3", "Pessoa Sem Conta"
        self.enviar(planilha_xlsx([com_login, com_nome, sem_conta]))
        self.assertEqual(Processo.objects.get(numero_processo="G-1").gestor_usuario.login, "gil")
        self.assertEqual(Processo.objects.get(numero_processo="G-2").gestor_usuario.login, "gil")
        terceiro = Processo.objects.get(numero_processo="G-3")
        self.assertIsNone(terceiro.gestor_usuario)
        self.assertEqual(terceiro.gestor_nome, "Pessoa Sem Conta")

    def test_arquivos_invalidos(self):
        casos = [
            (SimpleUploadedFile("carga.pdf", b"%PDF-1.7"), "Envie um arquivo .xlsx ou .csv"),
            (SimpleUploadedFile("carga.xlsx", b"nao e excel"), "Não foi possível ler"),
            (SimpleUploadedFile("carga.csv", b"Coluna1;Coluna2\n1;2\n"), "Faltam as colunas"),
            (SimpleUploadedFile("carga.csv", "Processo SGD;Contrato;Objeto;Contratada;Início;Vencimento;Valor inicial\n".encode()), "não tem nenhum processo"),
        ]
        for arquivo, mensagem in casos:
            with self.subTest(arquivo=arquivo.name, mensagem=mensagem):
                self.assertContains(self.enviar(arquivo), mensagem)

    def test_linhas_vazias_sao_ignoradas(self):
        self.enviar(planilha_xlsx([LINHA_OK, [None] * 12]))
        self.assertEqual(Processo.objects.count(), 1)

    def test_modalidade_desconhecida_e_erro(self):
        ruim = list(LINHA_OK)
        ruim[5] = "Leilão"
        self.assertContains(self.enviar(planilha_xlsx([ruim])), "Linha 2")

    def test_so_administrador(self):
        self.client.force_login(criar_usuario())
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.enviar(planilha_xlsx([LINHA_OK])).status_code, 403)
        self.assertEqual(self.client.get("/importar/modelo/").status_code, 403)
        self.assertFalse(Processo.objects.exists())

    def test_modelo_pode_ser_importado_de_volta(self):
        resposta = self.client.get("/importar/modelo/")
        livro = load_workbook(io.BytesIO(resposta.content))
        titulos = [c.value for c in livro["Processos"][1]]
        for titulo, (_, obrigatoria) in importacao.COLUNAS.items():
            self.assertIn(f"{titulo} *" if obrigatoria else titulo, titulos)
        linha = {"Processo SGD *": "M-1", "Contrato *": "1", "Objeto *": "O", "Contratada *": "C",
                 "Início *": date(2026, 1, 1), "Vencimento *": date(2027, 1, 1), "Valor inicial *": 10}
        self.enviar(planilha_xlsx([[linha.get(t) for t in titulos]], titulos))
        self.assertTrue(Processo.objects.filter(numero_processo="M-1").exists())


@override_settings(EMAIL_ATIVO=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ResumoDiarioTests(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.cadastrador = criar_usuario("cadastrador")
        self.hoje = timezone.localdate()

    def rodar(self, **opcoes):
        saida = StringIO()
        call_command("enviar_resumo_diario", stdout=saida, **opcoes)
        return saida.getvalue()

    def _para(self, usuario):
        return [m for m in mail.outbox if m.to == [usuario.email]]

    def test_vai_so_para_o_gestor(self):
        vence_em(5, numero_contrato="C-1", gestor_usuario=self.gestor, cadastrado_por=self.cadastrador)
        self.rodar()
        self.assertEqual(len(self._para(self.gestor)), 1)
        self.assertIn("C-1", self._para(self.gestor)[0].body)
        self.assertEqual(self._para(self.cadastrador), [])
        self.assertEqual(self._para(self.admin), [])

    def test_sem_gestor_com_conta_vai_para_quem_cadastrou(self):
        vence_em(5, numero_contrato="C-2", gestor_nome="Só nome", cadastrado_por=self.cadastrador)
        self.rodar()
        self.assertEqual(len(self._para(self.cadastrador)), 1)

    def test_gestor_desativado_vai_para_quem_cadastrou(self):
        self.gestor.situacao = Usuario.Situacao.INATIVO
        self.gestor.save()
        vence_em(5, numero_contrato="C-3", gestor_usuario=self.gestor, cadastrado_por=self.cadastrador)
        self.rodar()
        self.assertEqual(self._para(self.gestor), [])
        self.assertEqual(len(self._para(self.cadastrador)), 1)

    def test_sem_nenhum_responsavel_vai_para_os_administradores(self):
        vence_em(5, numero_contrato="C-4")
        self.rodar()
        self.assertEqual(len(self._para(self.admin)), 1)

    def test_um_email_por_pessoa_com_todas_as_secoes_e_sem_reais(self):
        p = vence_em(5, numero_contrato="C-5", gestor_usuario=self.gestor, valor_inicial=D("2000000.00"),
                     valor_parcela=D("250000.00"), dia_pagamento=self.hoje.day)
        vence_em(-2, numero_contrato="C-6", gestor_usuario=self.gestor)
        Lembrete.objects.create(processo=p, titulo="Cobrar certidões", data=self.hoje)
        self.rodar()
        emails = self._para(self.gestor)
        self.assertEqual(len(emails), 1)
        corpo = emails[0].body
        self.assertIn("C-5", corpo)
        self.assertIn("C-6", corpo)
        self.assertIn("Cobrar certidões", corpo)
        self.assertIn("Pagamentos a confirmar", corpo)
        self.assertNotIn("R$", corpo)
        self.assertNotIn("250", corpo)

    def test_sem_pendencia_nao_envia(self):
        vence_em(300, gestor_usuario=self.gestor)
        self.rodar()
        self.assertEqual(mail.outbox, [])

    def test_encerrado_e_excluido_ficam_fora(self):
        vence_em(5, situacao="encerrado", gestor_usuario=self.gestor)
        vence_em(5, excluido_em=timezone.now(), gestor_usuario=self.gestor)
        self.rodar()
        self.assertEqual(mail.outbox, [])

    def test_solicitacoes_pendentes_vao_para_o_admin(self):
        criar_usuario("novo", situacao=Usuario.Situacao.PENDENTE)
        self.rodar()
        self.assertIn("Solicitações de cadastro aguardando autorização: 1", self._para(self.admin)[0].body)

    def test_nao_repete_no_mesmo_dia(self):
        vence_em(5, gestor_usuario=self.gestor)
        self.rodar()
        self.assertIn("já foi enviado", self.rodar())
        self.assertEqual(len(mail.outbox), 1)
        self.rodar(forcar=True)
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(EMAIL_ATIVO=False)
    def test_sem_smtp_avisa_e_nao_envia(self):
        vence_em(5, gestor_usuario=self.gestor)
        self.assertIn("não configurado", self.rodar())
        self.assertEqual(mail.outbox, [])

    def test_falha_de_envio_nao_interrompe_os_demais(self):
        vence_em(5, gestor_usuario=self.gestor)
        vence_em(5, gestor_usuario=self.cadastrador)
        with mock.patch("contas.notificacoes.send_mail", side_effect=OSError), \
                self.assertLogs("contas.notificacoes", level="ERROR"):
            self.assertIn("Resumos enviados: 0", self.rodar())

    def test_destinatarios(self):
        p = vence_em(5, gestor_usuario=self.gestor)
        self.assertEqual(resumo.destinatarios(p, [self.admin]), [self.gestor])
