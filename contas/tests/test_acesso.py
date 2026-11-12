"""Fluxos de login, sessão, primeiro acesso e solicitação de cadastro."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from auditoria.models import LogAuditoria
from contas import limites
from contas.models import TentativaAcesso, Usuario

from .auxiliares import SENHA, criar_admin, criar_usuario

GENERICA = "Usuário ou senha incorretos"


class LoginTests(TestCase):
    def setUp(self):
        self.admin = criar_admin()

    def entrar(self, login="admin", senha=SENHA, **extras):
        return self.client.post(reverse("contas:entrar"), {"login": login, "senha": senha, **extras})

    def test_senha_guardada_com_argon2(self):
        self.assertTrue(self.admin.password.startswith("argon2"))

    def test_login_valido_entra_e_registra(self):
        resposta = self.entrar()
        self.assertRedirects(resposta, reverse("contratos:painel"))
        self.admin.refresh_from_db()
        self.assertIsNotNone(self.admin.last_login)
        self.assertTrue(LogAuditoria.objects.filter(acao="login", usuario=self.admin).exists())

    def test_login_ignora_maiusculas_e_espacos(self):
        self.assertRedirects(self.entrar(login="  ADMIN "), reverse("contratos:painel"))

    def test_senha_errada_e_usuario_inexistente_tem_a_mesma_mensagem(self):
        self.assertContains(self.entrar(senha="errada-123"), GENERICA)
        self.assertContains(self.entrar(login="naoexiste"), GENERICA)

    def test_situacoes_so_aparecem_para_quem_acerta_a_senha(self):
        casos = {
            Usuario.Situacao.PENDENTE: "Sua solicitação de cadastro ainda está aguardando a autorização do administrador",
            Usuario.Situacao.RECUSADO: "Sua solicitação foi recusada. Procure o administrador",
            Usuario.Situacao.INATIVO: "Este usuário está desativado",
        }
        for situacao, mensagem in casos.items():
            with self.subTest(situacao=situacao):
                criar_usuario(f"u{situacao}", situacao=situacao)
                resposta = self.entrar(login=f"u{situacao}")
                self.assertContains(resposta, mensagem)
                self.assertNotIn("_auth_user_id", self.client.session)
                errada = self.entrar(login=f"u{situacao}", senha="errada-123")
                self.assertContains(errada, GENERICA)
                self.assertNotContains(errada, mensagem)

    def test_bloqueio_apos_cinco_erros_mesmo_com_senha_certa(self):
        for _ in range(5):
            self.entrar(senha="errada-123")
        resposta = self.entrar()
        self.assertContains(resposta, "Muitas tentativas incorretas")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_bloqueio_e_por_usuario_mais_ip(self):
        for _ in range(5):
            self.entrar(senha="errada-123")
        outro_ip = Client(REMOTE_ADDR="10.0.0.99")
        resposta = outro_ip.post(reverse("contas:entrar"), {"login": "admin", "senha": SENHA})
        self.assertRedirects(resposta, reverse("contratos:painel"), fetch_redirect_response=False)

    def test_bloqueio_expira_em_15_minutos(self):
        for _ in range(5):
            self.entrar(senha="errada-123")
        tentativa = TentativaAcesso.objects.get(chave="login:admin")
        self.assertGreater(tentativa.bloqueado_ate, timezone.now() + timedelta(minutes=14))
        self.assertLessEqual(tentativa.bloqueado_ate, timezone.now() + timedelta(minutes=15))
        TentativaAcesso.objects.update(bloqueado_ate=timezone.now() - timedelta(seconds=1))
        self.assertRedirects(self.entrar(), reverse("contratos:painel"))

    def test_login_certo_zera_as_falhas(self):
        for _ in range(4):
            self.entrar(senha="errada-123")
        self.entrar()
        self.assertFalse(TentativaAcesso.objects.exists())

    def test_redirecionamento_externo_e_ignorado(self):
        resposta = self.client.post(
            reverse("contas:entrar"), {"login": "admin", "senha": SENHA, "next": "https://site-malicioso.example/"}
        )
        self.assertRedirects(resposta, reverse("contratos:painel"))

    def test_next_interno_e_respeitado(self):
        resposta = self.client.post(
            reverse("contas:entrar"), {"login": "admin", "senha": SENHA, "next": reverse("contas:configuracoes")}
        )
        self.assertRedirects(resposta, reverse("contas:configuracoes"))

    def test_csrf_e_exigido(self):
        cliente = Client(enforce_csrf_checks=True)
        resposta = cliente.post(reverse("contas:entrar"), {"login": "admin", "senha": SENHA})
        self.assertContains(resposta, "Formulário expirado", status_code=403)

    def test_paginas_exigem_login(self):
        for nome in ("contratos:painel", "contratos:processos", "contratos:lembretes", "contratos:calendario",
                     "contas:configuracoes", "contas:trocar_senha", "contas:novo_usuario"):
            with self.subTest(pagina=nome):
                resposta = self.client.get(reverse(nome))
                self.assertEqual(resposta.status_code, 302)
                self.assertIn(reverse("contas:entrar"), resposta["Location"])

    def test_sem_login_em_htmx_redireciona_a_pagina_inteira(self):
        resposta = self.client.get(reverse("contas:configuracoes"), headers={"HX-Request": "true"})
        self.assertEqual(resposta.status_code, 204)
        self.assertEqual(resposta["HX-Redirect"], reverse("contas:entrar"))

    def test_sair_exige_post(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("contas:sair")).status_code, 405)
        self.client.post(reverse("contas:sair"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_credito_na_tela_de_login(self):
        self.assertContains(self.client.get(reverse("contas:entrar")), "Moisés de Castro")

    def test_credito_no_rodape_do_sistema(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("contratos:painel")), "Moisés de Castro")

    def test_cabecalhos_de_seguranca(self):
        resposta = self.client.get(reverse("contas:entrar"))
        self.assertIn("default-src 'self'", resposta["Content-Security-Policy"])
        self.assertEqual(resposta["X-Frame-Options"], "DENY")


class SessaoTests(TestCase):
    def setUp(self):
        self.admin = criar_admin()

    def entrar(self, **extras):
        self.client.post(reverse("contas:entrar"), {"login": "admin", "senha": SENHA, **extras})

    def test_sem_manter_termina_ao_fechar_o_navegador(self):
        self.entrar()
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_com_manter_dura_12_horas(self):
        self.entrar(manter="on")
        sessao = self.client.session
        self.assertFalse(sessao.get_expire_at_browser_close())
        self.assertAlmostEqual(sessao.get_expiry_age(), 12 * 3600, delta=60)
        self.assertTrue(sessao["manter_conectado"])

    @override_settings(SESSAO_MANTER_CONECTADO_SEGUNDOS=3 * 3600)
    def test_duracao_do_manter_e_configuravel(self):
        self.entrar(manter="on")
        self.assertAlmostEqual(self.client.session.get_expiry_age(), 3 * 3600, delta=60)

    def _envelhecer(self, segundos):
        sessao = self.client.session
        sessao["ultima_atividade"] -= segundos
        sessao.save()

    def test_expira_apos_duas_horas_paradas(self):
        self.entrar()
        self._envelhecer(2 * 3600 + 1)
        resposta = self.client.get(reverse("contratos:painel"))
        self.assertEqual(resposta.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_atividade_dentro_de_duas_horas_mantem_a_sessao(self):
        self.entrar()
        self._envelhecer(2 * 3600 - 60)
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)

    def test_manter_conectado_nao_expira_por_inatividade(self):
        self.entrar(manter="on")
        sessao = self.client.session
        sessao["ultima_atividade"] = 0
        sessao.save()
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)

    def test_desativar_derruba_sessao_aberta(self):
        servidor = criar_usuario()
        self.client.force_login(servidor)
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)
        Usuario.objects.filter(pk=servidor.pk).update(situacao=Usuario.Situacao.INATIVO)
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 302)

    def test_trocar_senha_derruba_outras_sessoes(self):
        outro_navegador = Client()
        outro_navegador.force_login(self.admin)
        self.client.force_login(self.admin)
        self.client.post(reverse("contas:trocar_senha"),
                         {"atual": SENHA, "senha": "NovaSenha#2026", "senha2": "NovaSenha#2026"})
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)
        self.assertEqual(outro_navegador.get(reverse("contratos:painel")).status_code, 302)


@override_settings(CODIGO_INSTALACAO="CODIGO-CERTO")
class PrimeiroAcessoTests(TestCase):
    dados = {
        "codigo": "CODIGO-CERTO", "nome": "Primeira Pessoa", "login": "primeira",
        "email": "primeira@seplan.to.gov.br", "senha": SENHA, "senha2": SENHA,
    }
    url = "/primeiro-acesso/"

    def test_sem_administrador_login_leva_ao_primeiro_acesso(self):
        self.assertRedirects(self.client.get(reverse("contas:entrar")), self.url)
        self.assertRedirects(self.client.get(reverse("contas:solicitar")), self.url)

    def test_codigo_correto_cria_admin_ativo_e_entra(self):
        self.assertRedirects(self.client.post(self.url, self.dados), reverse("contratos:painel"))
        usuario = Usuario.objects.get(login="primeira")
        self.assertTrue(usuario.e_admin)
        self.assertEqual(self.client.session["_auth_user_id"], str(usuario.pk))

    def test_codigo_errado_nao_cria(self):
        resposta = self.client.post(self.url, {**self.dados, "codigo": "errado"})
        self.assertContains(resposta, "Código de instalação incorreto")
        self.assertFalse(Usuario.objects.exists())

    def test_codigo_errado_cinco_vezes_bloqueia(self):
        for _ in range(5):
            self.client.post(self.url, {**self.dados, "codigo": "errado"})
        resposta = self.client.post(self.url, self.dados)
        self.assertContains(resposta, "Muitas tentativas incorretas")
        self.assertFalse(Usuario.objects.exists())

    @override_settings(CODIGO_INSTALACAO="")
    def test_sem_codigo_configurado_a_tela_so_orienta_o_comando(self):
        resposta = self.client.get(self.url)
        self.assertContains(resposta, "criar_admin")
        self.client.post(self.url, self.dados)
        self.assertFalse(Usuario.objects.exists())

    def test_fecha_depois_do_primeiro_admin(self):
        criar_admin()
        self.assertRedirects(self.client.get(self.url), reverse("contas:entrar"))
        self.client.post(self.url, self.dados)
        self.assertFalse(Usuario.objects.filter(login="primeira").exists())

    def test_nao_reabre_se_o_unico_admin_estiver_desativado(self):
        criar_admin(situacao=Usuario.Situacao.INATIVO)
        self.assertRedirects(self.client.get(self.url), reverse("contas:entrar"))

    def test_senha_fraca_e_recusada(self):
        resposta = self.client.post(self.url, {**self.dados, "senha": "curta", "senha2": "curta"})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Usuario.objects.exists())


class ComandoCriarAdminTests(TestCase):
    def executar(self, senha=SENHA, **opcoes):
        padrao = {"login": "chefe", "nome": "Chefe", "email": "chefe@seplan.to.gov.br"}
        with mock.patch.dict("os.environ", {"ADMIN_SENHA": senha}):
            call_command("criar_admin", stdout=StringIO(), **{**padrao, **opcoes})

    def test_cria_admin_ativo(self):
        self.executar()
        usuario = Usuario.objects.get(login="chefe")
        self.assertTrue(usuario.e_admin)
        self.assertTrue(usuario.check_password(SENHA))
        self.assertTrue(LogAuditoria.objects.filter(acao="criacao", usuario=usuario).exists())

    def test_recusa_senha_fraca_e_login_repetido(self):
        with self.assertRaises(CommandError):
            self.executar(senha="123")
        self.executar()
        with self.assertRaises(CommandError):
            self.executar()

    def test_recusa_outro_dominio_de_email(self):
        with self.assertRaises(CommandError):
            self.executar(email="chefe@gmail.com")


class SolicitacaoTests(TestCase):
    url = "/solicitar-cadastro/"
    dados = {
        "nome": "Maria da Silva", "matricula": "12345", "login": "Maria.Silva", "setor": "Gerência",
        "cargo": "Analista", "email": "Maria.Silva@seplan.to.gov.br", "senha": SENHA, "senha2": SENHA,
        "motivo": "Trabalho",
    }

    def setUp(self):
        self.admin = criar_admin()

    def test_nasce_pendente_como_servidor_e_nao_entra(self):
        self.assertRedirects(self.client.post(self.url, self.dados), reverse("contas:entrar"))
        usuario = Usuario.objects.get(login="maria.silva")
        self.assertEqual(usuario.situacao, Usuario.Situacao.PENDENTE)
        self.assertEqual(usuario.perfil, Usuario.Perfil.SERVIDOR)
        self.assertEqual(usuario.email, "maria.silva@seplan.to.gov.br")
        resposta = self.client.post(reverse("contas:entrar"), {"login": "maria.silva", "senha": SENHA})
        self.assertContains(resposta, "aguardando a autorização do administrador")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_nao_aceita_escolher_perfil_pelo_formulario(self):
        self.client.post(self.url, {**self.dados, "perfil": "admin", "situacao": "ativo"})
        usuario = Usuario.objects.get(login="maria.silva")
        self.assertEqual(usuario.perfil, Usuario.Perfil.SERVIDOR)
        self.assertEqual(usuario.situacao, Usuario.Situacao.PENDENTE)

    def test_email_de_outro_dominio_e_recusado(self):
        resposta = self.client.post(self.url, {**self.dados, "email": "maria@gmail.com"})
        self.assertContains(resposta, "@seplan.to.gov.br")
        self.assertFalse(Usuario.objects.filter(login="maria.silva").exists())

    def test_email_em_dominio_parecido_e_recusado(self):
        resposta = self.client.post(self.url, {**self.dados, "email": "maria@seplan.to.gov.br.exemplo.com"})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(Usuario.objects.filter(login="maria.silva").exists())

    def test_campos_obrigatorios(self):
        for campo in ("nome", "matricula", "login", "setor", "email", "senha", "senha2"):
            with self.subTest(campo=campo):
                self.client.post(self.url, {**self.dados, campo: ""})
                self.assertFalse(Usuario.objects.filter(login="maria.silva").exists())

    def test_senha_minima_de_8_e_confirmacao(self):
        curta = self.client.post(self.url, {**self.dados, "senha": "Ab#1234", "senha2": "Ab#1234"})
        self.assertContains(curta, "8 caracteres")
        diferente = self.client.post(self.url, {**self.dados, "senha2": "Outra#2026"})
        self.assertContains(diferente, "As senhas não conferem")

    def test_login_repetido_nao_diferencia_maiusculas(self):
        criar_usuario("maria.silva")
        self.assertContains(self.client.post(self.url, self.dados), "já existe ou já foi solicitado")

    def test_limite_de_solicitacoes_por_computador(self):
        for numero in range(5):
            self.client.post(self.url, {**self.dados, "login": f"pessoa{numero}"})
        resposta = self.client.post(self.url, {**self.dados, "login": "pessoa6"})
        self.assertContains(resposta, "Muitas solicitações")
        self.assertFalse(Usuario.objects.filter(login="pessoa6").exists())

    def test_senha_nunca_vai_para_a_auditoria(self):
        self.client.post(self.url, self.dados)
        registro = LogAuditoria.objects.get(acao="solicitacao")
        self.assertNotIn("password", registro.depois)
        self.assertNotIn(SENHA, str(registro.depois))

    @override_settings(EMAIL_ATIVO=True)
    def test_com_smtp_admin_recebe_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.dados)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.admin.email])

    @override_settings(EMAIL_ATIVO=False)
    def test_sem_smtp_nao_envia(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, self.dados)
        self.assertEqual(mail.outbox, [])


class LimitesTests(TestCase):
    def test_ip_real_so_e_usado_atras_do_proxy(self):
        requisicao = mock.Mock(headers={"X-Real-IP": "10.1.1.1"}, META={"REMOTE_ADDR": "127.0.0.1"})
        with override_settings(CONFIAR_PROXY=False):
            self.assertEqual(limites.ip_do_cliente(requisicao), "127.0.0.1")
        with override_settings(CONFIAR_PROXY=True):
            self.assertEqual(limites.ip_do_cliente(requisicao), "10.1.1.1")

    def test_falhas_antigas_deixam_de_contar(self):
        for _ in range(4):
            limites.registrar_falha("x", "1.1.1.1", limites.LOGIN)
        TentativaAcesso.objects.update(ultima_falha=timezone.now() - timedelta(minutes=16))
        limites.registrar_falha("x", "1.1.1.1", limites.LOGIN)
        self.assertEqual(limites.segundos_bloqueado("x", "1.1.1.1"), 0)
