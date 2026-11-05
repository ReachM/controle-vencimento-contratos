"""Modelo de dados dos contratos. As regras de cálculo chegam nas Fases 2 a 5.

Dinheiro é sempre DecimalField (nunca ponto flutuante). Ao lado de cada usuário responsável
fica gravado o nome, para o histórico continuar legível se a conta deixar de existir.
"""
import os
import uuid
from decimal import Decimal
from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q

ZERO = Decimal("0.00")


def _dinheiro(rotulo, **opcoes):
    return models.DecimalField(rotulo, max_digits=14, decimal_places=2, **opcoes)


class Configuracao(models.Model):
    """Configuração global: existe uma única linha."""

    PK_UNICA = 1

    dias_critico = models.PositiveSmallIntegerField("crítico (dias)", default=30)
    dias_alerta = models.PositiveSmallIntegerField("alerta (dias)", default=60)
    dias_atencao = models.PositiveSmallIntegerField("atenção (dias)", default=90)
    perc_saldo_baixo = models.PositiveSmallIntegerField(
        "saldo baixo a partir de (% pago)", default=80, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    limite_acrescimo = models.PositiveSmallIntegerField(
        "limite de acréscimo (% do valor inicial)", default=25, validators=[MinValueValidator(1), MaxValueValidator(100)]
    )
    dias_lembretes_auto = models.CharField(
        "lembretes automáticos (dias antes)", max_length=60, default="120,90,60,30",
        validators=[RegexValidator(r"^\s*\d+(\s*[,; ]\s*\d+)*\s*$", "Informe números separados por vírgula.")],
    )
    antecedencia_pagamento = models.PositiveSmallIntegerField(
        "avisar pagamentos com antecedência de (dias)", default=5, validators=[MaxValueValidator(31)]
    )

    ultimo_resumo = models.DateField("último resumo diário enviado", null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "configuração"
        verbose_name_plural = "configurações"

    def __str__(self):
        return "Configurações do sistema"

    def clean(self):
        if not (self.dias_critico < self.dias_alerta < self.dias_atencao):
            raise ValidationError("Os prazos devem ser crescentes: Crítico < Alerta < Atenção.")

    def save(self, *args, **kwargs):
        self.pk = self.PK_UNICA
        super().save(*args, **kwargs)

    @classmethod
    def obter(cls):
        return cls.objects.get_or_create(pk=cls.PK_UNICA)[0]


class ProcessoManager(models.Manager):
    """Por padrão, esconde os processos excluídos."""

    def get_queryset(self):
        return super().get_queryset().filter(excluido_em__isnull=True)

    def editaveis_por(self, usuario):
        """Mesma regra de Processo.pode_editar, para listas."""
        if usuario.e_admin:
            return self.all()
        return self.filter(
            Q(gestor_usuario=usuario) | Q(cadastrado_por=usuario) | Q(editores=usuario)
        ).distinct()


class Processo(models.Model):
    class Modalidade(models.TextChoices):
        PREGAO = "pregao", "Pregão Eletrônico"
        CONCORRENCIA = "concorrencia", "Concorrência"
        DISPENSA = "dispensa", "Dispensa Eletrônica"
        INEXIGIBILIDADE = "inexigibilidade", "Inexigibilidade"
        ADESAO = "adesao", "Adesão a Ata"
        OUTRA = "outra", "Outra"

    class Situacao(models.TextChoices):
        ATIVO = "ativo", "Ativo"
        ENCERRADO = "encerrado", "Encerrado"

    numero_processo = models.CharField("nº do processo (SGD)", max_length=50, db_index=True)
    numero_contrato = models.CharField("nº do contrato", max_length=50)
    objeto = models.TextField("objeto")
    contratada = models.CharField("contratada", max_length=200)
    cnpj = models.CharField("CNPJ", max_length=18, blank=True)
    modalidade = models.CharField("modalidade", max_length=20, choices=Modalidade.choices, default=Modalidade.PREGAO)
    setor = models.CharField("setor responsável", max_length=150, blank=True)

    # Gestor: um usuário do sistema ou, se ele não tiver conta, apenas o nome digitado.
    gestor_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="gestor (usuário)", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="processos_como_gestor",
    )
    gestor_nome = models.CharField("gestor do contrato", max_length=150, blank=True)
    fiscal = models.CharField("fiscal do contrato", max_length=150, blank=True)

    data_inicio = models.DateField("início da vigência")
    data_fim = models.DateField("fim da vigência (vencimento)")
    valor_inicial = _dinheiro("valor inicial do contrato", validators=[MinValueValidator(ZERO)])
    valor_parcela = _dinheiro("valor da parcela mensal", null=True, blank=True, validators=[MinValueValidator(ZERO)])
    dia_pagamento = models.PositiveSmallIntegerField(
        "dia do pagamento", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(31)]
    )
    valor_pago_antes = _dinheiro("valor pago antes do cadastro", default=ZERO, validators=[MinValueValidator(ZERO)])
    situacao = models.CharField("situação", max_length=10, choices=Situacao.choices, default=Situacao.ATIVO)
    observacoes = models.TextField("observações", blank=True)

    # Além do gestor e de quem cadastrou, estas pessoas também podem editar o processo.
    editores = models.ManyToManyField(
        settings.AUTH_USER_MODEL, verbose_name="autorizados a editar", blank=True, related_name="processos_editaveis",
    )

    cadastrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="cadastrado por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="processos_cadastrados",
    )
    cadastrado_por_nome = models.CharField("cadastrado por (nome)", max_length=150, blank=True)
    cadastrado_em = models.DateTimeField("cadastrado em", auto_now_add=True)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name="atualizado por", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    atualizado_por_nome = models.CharField("atualizado por (nome)", max_length=150, blank=True)
    atualizado_em = models.DateTimeField("atualizado em", null=True, blank=True)
    # Exclusão lógica: o registro permanece no banco.
    excluido_em = models.DateTimeField("excluído em", null=True, blank=True)
    excluido_por_nome = models.CharField("excluído por", max_length=150, blank=True)

    objects = ProcessoManager()
    com_excluidos = models.Manager()

    class Meta:
        verbose_name = "processo"
        verbose_name_plural = "processos"
        ordering = ["data_fim"]
        base_manager_name = "com_excluidos"
        constraints = [
            models.CheckConstraint(
                condition=Q(dia_pagamento__isnull=True) | Q(dia_pagamento__range=(1, 31)),
                name="processo_dia_pagamento_valido",
            ),
            models.CheckConstraint(condition=Q(data_fim__gte=F("data_inicio")), name="processo_vigencia_valida"),
        ]

    def __str__(self):
        return f"{self.numero_processo} — Contrato {self.numero_contrato}"

    @property
    def gestor_exibicao(self):
        return self.gestor_usuario.nome if self.gestor_usuario_id else self.gestor_nome

    def pode_gerenciar_editores(self, usuario):
        """Gestor, quem cadastrou e administradores escolhem quem mais pode editar."""
        if not usuario.is_authenticated or not usuario.is_active:
            return False
        return usuario.e_admin or usuario.pk in (self.gestor_usuario_id, self.cadastrado_por_id)

    def pode_editar(self, usuario):
        """A permissão cobre tudo no processo: dados, aditivos, pagamentos, publicações e lembretes."""
        if self.pode_gerenciar_editores(usuario):
            return True
        if not usuario.is_authenticated or not usuario.is_active:
            return False
        # .all() aproveita o prefetch da lista de processos, sem uma consulta por linha.
        return any(editor.pk == usuario.pk for editor in self.editores.all())


class TermoAditivo(models.Model):
    class Tipo(models.TextChoices):
        PRAZO = "prazo", "Prazo"
        VALOR = "valor", "Valor"
        PRAZO_VALOR = "prazo_valor", "Prazo e valor"

    processo = models.ForeignKey(Processo, on_delete=models.PROTECT, related_name="aditivos")
    identificacao = models.CharField("identificação", max_length=60)
    tipo = models.CharField("tipo", max_length=12, choices=Tipo.choices)
    data_assinatura = models.DateField("data de assinatura")
    data_fim_anterior = models.DateField("data de fim anterior", null=True, blank=True)
    nova_data_fim = models.DateField("nova data de fim", null=True, blank=True)
    valor_acrescido = _dinheiro("valor acrescido", default=ZERO, validators=[MinValueValidator(ZERO)])
    descricao = models.TextField("descrição", blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    registrado_por_nome = models.CharField("registrado por", max_length=150, blank=True)
    registrado_em = models.DateTimeField("registrado em", auto_now_add=True)

    class Meta:
        verbose_name = "termo aditivo"
        verbose_name_plural = "termos aditivos"
        ordering = ["data_assinatura", "pk"]

    def __str__(self):
        return f"{self.identificacao} ({self.get_tipo_display()})"


class ArmazenamentoPrivado(FileSystemStorage):
    """Pasta fora da área pública: o download só acontece pela view que exige login."""

    @property
    def base_location(self):
        return settings.ARQUIVOS_ROOT

    @property
    def location(self):
        return os.path.abspath(settings.ARQUIVOS_ROOT)

    def url(self, name):
        raise ValueError("Arquivos privados não têm endereço público.")


def _armazenamento_privado():
    return ArmazenamentoPrivado()


def _caminho_arquivo(instancia, nome):
    # Nome aleatório no disco; o nome original fica em arquivo_nome_original.
    extensao = PurePosixPath(nome).suffix.lower()
    return f"doe/{uuid.uuid4().hex}{extensao}"


def _caminho_ob(instancia, nome):
    # Nome aleatório no disco; o nome original fica em ob_nome_original.
    extensao = PurePosixPath(nome).suffix.lower()
    return f"ob/{uuid.uuid4().hex}{extensao}"


class Pagamento(models.Model):
    processo = models.ForeignKey(Processo, on_delete=models.PROTECT, related_name="pagamentos")
    mes_referencia = models.CharField(
        "mês de referência", max_length=7,
        validators=[RegexValidator(r"^\d{4}-(0[1-9]|1[0-2])$", "Use o formato AAAA-MM.")],
    )
    data_vencimento = models.DateField("data de vencimento")
    valor_pago = _dinheiro("valor pago", validators=[MinValueValidator(Decimal("0.01"))])
    data_pagamento = models.DateField("data do pagamento")
    documento = models.CharField("documento (OB/NL/NE)", max_length=60, blank=True)
    ob_arquivo = models.FileField(
        "ordem bancária", upload_to=_caminho_ob, storage=_armazenamento_privado, blank=True, max_length=255,
    )
    ob_nome_original = models.CharField("nome original da OB", max_length=255, blank=True)
    ob_tipo = models.CharField("tipo do arquivo da OB", max_length=50, blank=True)
    ob_tamanho = models.PositiveIntegerField("tamanho da OB", null=True, blank=True)
    ob_anexada_por_nome = models.CharField("OB anexada por", max_length=150, blank=True)
    ob_anexada_em = models.DateTimeField("OB anexada em", null=True, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    registrado_por_nome = models.CharField("registrado por", max_length=150, blank=True)
    registrado_em = models.DateTimeField("registrado em", auto_now_add=True)

    class Meta:
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"
        ordering = ["mes_referencia"]
        constraints = [
            models.UniqueConstraint(fields=["processo", "mes_referencia"], name="pagamento_mes_unico_por_processo"),
            models.CheckConstraint(condition=Q(valor_pago__gt=0), name="pagamento_valor_positivo"),
        ]

    def __str__(self):
        return f"{self.processo.numero_contrato} — {self.mes_referencia}"


class PublicacaoDOE(models.Model):
    class Referente(models.TextChoices):
        CONTRATO = "contrato", "Contrato original"
        ADITIVO = "aditivo", "Termo aditivo"
        OUTRO = "outro", "Outro"

    class Tipo(models.TextChoices):
        EXTRATO_CONTRATO = "extrato_contrato", "Extrato do contrato"
        EXTRATO_ADITIVO = "extrato_aditivo", "Extrato de termo aditivo"
        APOSTILAMENTO = "apostilamento", "Apostilamento"
        RESCISAO = "rescisao", "Rescisão"
        PORTARIA = "portaria", "Portaria de gestor/fiscal"
        OUTRO = "outro", "Outro"

    processo = models.ForeignKey(Processo, on_delete=models.PROTECT, related_name="publicacoes")
    referente_a = models.CharField("referente a", max_length=10, choices=Referente.choices, default=Referente.CONTRATO)
    aditivo = models.ForeignKey(
        TermoAditivo, verbose_name="aditivo", null=True, blank=True, on_delete=models.SET_NULL, related_name="publicacoes",
    )
    tipo = models.CharField("tipo de publicação", max_length=20, choices=Tipo.choices, default=Tipo.EXTRATO_CONTRATO)
    edicao = models.CharField("edição do Diário Oficial", max_length=60, blank=True)
    data_publicacao = models.DateField("data da publicação")
    pagina = models.CharField("página", max_length=20, blank=True)
    link = models.URLField("link da publicação", blank=True, max_length=500)
    arquivo = models.FileField(
        "arquivo", upload_to=_caminho_arquivo, storage=_armazenamento_privado, blank=True, max_length=255,
    )
    arquivo_nome_original = models.CharField("nome original do arquivo", max_length=255, blank=True)
    arquivo_tipo = models.CharField("tipo do arquivo", max_length=50, blank=True)
    arquivo_tamanho = models.PositiveIntegerField("tamanho do arquivo", null=True, blank=True)
    observacao = models.CharField("observação", max_length=255, blank=True)
    anexado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    anexado_por_nome = models.CharField("anexado por", max_length=150, blank=True)
    anexado_em = models.DateTimeField("anexado em", auto_now_add=True)

    class Meta:
        verbose_name = "publicação no Diário Oficial"
        verbose_name_plural = "publicações no Diário Oficial"
        ordering = ["data_publicacao", "pk"]

    def __str__(self):
        return f"{self.get_tipo_display()} — {self.processo.numero_contrato}"


class Lembrete(models.Model):
    processo = models.ForeignKey(Processo, on_delete=models.PROTECT, related_name="lembretes")
    titulo = models.CharField("o que lembrar", max_length=200)
    data = models.DateField("data", db_index=True)
    detalhes = models.TextField("detalhes", blank=True)
    automatico = models.BooleanField("automático", default=False)
    concluido = models.BooleanField("concluído", default=False)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)

    class Meta:
        verbose_name = "lembrete"
        verbose_name_plural = "lembretes"
        ordering = ["data", "pk"]

    def __str__(self):
        return self.titulo
