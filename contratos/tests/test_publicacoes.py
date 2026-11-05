"""Publicações do Diário Oficial: upload seguro, download protegido e avisos documentais."""
import shutil
import tempfile
from datetime import date
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas.tests.auxiliares import criar_admin, criar_usuario
from contratos import arquivos, regras
from contratos.models import Configuracao, Processo, PublicacaoDOE, TermoAditivo

from .test_telas import vence_em

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPG = b"\xff\xd8\xff\xe0" + b"0" * 20


class BasePublicacao(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        ajuste = override_settings(ARQUIVOS_ROOT=Path(self.pasta))
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.admin = criar_admin()
        self.gestor = criar_usuario("gestor")
        self.outro = criar_usuario("outro")
        self.processo = vence_em(200, gestor_usuario=self.gestor)
        self.url = reverse("contratos:nova_publicacao", args=[self.processo.pk])
        self.client.force_login(self.gestor)

    def enviar(self, conteudo=PDF, nome="extrato.pdf", **campos):
        dados = {"referencia": "contrato", "tipo": "extrato_contrato", "edicao": "DOE nº 6.700",
                 "data_publicacao": timezone.localdate().isoformat(), "pagina": "34", "link": "", "observacao": "",
                 **campos}
        if conteudo is not None:
            dados["arquivo"] = SimpleUploadedFile(nome, conteudo)
        return self.client.post(self.url, dados)

    def arquivos_no_disco(self):
        return [p for p in Path(self.pasta).rglob("*") if p.is_file()]


class UploadTests(BasePublicacao):
    def test_anexa_pdf_com_nome_aleatorio_fora_da_pasta_publica(self):
        self.assertEqual(self.enviar().status_code, 302)
        pub = PublicacaoDOE.objects.get()
        self.assertEqual(pub.arquivo_nome_original, "extrato.pdf")
        self.assertEqual(pub.arquivo_tipo, "application/pdf")
        self.assertEqual(pub.arquivo_tamanho, len(PDF))
        self.assertEqual(pub.anexado_por_nome, self.gestor.nome)
        self.assertNotIn("extrato", pub.arquivo.name)
        self.assertRegex(pub.arquivo.name, r"^doe/[0-9a-f]{32}\.pdf$")
        self.assertEqual(len(self.arquivos_no_disco()), 1)
        with self.assertRaises(ValueError):
            pub.arquivo.url  # não existe endereço público

    def test_aceita_jpg_e_png(self):
        self.assertEqual(self.enviar(JPG, "a.jpeg").status_code, 302)
        self.assertEqual(self.enviar(PNG, "b.PNG").status_code, 302)
        self.assertEqual(sorted(PublicacaoDOE.objects.values_list("arquivo_tipo", flat=True)), ["image/jpeg", "image/png"])

    def test_recusa_conteudo_falso_e_tipos_nao_permitidos(self):
        casos = [
            (b"MZ executavel", "virus.pdf"),
            (b"<html><script>alert(1)</script>", "pagina.pdf"),
            (b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', "imagem.svg"),
            (PDF, "extrato.exe"),
            (PDF, "extrato.html"),
            (PNG, "foto.pdf"),
        ]
        for conteudo, nome in casos:
            with self.subTest(nome=nome):
                self.assertEqual(self.enviar(conteudo, nome).status_code, 200)
        self.assertFalse(PublicacaoDOE.objects.exists())
        self.assertEqual(self.arquivos_no_disco(), [])

    def test_recusa_acima_de_20_mb(self):
        grande = SimpleUploadedFile("g.pdf", PDF)
        grande.size = arquivos.TAMANHO_MAXIMO + 1
        with self.assertRaisesMessage(Exception, "máximo de 20 MB"):
            arquivos.validar_arquivo(grande)
        no_limite = SimpleUploadedFile("g.pdf", PDF)
        no_limite.size = arquivos.TAMANHO_MAXIMO
        self.assertEqual(arquivos.validar_arquivo(no_limite), "application/pdf")

    def test_nome_com_caminho_e_limpo(self):
        self.assertEqual(arquivos.nome_seguro("../../etc/passwd.pdf"), "passwd.pdf")
        self.assertEqual(arquivos.nome_seguro("C:\\\\pasta\\\\doe.pdf"), "doe.pdf")

    def test_exige_arquivo_link_ou_edicao(self):
        resposta = self.enviar(None, edicao="")
        self.assertContains(resposta, "Anexe o arquivo, informe o link ou a edição")
        self.assertEqual(self.enviar(None).status_code, 302)  # só a edição já basta

    def test_link_recebe_https_e_recusa_outros_esquemas(self):
        self.enviar(None, link="diariooficial.to.gov.br/6700.pdf")
        self.assertEqual(PublicacaoDOE.objects.get().link, "https://diariooficial.to.gov.br/6700.pdf")
        for link in ("javascript:alert(1)", "ftp://x.gov.br/a.pdf", "file:///etc/passwd"):
            with self.subTest(link=link):
                self.assertEqual(self.enviar(None, link=link).status_code, 200)
        self.assertEqual(PublicacaoDOE.objects.count(), 1)

    def test_referente_a_aditivo(self):
        aditivo = TermoAditivo.objects.create(processo=self.processo, identificacao="1º Termo", tipo="valor",
                                              data_assinatura=date(2026, 1, 1))
        self.enviar(referencia=f"a{aditivo.pk}", tipo="extrato_aditivo")
        pub = PublicacaoDOE.objects.get()
        self.assertEqual(pub.referente_a, "aditivo")
        self.assertEqual(pub.aditivo, aditivo)

    def test_nao_aceita_aditivo_de_outro_processo(self):
        outro_processo = vence_em(100)
        alheio = TermoAditivo.objects.create(processo=outro_processo, identificacao="X", tipo="valor",
                                             data_assinatura=date(2026, 1, 1))
        self.assertEqual(self.enviar(referencia=f"a{alheio.pk}").status_code, 200)
        self.assertFalse(PublicacaoDOE.objects.exists())

    def test_sugere_o_documento_que_falta(self):
        self.assertEqual(self.client.get(self.url).context["form"].initial["referencia"], "contrato")
        self.enviar()
        aditivo = TermoAditivo.objects.create(processo=self.processo, identificacao="1º", tipo="valor",
                                              data_assinatura=date(2026, 1, 1))
        inicial = self.client.get(self.url).context["form"].initial
        self.assertEqual(inicial["referencia"], f"a{aditivo.pk}")
        self.assertEqual(inicial["tipo"], "extrato_aditivo")

    def test_auditoria(self):
        self.enviar()
        registro = LogAuditoria.objects.get(acao="publicacao")
        self.assertEqual(registro.processo_id, self.processo.pk)
        self.assertEqual(registro.depois["arquivo"], "extrato.pdf")


class DownloadTests(BasePublicacao):
    def setUp(self):
        super().setUp()
        self.enviar()
        self.pub = PublicacaoDOE.objects.get()
        self.download = reverse("contratos:arquivo_publicacao", args=[self.pub.pk])

    def test_usuario_logado_baixa_com_cabecalhos_seguros(self):
        self.client.force_login(self.outro)  # todos consultam
        resposta = self.client.get(self.download)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(b"".join(resposta.streaming_content), PDF)
        self.assertEqual(resposta["Content-Type"], "application/pdf")
        self.assertEqual(resposta["X-Content-Type-Options"], "nosniff")
        self.assertIn("extrato.pdf", resposta["Content-Disposition"])
        self.assertIn("no-store", resposta["Cache-Control"])
        self.assertTrue(LogAuditoria.objects.filter(acao="download", usuario=self.outro).exists())

    def test_sem_login_nao_baixa(self):
        self.client.logout()
        resposta = self.client.get(self.download)
        self.assertEqual(resposta.status_code, 302)
        self.assertIn(reverse("contas:entrar"), resposta["Location"])

    def test_processo_excluido_nao_baixa(self):
        Processo.objects.filter(pk=self.processo.pk).update(excluido_em=timezone.now())
        self.assertEqual(self.client.get(self.download).status_code, 404)

    def test_arquivo_sumido_do_disco_da_404(self):
        Path(self.pub.arquivo.path).unlink()
        self.assertEqual(self.client.get(self.download).status_code, 404)

    def test_sem_arquivo_da_404(self):
        self.enviar(None)
        sem_arquivo = PublicacaoDOE.objects.exclude(pk=self.pub.pk).get()
        url = reverse("contratos:arquivo_publicacao", args=[sem_arquivo.pk])
        self.assertEqual(self.client.get(url).status_code, 404)


class PermissaoPublicacaoTests(BasePublicacao):
    def test_sem_permissao_nao_anexa(self):
        self.client.force_login(self.outro)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.enviar().status_code, 403)
        self.assertEqual(self.arquivos_no_disco(), [])

    def test_excluir_so_administrador_e_apaga_o_arquivo(self):
        self.enviar()
        pub = PublicacaoDOE.objects.get()
        url = reverse("contratos:excluir_publicacao", args=[pub.pk])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(len(self.arquivos_no_disco()), 1)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url)
        self.assertFalse(PublicacaoDOE.objects.exists())
        self.assertEqual(self.arquivos_no_disco(), [])
        self.assertEqual(LogAuditoria.objects.filter(acao="publicacao").count(), 2)

    def test_excluir_processo_mantem_o_arquivo(self):
        self.enviar()
        self.client.force_login(self.admin)
        self.client.post(reverse("contratos:excluir", args=[self.processo.pk]))
        self.assertEqual(len(self.arquivos_no_disco()), 1)


class AvisosDocumentaisTests(BasePublicacao):
    def setUp(self):
        super().setUp()
        self.config = Configuracao.obter()
        self.hoje = timezone.localdate()

    def _codigos(self, processo=None):
        processo = processo or Processo.objects.get(pk=self.processo.pk)
        return [r.codigo for r in regras.recomendacoes(processo, self.config, self.hoje)]

    def _aditivo(self, nome="1º Termo"):
        return TermoAditivo.objects.create(processo=self.processo, identificacao=nome, tipo="valor",
                                           data_assinatura=date(2026, 1, 1))

    def test_extrato_nao_anexado_ate_anexar(self):
        self.assertIn("extrato_nao_anexado", self._codigos())
        self.enviar()
        self.assertNotIn("extrato_nao_anexado", self._codigos())

    def test_aditivo_sem_publicacao_ate_anexar(self):
        aditivo = self._aditivo()
        self.assertIn("aditivo_sem_publicacao", self._codigos())
        self.enviar(referencia=f"a{aditivo.pk}")
        self.assertNotIn("aditivo_sem_publicacao", self._codigos())

    def test_avisos_documentais_nao_colocam_na_lista_de_atencao(self):
        self._aditivo()
        processo = Processo.objects.get(pk=self.processo.pk)
        recomendacoes = regras.recomendacoes(processo, self.config, self.hoje)
        self.assertTrue(recomendacoes and all(r.documental for r in recomendacoes))
        self.assertFalse(regras.precisa_atencao(processo, self.config, self.hoje))
        painel = self.client.get(reverse("contratos:painel"))
        self.assertEqual(painel.context["atencao"], [])

    def test_encerrado_nao_avisa(self):
        Processo.objects.filter(pk=self.processo.pk).update(situacao="encerrado")
        self.assertEqual(self._codigos(), [])

    def test_status_na_tabela_de_aditivos(self):
        aditivo = self._aditivo()
        detalhe = reverse("contratos:detalhe", args=[self.processo.pk])
        self.assertContains(self.client.get(detalhe), f"?ref=a{aditivo.pk}")
        self.enviar(referencia=f"a{aditivo.pk}", tipo="extrato_aditivo")
        tela = self.client.get(detalhe)
        self.assertContains(tela, "Publicado")
        self.assertNotContains(tela, f"?ref=a{aditivo.pk}")

    def test_excluir_aditivo_mantem_a_publicacao_como_outro(self):
        aditivo = self._aditivo()
        self.enviar(referencia=f"a{aditivo.pk}")
        self.client.force_login(self.admin)
        self.client.post(reverse("contratos:excluir_aditivo", args=[aditivo.pk]))
        pub = PublicacaoDOE.objects.get()
        self.assertEqual(pub.referente_a, "outro")
        self.assertIsNone(pub.aditivo)
