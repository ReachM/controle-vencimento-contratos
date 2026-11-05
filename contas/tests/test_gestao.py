"""Autorização de cadastro, gestão de usuários e permissões no servidor."""
from types import SimpleNamespace

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from auditoria.models import LogAuditoria
from contas import servicos
from contas.models import Usuario

from .auxiliares import SENHA, criar_admin, criar_usuario

NOVA = "NovaSenha#2026"


class BaseGestao(TestCase):
    def setUp(self):
        self.admin = criar_admin()
        self.client.force_login(self.admin)


class AutorizacaoTests(BaseGestao):
    def setUp(self):
        super().setUp()
        self.pendente = criar_usuario("pendente", situacao=Usuario.Situacao.PENDENTE)

    def test_painel_e_configuracoes_avisam_o_admin(self):
        self.assertContains(self.client.get(reverse("contratos:painel")), "1 solicitação(ões) de cadastro")
        self.assertContains(self.client.get(reverse("contas:configuracoes")), self.pendente.nome)

    def test_servidor_nao_ve_aviso_nem_lista(self):
        self.client.force_login(criar_usuario("servidor"))
        self.assertNotContains(self.client.get(reverse("contratos:painel")), "solicitação(ões)")
        self.assertNotContains(self.client.get(reverse("contas:configuracoes")), self.pendente.nome)

    def test_autorizar_escolhe_perfil_e_registra_quem(self):
        self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "admin"})
        self.pendente.refresh_from_db()
        self.assertEqual(self.pendente.situacao, Usuario.Situacao.ATIVO)
        self.assertEqual(self.pendente.perfil, Usuario.Perfil.ADMIN)
        self.assertEqual(self.pendente.autorizado_por, self.admin)
        self.assertIsNotNone(self.pendente.autorizado_em)
        registro = LogAuditoria.objects.get(acao="autorizacao")
        self.assertEqual(registro.usuario_nome, self.admin.nome)
        self.assertEqual(registro.antes["situacao"], "pendente")
        self.assertEqual(registro.depois["situacao"], "ativo")

    def test_depois_de_autorizado_consegue_entrar(self):
        self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "servidor"})
        self.client.logout()
        resposta = self.client.post(reverse("contas:entrar"), {"login": "pendente", "senha": SENHA})
        self.assertRedirects(resposta, reverse("contratos:painel"))

    def test_perfil_invalido_e_recusado(self):
        self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "root"})
        self.pendente.refresh_from_db()
        self.assertEqual(self.pendente.situacao, Usuario.Situacao.PENDENTE)

    def test_recusar_registra_quem_e_bloqueia_entrada(self):
        self.client.post(reverse("contas:recusar", args=[self.pendente.pk]))
        self.pendente.refresh_from_db()
        self.assertEqual(self.pendente.situacao, Usuario.Situacao.RECUSADO)
        self.assertEqual(self.pendente.recusado_por, self.admin)
        self.client.logout()
        resposta = self.client.post(reverse("contas:entrar"), {"login": "pendente", "senha": SENHA})
        self.assertContains(resposta, "Sua solicitação foi recusada. Procure o administrador")

    def test_recusado_pode_ser_autorizado_depois(self):
        self.client.post(reverse("contas:recusar", args=[self.pendente.pk]))
        self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "servidor"})
        self.pendente.refresh_from_db()
        self.assertEqual(self.pendente.situacao, Usuario.Situacao.ATIVO)
        self.assertIsNone(self.pendente.recusado_por)

    def test_nao_autoriza_quem_ja_foi_desativado(self):
        inativo = criar_usuario("inativo", situacao=Usuario.Situacao.INATIVO)
        self.client.post(reverse("contas:autorizar", args=[inativo.pk]), {"perfil": "admin"})
        inativo.refresh_from_db()
        self.assertEqual(inativo.situacao, Usuario.Situacao.INATIVO)
        self.assertEqual(inativo.perfil, Usuario.Perfil.SERVIDOR)

    @override_settings(EMAIL_ATIVO=True)
    def test_com_smtp_solicitante_e_avisado(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "servidor"})
        self.assertEqual(mail.outbox[0].to, [self.pendente.email])
        self.assertIn("autorizado", mail.outbox[0].subject)

    @override_settings(EMAIL_ATIVO=True, EMAIL_BACKEND="caminho.que.nao.existe")
    def test_falha_no_email_nao_impede_a_autorizacao(self):
        with self.assertLogs("contas.notificacoes", level="ERROR"), self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("contas:autorizar", args=[self.pendente.pk]), {"perfil": "servidor"})
        self.pendente.refresh_from_db()
        self.assertEqual(self.pendente.situacao, Usuario.Situacao.ATIVO)


class PermissoesTests(BaseGestao):
    def test_servidor_recebe_403_em_toda_acao_de_admin(self):
        alvo = criar_usuario("alvo", situacao=Usuario.Situacao.PENDENTE)
        self.client.force_login(criar_usuario("servidor"))
        acoes = [
            ("post", "contas:autorizar", [alvo.pk]), ("post", "contas:recusar", [alvo.pk]),
            ("post", "contas:situacao", [alvo.pk]), ("post", "contas:perfil", [alvo.pk]),
            ("post", "contas:excluir", [alvo.pk]), ("post", "contas:redefinir_senha", [alvo.pk]),
            ("get", "contas:redefinir_senha", [alvo.pk]), ("get", "contas:novo_usuario", []),
            ("post", "contas:novo_usuario", []),
        ]
        for metodo, nome, args in acoes:
            with self.subTest(acao=nome, metodo=metodo):
                resposta = getattr(self.client, metodo)(reverse(nome, args=args), {"perfil": "admin"})
                self.assertEqual(resposta.status_code, 403)
        alvo.refresh_from_db()
        self.assertEqual(alvo.situacao, Usuario.Situacao.PENDENTE)

    def test_acoes_exigem_post(self):
        alvo = criar_usuario("alvo")
        for nome in ("contas:autorizar", "contas:recusar", "contas:situacao", "contas:perfil", "contas:excluir"):
            with self.subTest(acao=nome):
                self.assertEqual(self.client.get(reverse(nome, args=[alvo.pk])).status_code, 405)


class ProtecaoUltimoAdminTests(BaseGestao):
    def test_nao_altera_a_si_mesmo(self):
        for nome in ("contas:situacao", "contas:perfil"):
            with self.subTest(acao=nome):
                self.client.post(reverse(nome, args=[self.admin.pk]))
                self.admin.refresh_from_db()
                self.assertTrue(self.admin.e_admin)

    def test_desativar_outro_admin_e_permitido_quando_sobra_um(self):
        segundo = criar_admin("segundo")
        self.client.post(reverse("contas:situacao", args=[segundo.pk]))
        segundo.refresh_from_db()
        self.assertEqual(segundo.situacao, Usuario.Situacao.INATIVO)

    def test_regra_bloqueia_a_remocao_do_ultimo_admin_ativo(self):
        # Requisição de outra conta contra o único admin ativo: a regra no servidor barra.
        requisicao = SimpleNamespace(user=criar_usuario("terceiro"), META={"REMOTE_ADDR": ""}, headers={})
        with self.assertRaises(servicos.RegraUsuario):
            servicos.alternar_situacao(requisicao, self.admin.pk)
        with self.assertRaises(servicos.RegraUsuario):
            servicos.trocar_perfil(requisicao, self.admin.pk)
        self.assertTrue(Usuario.objects.get(pk=self.admin.pk).e_admin)


class GestaoUsuariosTests(BaseGestao):
    dados = {
        "nome": "João Direto", "matricula": "999", "login": "joao", "setor": "TI", "cargo": "",
        "email": "joao@seplan.to.gov.br", "perfil": "servidor", "senha": SENHA, "senha2": SENHA,
    }

    def test_cadastro_direto_ativo_e_com_troca_obrigatoria(self):
        self.client.post(reverse("contas:novo_usuario"), self.dados)
        joao = Usuario.objects.get(login="joao")
        self.assertEqual(joao.situacao, Usuario.Situacao.ATIVO)
        self.assertEqual(joao.autorizado_por, self.admin)
        self.assertTrue(joao.deve_trocar_senha)

    def test_troca_obrigatoria_bloqueia_o_resto_ate_trocar(self):
        self.client.post(reverse("contas:novo_usuario"), self.dados)
        self.client.logout()
        self.client.post(reverse("contas:entrar"), {"login": "joao", "senha": SENHA})
        self.assertRedirects(self.client.get(reverse("contratos:painel")), reverse("contas:trocar_senha"))
        self.client.post(reverse("contas:trocar_senha"), {"atual": SENHA, "senha": NOVA, "senha2": NOVA})
        self.assertEqual(self.client.get(reverse("contratos:painel")).status_code, 200)
        self.assertFalse(Usuario.objects.get(login="joao").deve_trocar_senha)

    def test_troca_obrigatoria_ainda_permite_sair(self):
        self.client.post(reverse("contas:novo_usuario"), self.dados)
        self.client.logout()
        self.client.post(reverse("contas:entrar"), {"login": "joao", "senha": SENHA})
        self.assertRedirects(self.client.post(reverse("contas:sair")), reverse("contas:entrar"))

    def test_redefinir_senha_exige_troca_e_derruba_sessao(self):
        alvo = criar_usuario("alvo")
        sessao_alvo = self.client_class()
        sessao_alvo.force_login(alvo)
        self.client.post(reverse("contas:redefinir_senha", args=[alvo.pk]), {"senha": NOVA, "senha2": NOVA})
        alvo.refresh_from_db()
        self.assertTrue(alvo.check_password(NOVA))
        self.assertTrue(alvo.deve_trocar_senha)
        self.assertEqual(sessao_alvo.get(reverse("contratos:painel")).status_code, 302)

    def test_auditoria_de_senha_nao_guarda_a_senha(self):
        alvo = criar_usuario("alvo")
        self.client.post(reverse("contas:redefinir_senha", args=[alvo.pk]), {"senha": NOVA, "senha2": NOVA})
        registro = LogAuditoria.objects.get(acao="senha")
        self.assertIsNone(registro.antes)
        self.assertIsNone(registro.depois)

    def test_trocar_senha_exige_a_atual_e_minimo_de_8(self):
        url = reverse("contas:trocar_senha")
        errada = self.client.post(url, {"atual": "errada", "senha": NOVA, "senha2": NOVA})
        self.assertContains(errada, "senha atual está incorreta")
        self.assertContains(self.client.post(url, {"atual": SENHA, "senha": "Ab#12", "senha2": "Ab#12"}), "8 caracteres")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(SENHA))

    def test_janela_htmx_redireciona_ao_concluir_e_mantem_erros_na_janela(self):
        cabecalho = {"HX-Request": "true"}
        url = reverse("contas:novo_usuario")
        self.assertNotContains(self.client.get(url, headers=cabecalho), "<html")
        com_erro = self.client.post(url, {**self.dados, "senha2": "diferente"}, headers=cabecalho)
        self.assertContains(com_erro, "As senhas não conferem")
        concluido = self.client.post(url, self.dados, headers=cabecalho)
        self.assertEqual(concluido.status_code, 204)
        self.assertEqual(concluido["HX-Redirect"], reverse("contas:configuracoes"))

    def test_url_da_janela_aberta_direto_vira_pagina_completa(self):
        self.assertContains(self.client.get(reverse("contas:novo_usuario")), "<html")

    def test_exclusao_so_de_recusados_e_auditada(self):
        ativo = criar_usuario("ativo")
        recusado = criar_usuario("recusado", situacao=Usuario.Situacao.RECUSADO)
        self.client.post(reverse("contas:excluir", args=[ativo.pk]))
        self.assertTrue(Usuario.objects.filter(pk=ativo.pk).exists())
        self.client.post(reverse("contas:excluir", args=[recusado.pk]))
        self.assertFalse(Usuario.objects.filter(pk=recusado.pk).exists())
        self.assertEqual(LogAuditoria.objects.get(acao="exclusao").antes["login"], "recusado")

    def test_conteudo_digitado_e_escapado_na_tela(self):
        criar_usuario("xss", situacao=Usuario.Situacao.PENDENTE, nome="<script>alert(1)</script>")
        resposta = self.client.get(reverse("contas:configuracoes"))
        self.assertNotContains(resposta, "<script>alert(1)</script>")
        self.assertContains(resposta, "&lt;script&gt;alert(1)&lt;/script&gt;")
