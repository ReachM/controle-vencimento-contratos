"""Páginas de erro próprias, em português, com o sistema fora do modo de desenvolvimento."""
from django.test import TestCase, override_settings

from .auxiliares import criar_usuario


@override_settings(DEBUG=False)
class PaginasErroTests(TestCase):
    def test_404_sem_login(self):
        self.assertContains(self.client.get("/nao-existe/"), "Página não encontrada", status_code=404)

    def test_404_com_login(self):
        self.client.force_login(criar_usuario())
        self.assertContains(self.client.get("/nao-existe/"), "Voltar ao início", status_code=404)

    def test_403(self):
        self.client.force_login(criar_usuario())
        self.assertContains(self.client.get("/auditoria/"), "Acesso negado", status_code=403)
