"""Log de auditoria: quem fez o quê, quando e com quais valores."""
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class LogAuditoria(models.Model):
    quando = models.DateTimeField("quando", auto_now_add=True, db_index=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="usuário", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    # O nome fica gravado: o histórico continua legível mesmo se a conta for excluída.
    usuario_nome = models.CharField("nome do usuário", max_length=150, blank=True)
    acao = models.CharField("ação", max_length=30, db_index=True)
    entidade = models.CharField("entidade", max_length=30, db_index=True)
    entidade_id = models.BigIntegerField("identificador", null=True, blank=True)
    processo = models.ForeignKey(
        "contratos.Processo", verbose_name="processo", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="logs",
    )
    descricao = models.CharField("descrição", max_length=255, blank=True)
    antes = models.JSONField("valores antes", null=True, blank=True, encoder=DjangoJSONEncoder)
    depois = models.JSONField("valores depois", null=True, blank=True, encoder=DjangoJSONEncoder)
    ip = models.CharField("IP", max_length=45, blank=True)

    class Meta:
        verbose_name = "registro de auditoria"
        verbose_name_plural = "registros de auditoria"
        ordering = ["-quando", "-pk"]

    def __str__(self):
        return f"{self.quando:%d/%m/%Y %H:%M} {self.usuario_nome} {self.acao} {self.entidade}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise TypeError("Registros de auditoria não podem ser alterados.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Registros de auditoria não podem ser excluídos.")
