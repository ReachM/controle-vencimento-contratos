"""Formulários de processos."""
import re
from datetime import timedelta

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone

from contas.models import Usuario

from . import arquivos, regras
from .models import Configuracao, Lembrete, Pagamento, Processo, PublicacaoDOE, TermoAditivo

_FORMATO_DATA = "%Y-%m-%d"

SUGESTOES_LEMBRETE = [
    "Verificar necessidade de termo aditivo de prazo",
    "Verificar saldo para termo aditivo de valor",
    "Solicitar manifestação de interesse da contratada",
    "Solicitar certidões de regularidade",
    "Enviar minuta para análise jurídica",
    "Conferir publicação no Diário Oficial",
]


def _campo_data(rotulo, required=True):
    return forms.DateField(
        label=rotulo,
        required=required,
        input_formats=[_FORMATO_DATA, "%d/%m/%Y"],
        widget=forms.DateInput(format=_FORMATO_DATA, attrs={"type": "date"}),
    )


def _usuarios_ativos():
    return Usuario.objects.filter(situacao=Usuario.Situacao.ATIVO).order_by("nome")


class ProcessoForm(forms.ModelForm):
    data_inicio = _campo_data("Início da vigência")
    data_fim = _campo_data("Fim da vigência (vencimento)")
    confirmar_duplicado = forms.BooleanField(
        label="Já conferi: cadastrar mesmo com o número repetido", required=False, widget=forms.CheckboxInput,
    )
    criar_lembretes = forms.BooleanField(required=False, initial=True)
    campos_largos = {"objeto", "observacoes", "confirmar_duplicado", "criar_lembretes"}

    class Meta:
        model = Processo
        fields = [
            "numero_processo", "numero_contrato", "objeto", "contratada", "cnpj", "modalidade", "setor",
            "data_inicio", "data_fim", "dia_pagamento", "valor_inicial", "valor_parcela", "valor_pago_antes",
            "gestor_usuario", "gestor_nome", "fiscal", "observacoes",
        ]
        widgets = {
            "numero_processo": forms.TextInput(attrs={"placeholder": "2025/27000/000000"}),
            "numero_contrato": forms.TextInput(attrs={"placeholder": "000/2025"}),
            "objeto": forms.Textarea(attrs={"rows": 3}),
            "cnpj": forms.TextInput(attrs={"placeholder": "00.000.000/0000-00"}),
            "dia_pagamento": forms.NumberInput(attrs={"min": 1, "max": 31, "placeholder": "Ex.: 10"}),
            "valor_inicial": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "valor_parcela": forms.NumberInput(attrs={"step": "0.01", "min": "0", "placeholder": "Ex.: valor anual ÷ 12"}),
            "valor_pago_antes": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "observacoes": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {
            "valor_inicial": "Valor inicial do contrato (R$)",
            "valor_parcela": "Valor da parcela mensal (R$)",
            "valor_pago_antes": "Valor já pago antes do cadastro (R$)",
            "dia_pagamento": "Dia do pagamento (todo mês)",
            "gestor_usuario": "Gestor do contrato",
            "gestor_nome": "Nome do gestor, se não tiver conta",
        }
        help_texts = {
            "dia_pagamento": "Se o mês tiver menos dias, considera o último dia do mês.",
            "valor_parcela": "Cada pagamento registrado é subtraído do valor total do contrato.",
            "valor_pago_antes": "Pagamentos feitos antes de o processo entrar no sistema.",
        }

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        if self.instance.pk:
            del self.fields["criar_lembretes"]
        else:
            dias = regras.dias_lembretes(Configuracao.obter().dias_lembretes_auto)
            self.fields["criar_lembretes"].label = (
                f"Criar lembretes automáticos antes do vencimento ({', '.join(map(str, dias))} dias)"
            )
        # Valor inicial entra no POST como obrigatório; nos demais, o padrão do modelo já resolve.
        self.fields["valor_pago_antes"].required = False

        gestor = self.fields["gestor_usuario"]
        ativos = _usuarios_ativos()
        atual = self.instance.gestor_usuario_id
        if atual:  # mantém um gestor que tenha sido desativado depois
            ativos = (ativos | Usuario.objects.filter(pk=atual)).order_by("nome")
        gestor.queryset = ativos
        gestor.empty_label = "— Gestor sem conta no sistema —"
        gestor.label_from_instance = lambda u: u.nome

        # Quem é só autorizado a editar não troca o gestor: isso lhe daria o poder de escolher editores.
        if self.instance.pk and not self.instance.pode_gerenciar_editores(usuario):
            gestor.disabled = True
            self.fields["gestor_nome"].disabled = True
            gestor.help_text = "Só o gestor, quem cadastrou ou um administrador pode alterar."

    @property
    def tem_aviso_duplicado(self):
        return self.is_bound and "confirmar_duplicado" in self.errors

    def clean_cnpj(self):
        """Aceita o CNPJ numérico e o alfanumérico. Com ou sem pontuação, grava no formato padrão."""
        cnpj = self.cleaned_data.get("cnpj", "").strip().upper()
        if not cnpj:
            return ""
        limpo = re.sub(r"[./\-\s]", "", cnpj)
        if not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", limpo):
            raise forms.ValidationError("Informe o CNPJ completo. Ex.: 00.000.000/0000-00")
        return f"{limpo[:2]}.{limpo[2:5]}.{limpo[5:8]}/{limpo[8:12]}-{limpo[12:]}"

    def clean_valor_pago_antes(self):
        return self.cleaned_data.get("valor_pago_antes") or 0

    def clean_valor_parcela(self):
        return self.cleaned_data.get("valor_parcela") or None

    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get("data_inicio"), dados.get("data_fim")
        if inicio and fim and fim < inicio:
            self.add_error("data_fim", "O fim da vigência não pode ser anterior ao início.")

        if dados.get("gestor_usuario"):
            dados["gestor_nome"] = ""

        numero = (dados.get("numero_processo") or "").strip()
        if numero and not dados.get("confirmar_duplicado"):
            repetidos = Processo.objects.filter(numero_processo__iexact=numero).exclude(pk=self.instance.pk)
            if repetidos.exists():
                self.add_error(
                    "confirmar_duplicado",
                    "Já existe um processo com esse número. Marque esta opção para cadastrar mesmo assim.",
                )
        return dados


class EditoresForm(forms.Form):
    editores = forms.ModelMultipleChoiceField(
        label="Autorizados a editar", queryset=Usuario.objects.none(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, processo, **kwargs):
        super().__init__(*args, **kwargs)
        # Gestor, quem cadastrou e administradores já podem editar; não precisam aparecer aqui.
        candidatos = (
            _usuarios_ativos()
            .filter(perfil=Usuario.Perfil.SERVIDOR)
            .exclude(pk__in=[pk for pk in (processo.gestor_usuario_id, processo.cadastrado_por_id) if pk])
        )
        campo = self.fields["editores"]
        campo.queryset = candidatos
        campo.label_from_instance = lambda u: f"{u.nome} ({u.setor})" if u.setor else u.nome
        campo.initial = processo.editores.all()


class ConfiguracaoForm(forms.ModelForm):
    campos_largos = {"dias_lembretes_auto"}

    class Meta:
        model = Configuracao
        fields = ["dias_critico", "dias_alerta", "dias_atencao", "perc_saldo_baixo", "limite_acrescimo",
                  "dias_lembretes_auto", "antecedencia_pagamento"]
        help_texts = {
            "dias_atencao": "A partir daqui o processo entra na lista de atenção.",
            "limite_acrescimo": "Referência: art. 125 da Lei 14.133/2021.",
            "dias_lembretes_auto": "Separados por vírgula. Ex.: 120,90,60,30. Vale para os próximos lembretes gerados.",
        }

    def clean_dias_critico(self):
        valor = self.cleaned_data["dias_critico"]
        if valor < 1:
            raise ValidationError("Informe pelo menos 1 dia.")
        return valor

    def clean_dias_lembretes_auto(self):
        texto = self.cleaned_data["dias_lembretes_auto"]
        if not regras.dias_lembretes(texto):
            raise ValidationError("Informe ao menos um número de dias maior que zero.")
        return texto


class ImportarForm(forms.Form):
    arquivo = forms.FileField(
        label="Planilha (.xlsx ou .csv, até 5 MB)", widget=forms.FileInput(attrs={"accept": ".xlsx,.csv"}),
    )


class AditivoForm(forms.ModelForm):
    data_assinatura = _campo_data("Data de assinatura")
    nova_data_fim = _campo_data("Nova data de vencimento *", required=False)
    regerar_lembretes = forms.BooleanField(
        label="Recriar lembretes automáticos para a nova vigência", required=False, initial=True,
    )
    confirmar_data = forms.BooleanField(
        label="Já conferi: registrar mesmo assim", required=False, widget=forms.CheckboxInput,
    )
    campos_largos = {"descricao", "regerar_lembretes"}

    class Meta:
        model = TermoAditivo
        fields = ["identificacao", "tipo", "data_assinatura", "nova_data_fim", "valor_acrescido", "descricao"]
        widgets = {
            "valor_acrescido": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "descricao": forms.Textarea(attrs={
                "rows": 3, "placeholder": "Ex.: Prorrogação por 12 meses, conforme art. 107 da Lei 14.133/2021.",
            }),
        }
        labels = {"valor_acrescido": "Valor acrescido (R$) *", "descricao": "Descrição / justificativa"}

    def __init__(self, *args, processo, **kwargs):
        super().__init__(*args, **kwargs)
        self.processo = processo
        self.fields["tipo"].choices = [
            ("prazo", "Prazo (prorrogação)"), ("valor", "Valor (acréscimo)"), ("prazo_valor", "Prazo e valor"),
        ]
        self.fields["valor_acrescido"].required = False
        self.fields["valor_acrescido"].initial = None
        self.fields["nova_data_fim"].help_text = "Atualiza automaticamente a vigência do contrato."
        if not self.is_bound:
            self.initial.update({
                "identificacao": f"{processo.aditivos.count() + 1}º Termo Aditivo",
                "data_assinatura": timezone.localdate(),
                "nova_data_fim": regras.somar_meses(processo.data_fim, 12),
            })

    @property
    def tem_aviso_data(self):
        return self.is_bound and "confirmar_data" in self.errors

    def clean(self):
        dados = super().clean()
        tipo = dados.get("tipo")
        if tipo in regras.TIPOS_COM_PRAZO:
            nova = dados.get("nova_data_fim")
            if not nova:
                if "nova_data_fim" not in self.errors:
                    self.add_error("nova_data_fim", "Informe a nova data de vencimento.")
            elif nova < self.processo.data_inicio:
                self.add_error("nova_data_fim", "A nova data não pode ser anterior ao início da vigência.")
            elif nova <= self.processo.data_fim and not dados.get("confirmar_data"):
                self.add_error(
                    "confirmar_data",
                    "A nova data é anterior ou igual ao vencimento atual. Marque esta opção para continuar.",
                )
        else:
            dados["nova_data_fim"] = None

        if tipo in regras.TIPOS_COM_VALOR:
            valor = dados.get("valor_acrescido")
            if not valor and "valor_acrescido" not in self.errors:
                self.add_error("valor_acrescido", "Informe o valor acrescido.")
        else:
            dados["valor_acrescido"] = regras.ZERO
        return dados


class LembreteForm(forms.ModelForm):
    data = _campo_data("Data")
    campos_largos = {"processo", "titulo", "detalhes"}

    class Meta:
        model = Lembrete
        fields = ["titulo", "data", "detalhes"]
        widgets = {
            "titulo": forms.TextInput(attrs={
                "list": "sugestoes-lembrete", "placeholder": "Ex.: Verificar necessidade de termo aditivo",
            }),
            "detalhes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, escolher_processo_de=None, **kwargs):
        """Com escolher_processo_de (um usuário), pede o processo entre os que ele pode editar."""
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.is_bound:
            self.initial["data"] = timezone.localdate() + timedelta(days=7)
        if escolher_processo_de is not None:
            processo = forms.ModelChoiceField(
                label="Processo",
                queryset=Processo.objects.editaveis_por(escolher_processo_de).filter(situacao="ativo")
                .order_by("numero_processo"),
                empty_label="Selecione...",
            )
            processo.label_from_instance = (
                lambda p: f"{p.numero_processo} — {p.numero_contrato} — {p.objeto[:60]}"
            )
            self.fields = {"processo": processo, **self.fields}

    def atalhos_de_data(self):
        hoje = timezone.localdate()
        return [{"dias": dias, "data": (hoje + timedelta(days=dias)).isoformat()} for dias in (7, 15, 30)]


def _campo_ob(required=False):
    return forms.FileField(
        label="Ordem bancária — OB (PDF, JPG ou PNG, até 20 MB)", required=required,
        widget=forms.FileInput(attrs={"accept": arquivos.EXTENSOES_ACEITAS}),
    )


class ValidaOb:
    def clean_ob(self):
        arquivo = self.cleaned_data.get("ob")
        self.tipo_ob = arquivos.validar_arquivo(arquivo) if arquivo else ""
        return arquivo


class AnexoObForm(ValidaOb, forms.Form):
    ob = _campo_ob(required=True)
    campos_largos = {"ob"}


class PagamentoForm(ValidaOb, forms.ModelForm):
    data_pagamento = _campo_data("Data do pagamento")
    confirmar_excesso = forms.BooleanField(
        label="Já conferi: registrar mesmo assim", required=False, widget=forms.CheckboxInput,
    )
    ob = _campo_ob()
    campos_largos = {"documento", "ob"}

    class Meta:
        model = Pagamento
        fields = ["valor_pago", "data_pagamento", "documento"]
        widgets = {
            "valor_pago": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "data-valor-pagamento": ""}),
            "documento": forms.TextInput(attrs={"placeholder": "Ex.: OB 2026OB001234"}),
        }
        labels = {"valor_pago": "Valor pago (R$)", "documento": "Documento (ordem bancária, NL, NE...)"}

    def __init__(self, *args, processo, **kwargs):
        super().__init__(*args, **kwargs)
        self.processo = processo
        if not self.is_bound:
            self.initial.update({"valor_pago": regras.valor_sugerido(processo), "data_pagamento": timezone.localdate()})

    @property
    def tem_aviso_excesso(self):
        return self.is_bound and "confirmar_excesso" in self.errors

    def clean(self):
        dados = super().clean()
        valor = dados.get("valor_pago")
        devedor = regras.valor_devedor(self.processo)
        if valor and valor > devedor and not dados.get("confirmar_excesso"):
            self.add_error(
                "confirmar_excesso",
                "O valor é maior que o valor devedor do contrato, que ficará negativo. "
                "Marque esta opção para registrar mesmo assim.",
            )
        return dados


class ValorPagoAntesForm(forms.ModelForm):
    class Meta:
        model = Processo
        fields = ["valor_pago_antes"]
        widgets = {"valor_pago_antes": forms.NumberInput(attrs={"step": "0.01", "min": "0"})}
        labels = {"valor_pago_antes": "Valor já pago antes do cadastro / fora do controle mensal (R$)"}

    campos_largos = {"valor_pago_antes"}


class PublicacaoForm(forms.ModelForm):
    referencia = forms.ChoiceField(label="Referente a")
    data_publicacao = _campo_data("Data da publicação")
    arquivo = forms.FileField(
        label="Arquivo da publicação (PDF, JPG ou PNG, até 20 MB)", required=False,
        widget=forms.FileInput(attrs={"accept": arquivos.EXTENSOES_ACEITAS}),
    )
    link = forms.CharField(
        label="Link da publicação (opcional)", required=False, max_length=500,
        widget=forms.TextInput(attrs={"placeholder": "https://..."}),
    )
    campos_largos = {"arquivo", "link", "observacao"}

    class Meta:
        model = PublicacaoDOE
        fields = ["tipo", "edicao", "data_publicacao", "pagina", "arquivo", "link", "observacao"]
        widgets = {"edicao": forms.TextInput(attrs={"placeholder": "Ex.: DOE nº 6.700"})}

    field_order = ["referencia", "tipo", "edicao", "data_publicacao", "pagina", "arquivo", "link", "observacao"]

    def __init__(self, *args, processo, referencia=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.processo = processo
        self.aditivos = {f"a{a.pk}": a for a in processo.aditivos.all()}
        self.fields["referencia"].choices = [
            ("contrato", "Contrato original"),
            *((chave, f"{a.identificacao} ({a.get_tipo_display()})") for chave, a in self.aditivos.items()),
            ("outro", "Outro"),
        ]
        if not self.is_bound:
            escolhida = referencia if referencia in dict(self.fields["referencia"].choices) else self._sugerir()
            tipo = {"contrato": "extrato_contrato", "outro": "outro"}.get(escolhida, "extrato_aditivo")
            self.initial.update({"referencia": escolhida, "tipo": tipo, "data_publicacao": timezone.localdate()})

    def _sugerir(self):
        """O primeiro documento que ainda falta: o contrato e, depois, os aditivos sem publicação."""
        publicacoes = list(self.processo.publicacoes.all())
        if not any(p.referente_a == "contrato" for p in publicacoes):
            return "contrato"
        publicados = {p.aditivo_id for p in publicacoes}
        for chave, aditivo in self.aditivos.items():
            if aditivo.pk not in publicados:
                return chave
        return "contrato"

    def clean_arquivo(self):
        arquivo = self.cleaned_data.get("arquivo")
        self.tipo_arquivo = arquivos.validar_arquivo(arquivo) if arquivo else ""
        return arquivo

    def clean_link(self):
        link = self.cleaned_data.get("link", "").strip()
        if not link:
            return ""
        if "://" not in link:
            link = "https://" + link
        URLValidator(schemes=["http", "https"], message="Informe um link válido (http ou https).")(link)
        return link

    def clean(self):
        dados = super().clean()
        tem_erro = {"arquivo", "link"} & set(self.errors)
        if not tem_erro and not (dados.get("arquivo") or dados.get("link") or (dados.get("edicao") or "").strip()):
            raise ValidationError("Anexe o arquivo, informe o link ou a edição do Diário Oficial.")
        return dados
