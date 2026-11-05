"""Ordem bancária anexada ao pagamento: upload seguro, troca, download protegido e auditoria."""
import shutil
import tempfile
from decimal import Decimal as D
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import regras
from contratos.models import Pagamento, Processo

from .test_modelos import criar_processo

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
PDF2 = b"%PDF-1.7\n2 0 obj\n<<>>\nendobj\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class BaseOb(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        ajuste = override_settings(ARQUIVOS_ROOT=Path(self.pasta))
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.outro = criar_usuario("outro")
        self.hoje = timezone.localdate()
        self.processo = criar_processo(
            data_inicio=self.hoje, data_fim=regras.somar_meses(self.hoje, 8), valor_inicial=D("2000000.00"),
            valor_parcela=D("250000.00"), dia_pagamento=28, gestor_usuario=self.gestor,
        )
        self.mes = regras.parcelas_na_vigencia(self.processo.data_inicio, self.processo.data_fim, 28)[0][0]
        self.url_registrar = reverse("contratos:registrar_pagamento", args=[self.processo.pk, self.mes])
        self.detalhe = reverse("contratos:detalhe", args=[self.processo.pk])
        self.client.force_login(self.gestor)

    def registrar(self, conteudo=None, nome="ob.pdf", **extras):
        dados = {"valor_pago": "250000.00", "data_pagamento": self.hoje.isoformat(), "documento": "OB 123", **extras}
        if conteudo is not None:
            dados["ob"] = SimpleUploadedFile(nome, conteudo)
        return self.client.post(self.url_registrar, dados)

    def anexar(self, pagamento, conteudo=PDF, nome="ob.pdf"):
        return self.client.post(reverse("contratos:anexar_ob", args=[pagamento.pk]),
                                {"ob": SimpleUploadedFile(nome, conteudo)})

    def arquivos_no_disco(self):
        return [p for p in Path(self.pasta).rglob("*") if p.is_file()]


class RegistrarComObTests(BaseOb):
    def test_ob_e_opcional(self):
        self.assertEqual(self.registrar().status_code, 302)
        self.assertFalse(Pagamento.objects.get().ob_arquivo)
        self.assertEqual(self.arquivos_no_disco(), [])
        self.assertNotIn("ob", LogAuditoria.objects.get(acao="pagamento").depois)

    def test_anexa_ao_registrar_com_nome_aleatorio(self):
        self.assertEqual(self.registrar(PDF, "OB Outubro.pdf").status_code, 302)
        pagamento = Pagamento.objects.get()
        self.assertRegex(pagamento.ob_arquivo.name, r"^ob/[0-9a-f]{32}\.pdf$")
        self.assertEqual(pagamento.ob_nome_original, "OB Outubro.pdf")
        self.assertEqual(pagamento.ob_tipo, "application/pdf")
        self.assertEqual(pagamento.ob_tamanho, len(PDF))
        self.assertEqual(pagamento.ob_anexada_por_nome, self.gestor.nome)
        self.assertIsNotNone(pagamento.ob_anexada_em)
        self.assertEqual(LogAuditoria.objects.get(acao="pagamento").depois["ob"], "OB Outubro.pdf")
        with self.assertRaises(ValueError):
            pagamento.ob_arquivo.url  # não existe endereço público

    def test_arquivo_falso_recusa_o_registro_inteiro(self):
        resposta = self.registrar(b"MZ executavel", "ob.pdf")
        self.assertContains(resposta, "PDF, JPG ou PNG válido")
        self.assertContains(resposta, "selecione o arquivo novamente")
        self.assertFalse(Pagamento.objects.exists())
        self.assertEqual(self.arquivos_no_disco(), [])

    def test_formulario_aceita_envio_de_arquivo(self):
        tela = self.client.get(self.url_registrar)
        self.assertContains(tela, 'enctype="multipart/form-data"')
        self.assertContains(tela, 'name="ob"')

    def test_formulario_na_janela_envia_arquivo_pelo_htmx(self):
        tela = self.client.get(self.url_registrar, headers={"HX-Request": "true"})
        self.assertContains(tela, 'hx-encoding="multipart/form-data"')


class AnexarDepoisTests(BaseOb):
    def setUp(self):
        super().setUp()
        self.registrar()
        self.pagamento = Pagamento.objects.get()

    def test_anexa_em_pagamento_ja_registrado(self):
        self.assertContains(self.client.get(self.detalhe), "📎 Anexar OB")
        self.assertRedirects(self.anexar(self.pagamento, PNG, "ob.png"), self.detalhe)
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.ob_tipo, "image/png")
        registro = LogAuditoria.objects.filter(acao="pagamento", descricao__startswith="OB").get()
        self.assertIn("OB anexada", registro.descricao)
        self.assertEqual(registro.depois, {"ob": "ob.png"})
        self.assertEqual(registro.processo_id, self.processo.pk)

    def test_arquivo_e_obrigatorio_mesmo_para_trocar(self):
        url = reverse("contratos:anexar_ob", args=[self.pagamento.pk])
        self.anexar(self.pagamento)
        self.pagamento.refresh_from_db()
        nome = self.pagamento.ob_arquivo.name
        self.assertEqual(self.client.post(url, {"x": "1"}).status_code, 200)
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.ob_arquivo.name, nome)

    def test_recusa_arquivo_invalido(self):
        for conteudo, nome in ((b"<html>", "ob.pdf"), (PDF, "ob.exe"), (PNG, "ob.pdf")):
            with self.subTest(nome=nome):
                self.assertEqual(self.anexar(self.pagamento, conteudo, nome).status_code, 200)
        self.pagamento.refresh_from_db()
        self.assertFalse(self.pagamento.ob_arquivo)
        self.assertEqual(self.arquivos_no_disco(), [])

    def test_trocar_apaga_o_arquivo_anterior_e_audita(self):
        self.anexar(self.pagamento, PDF, "errada.pdf")
        self.assertContains(self.client.get(reverse("contratos:anexar_ob", args=[self.pagamento.pk])), "errada.pdf")
        with self.captureOnCommitCallbacks(execute=True):
            self.anexar(self.pagamento, PDF2, "certa.pdf")
        self.pagamento.refresh_from_db()
        self.assertEqual(self.pagamento.ob_nome_original, "certa.pdf")
        arquivos = self.arquivos_no_disco()
        self.assertEqual(len(arquivos), 1)
        self.assertEqual(arquivos[0].read_bytes(), PDF2)
        registro = LogAuditoria.objects.filter(acao="pagamento", descricao__startswith="OB trocada").get()
        self.assertEqual((registro.antes, registro.depois), ({"ob": "errada.pdf"}, {"ob": "certa.pdf"}))
        self.assertContains(self.client.get(self.detalhe), "errada.pdf → <b>certa.pdf</b>")

    def test_desfazer_apaga_a_ob_e_avisa_antes(self):
        self.anexar(self.pagamento)
        self.assertContains(self.client.get(self.detalhe), "A OB anexada será apagada")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("contratos:desfazer_pagamento", args=[self.pagamento.pk]))
        self.assertFalse(Pagamento.objects.exists())
        self.assertEqual(self.arquivos_no_disco(), [])
        self.assertEqual(LogAuditoria.objects.get(acao="pagamento_desfeito").antes["ob"], "ob.pdf")

    def test_excluir_processo_mantem_o_arquivo(self):
        self.anexar(self.pagamento)
        self.client.force_login(self.admin)
        self.client.post(reverse("contratos:excluir", args=[self.processo.pk]))
        self.assertEqual(len(self.arquivos_no_disco()), 1)

    def test_sem_permissao_nao_anexa_nem_ve_o_botao(self):
        self.client.force_login(self.outro)
        url = reverse("contratos:anexar_ob", args=[self.pagamento.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.anexar(self.pagamento).status_code, 403)
        self.assertEqual(self.arquivos_no_disco(), [])
        tela = self.client.get(self.detalhe)
        self.assertNotContains(tela, "Anexar OB")
        self.assertContains(tela, "OB não anexada")


class AbrirObTests(BaseOb):
    def setUp(self):
        super().setUp()
        self.registrar(PDF, "ob.pdf")
        self.pagamento = Pagamento.objects.get()
        self.url = reverse("contratos:arquivo_ob", args=[self.pagamento.pk])

    def test_quem_consulta_abre_com_cabecalhos_seguros_e_auditoria(self):
        self.client.force_login(self.outro)
        self.assertContains(self.client.get(self.detalhe), "📄 Abrir OB")
        resposta = self.client.get(self.url)
        self.assertEqual(b"".join(resposta.streaming_content), PDF)
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        self.assertEqual(resposta["X-Content-Type-Options"], "nosniff")
        self.assertIn("ob.pdf", resposta["Content-Disposition"])
        self.assertIn("no-store", resposta["Cache-Control"])
        self.assertTrue(LogAuditoria.objects.filter(acao="download", usuario=self.outro,
                                                    processo_id=self.processo.pk).exists())

    def test_sem_login_nao_abre(self):
        self.client.logout()
        resposta = self.client.get(self.url)
        self.assertEqual(resposta.status_code, 302)
        self.assertIn(reverse("contas:entrar"), resposta["Location"])

    def test_processo_excluido_nao_abre(self):
        Processo.objects.filter(pk=self.processo.pk).update(excluido_em=timezone.now())
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_arquivo_sumido_do_disco_da_404(self):
        Path(self.pagamento.ob_arquivo.path).unlink()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_pagamento_sem_ob_da_404(self):
        Pagamento.objects.filter(pk=self.pagamento.pk).update(ob_arquivo="")
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_painel_continua_sem_valores_nem_ob(self):
        tela = self.client.get(reverse("contratos:painel"))
        self.assertNotContains(tela, "R$")
        self.assertNotContains(tela, "Abrir OB")
