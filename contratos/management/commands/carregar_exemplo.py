"""Carrega os 12 processos fictícios do protótipo, com datas relativas ao dia de hoje."""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from contratos import regras, servicos
from contratos.models import Lembrete, Pagamento, Processo, PublicacaoDOE, TermoAditivo


def _datas(t):
    dias = lambda n: t + timedelta(days=n)
    meses = regras.somar_meses
    return dias, meses


def _processos(t):
    dias, meses = _datas(t)
    pregao, inex, disp = "pregao", "inexigibilidade", "dispensa"
    daf, sg, trans, ti = ("Diretoria Administrativa e Financeira", "Gerência de Serviços Gerais",
                          "Gerência de Transportes", "Gerência de Tecnologia da Informação")
    orc, plan, alm = "Superintendência de Orçamento", "Superintendência de Planejamento", "Gerência de Almoxarifado"
    ana, carlos, marcos, juliana = "Ana Paula Ribeiro", "Carlos Henrique Souza", "Marcos Vinícius Lima", "Juliana Alves Pereira"
    rafael, fernanda, patricia, lucas = "Rafael Monteiro", "Fernanda Costa", "Patrícia Gomes", "Lucas Ferreira"
    # número, contrato, objeto, contratada, CNPJ, modalidade, valor, início, fim, gestor, fiscal, setor, observações
    return [
        ("2024/27000/000412", "012/2024", "Locação de veículos com motorista para atendimento das demandas da Secretaria", "Rota Norte Locações Ltda", "12.345.678/0001-90", pregao, "480000", dias(-358), dias(7), ana, carlos, daf, "Contratada já manifestou interesse na prorrogação. Aguardando pesquisa de preços."),
        ("2023/27000/001877", "031/2023", "Prestação de serviços contínuos de limpeza, asseio e conservação predial", "Limpa Bem Serviços Gerais Ltda", "23.456.789/0001-01", pregao, "920000", meses(t, -23), dias(23), marcos, juliana, sg, ""),
        ("2024/27000/000958", "044/2024", "Fornecimento de combustível (gasolina e diesel S10) mediante cartão magnético", "AutoFrota Gestão de Abastecimento S.A.", "34.567.890/0001-12", pregao, "350000", dias(-300), dias(65), ana, rafael, trans, ""),
        ("2022/27000/002210", "019/2022", "Serviço de vigilância patrimonial armada e desarmada", "Guardião Segurança Privada Eireli", "45.678.901/0001-23", pregao, "1200000", meses(t, -36), dias(-4), marcos, fernanda, sg, "Verificar se o 3º aditivo de prazo foi publicado no DOE."),
        ("2025/27000/000133", "005/2025", "Licenciamento de software de Business Intelligence para análise orçamentária", "DataGov Tecnologia Ltda", "56.789.012/0001-34", inex, "210000", dias(-210), dias(155), patricia, lucas, orc, ""),
        ("2024/27000/001501", "058/2024", "Link de internet dedicado de 500 Mbps com redundância", "Conecta Cerrado Telecom Ltda", "67.890.123/0001-45", pregao, "96000", dias(-275), dias(88), patricia, lucas, ti, ""),
        ("2025/27000/000402", "011/2025", "Fornecimento de água mineral em garrafões de 20 litros", "Fonte Serrana Distribuidora Ltda", "78.901.234/0001-56", disp, "38000", dias(-180), dias(185), juliana, rafael, sg, "Consumo acima do previsto — saldo quase esgotado."),
        ("2023/27000/002045", "052/2023", "Outsourcing de impressão e digitalização com fornecimento de suprimentos", "PrintGov Soluções Ltda", "89.012.345/0001-67", pregao, "144000", meses(t, -22), dias(46), patricia, fernanda, ti, ""),
        ("2025/27000/000781", "023/2025", "Manutenção preventiva e corretiva de aparelhos de ar-condicionado", "Clima Frio Engenharia Ltda", "90.123.456/0001-78", pregao, "120000", dias(-90), dias(275), marcos, carlos, sg, ""),
        ("2024/27000/000220", "007/2024", "Serviço de telefonia móvel pessoal (SMP) com pacote de dados", "Vox Brasil Telecomunicações S.A.", "01.234.567/0001-89", pregao, "72000", dias(-340), dias(25), ana, lucas, daf, ""),
        ("2025/27000/001010", "030/2025", "Consultoria técnica para elaboração do Plano Plurianual (PPA)", "Planejar Consultoria Pública Ltda", "11.222.333/0001-44", pregao, "2000000", dias(-95), meses(dias(-95), 8) - timedelta(days=1), patricia, juliana, plan, ""),
        ("2022/27000/000899", "014/2022", "Fornecimento de material de expediente (registro de preços)", "Papelaria Capital Ltda", "22.333.444/0001-55", pregao, "65000", meses(t, -30), meses(t, -6), juliana, rafael, alm, "Contrato encerrado sem prorrogação. Nova ata em vigor."),
    ]


class Command(BaseCommand):
    help = "Carrega os 12 processos fictícios de demonstração. Não use em um sistema com dados reais."

    def add_arguments(self, parser):
        parser.add_argument("--adicionar", action="store_true", help="Carrega mesmo que já existam processos.")

    @transaction.atomic
    def handle(self, *args, **opcoes):
        if Processo.objects.exists() and not opcoes["adicionar"]:
            raise CommandError("Já existem processos cadastrados. Para carregar mesmo assim, use --adicionar.")
        t = timezone.localdate()
        dias, meses = _datas(t)
        responsaveis = ["Moisés Santos", "Moisés Santos", "Larissa Rocha", "Moisés Santos", "Larissa Rocha",
                        "Larissa Rocha", "Moisés Santos", "Larissa Rocha", "Moisés Santos", "Larissa Rocha",
                        "Moisés Santos", "Larissa Rocha"]
        pagamento = [dias(1).day, dias(3).day, dias(-2).day, 10, 15, dias(5).day, 20, t.day, 25, 28, 5, 10]

        P = []
        for i, dados in enumerate(_processos(t)):
            numero, contrato, objeto, contratada, cnpj, modalidade, valor, inicio, fim, gestor, fiscal, setor, obs = dados
            P.append(Processo.objects.create(
                numero_processo=numero, numero_contrato=contrato, objeto=objeto, contratada=contratada, cnpj=cnpj,
                modalidade=modalidade, valor_inicial=Decimal(valor), data_inicio=inicio, data_fim=fim,
                gestor_nome=gestor, fiscal=fiscal, setor=setor, observacoes=obs, dia_pagamento=pagamento[i],
                cadastrado_por_nome=responsaveis[i],
                situacao="encerrado" if i == 11 else "ativo",
            ))

        def aditivo(i, identificacao, tipo, assinatura, valor="0", anterior=None, nova=None, descricao=""):
            return TermoAditivo.objects.create(
                processo=P[i], identificacao=identificacao, tipo=tipo, data_assinatura=assinatura,
                valor_acrescido=Decimal(valor), data_fim_anterior=anterior, nova_data_fim=nova, descricao=descricao,
                registrado_por_nome=responsaveis[i],
            )

        a1 = aditivo(1, "1º Termo Aditivo", "prazo_valor", meses(t, -11), "920000", meses(P[1].data_inicio, 12),
                     P[1].data_fim, "Prorrogação por 12 meses com repactuação.")
        a31 = aditivo(3, "1º Termo Aditivo", "prazo", meses(t, -24), "0", meses(P[3].data_inicio, 12), meses(t, -12),
                      "Prorrogação por 12 meses.")
        a32 = aditivo(3, "2º Termo Aditivo", "prazo_valor", meses(t, -12), "1200000", meses(t, -12), dias(-4),
                      "Prorrogação por 12 meses e valor anual.")
        aditivo(3, "3º Termo Aditivo", "valor", meses(t, -5), "300000", descricao="Acréscimo de postos de vigilância (25%).")
        aditivo(7, "1º Termo Aditivo", "prazo_valor", meses(t, -10), "110000", meses(P[7].data_inicio, 12), P[7].data_fim,
                "Prorrogação por 12 meses.")
        aditivo(6, "1º Termo Aditivo", "valor", dias(-30), "4000", descricao="Acréscimo quantitativo de 10,5%.")

        for processo in P[:11]:
            servicos.gerar_lembretes_automaticos(None, processo)

        def lembrete(i, titulo, data, detalhes="", concluido=False):
            Lembrete.objects.create(processo=P[i], titulo=titulo, data=data, detalhes=detalhes, concluido=concluido)

        lembrete(0, "Cobrar pesquisa de preços para instruir a prorrogação", dias(-1))
        lembrete(0, "Enviar minuta do aditivo para a Procuradoria (PGE)", t)
        lembrete(1, "Solicitar certidões de regularidade fiscal da contratada", dias(2))
        lembrete(3, "Confirmar publicação do aditivo no Diário Oficial", dias(-3), "Contrato aparece como vencido no SGD.")
        lembrete(6, "Abrir processo de aditivo de valor — saldo abaixo de 10%", dias(1))
        lembrete(4, "Reunião com a contratada sobre renovação das licenças", dias(12), "Sala de reuniões da Superintendência, 9h.")
        lembrete(2, "Solicitar manifestação de interesse da contratada na prorrogação", dias(-10), concluido=True)

        for i, processo in enumerate(P):
            total = regras.valor_total(processo)
            parcelas = regras.parcelas_na_vigencia(processo.data_inicio, processo.data_fim, processo.dia_pagamento)
            parcela = Decimal("250000.00") if i == 10 else (total / max(1, len(parcelas))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP)
            processo.valor_parcela = parcela
            processo.save(update_fields=["valor_parcela"])
            for mes, vencimento in parcelas:
                if vencimento >= t or (i == 2 and vencimento == dias(-2)):  # um pagamento fica em atraso, de propósito
                    continue
                Pagamento.objects.create(
                    processo=processo, mes_referencia=mes, data_vencimento=vencimento, valor_pago=parcela,
                    data_pagamento=vencimento, documento=f"OB {t.year}{i + 1:02d}{mes[5:]}",
                    registrado_por_nome=responsaveis[i],
                )
            # O cadastro "aconteceu" no início da vigência, como no protótipo.
            Processo.objects.filter(pk=processo.pk).update(cadastrado_em=timezone.make_aware(
                timezone.datetime.combine(processo.data_inicio, timezone.datetime.min.time())
            ) + timedelta(hours=12))

        def publicacao(i, edicao, data, pagina, tipo="extrato_contrato", referente="contrato", alvo=None):
            PublicacaoDOE.objects.create(
                processo=P[i], referente_a=referente, aditivo=alvo, tipo=tipo, edicao=edicao, data_publicacao=data,
                pagina=pagina, anexado_por_nome=responsaveis[i],
            )

        publicacao(0, "DOE nº 6.512", P[0].data_inicio + timedelta(days=5), "34")
        publicacao(1, "DOE nº 6.101", P[1].data_inicio + timedelta(days=6), "21")
        publicacao(1, "DOE nº 6.398", a1.data_assinatura + timedelta(days=4), "18", "extrato_aditivo", "aditivo", a1)
        publicacao(3, "DOE nº 5.802", P[3].data_inicio + timedelta(days=4), "40")
        publicacao(3, "DOE nº 6.050", a31.data_assinatura + timedelta(days=3), "27", "extrato_aditivo", "aditivo", a31)
        publicacao(3, "DOE nº 6.290", a32.data_assinatura + timedelta(days=5), "15", "extrato_aditivo", "aditivo", a32)
        publicacao(4, "DOE nº 6.633", P[4].data_inicio + timedelta(days=3), "52")

        self.stdout.write(self.style.SUCCESS(f"{len(P)} processos de exemplo carregados."))
