from django.urls import path, re_path

from . import views

app_name = "contratos"

urlpatterns = [
    path("", views.painel, name="painel"),
    path("processos/", views.processos, name="processos"),
    path("processos/novo/", views.novo, name="novo"),
    path("processos/<int:pk>/", views.detalhe, name="detalhe"),
    path("processos/<int:pk>/editar/", views.editar, name="editar"),
    path("processos/<int:pk>/encerrar/", views.encerrar, name="encerrar"),
    path("processos/<int:pk>/excluir/", views.excluir, name="excluir"),
    path("processos/<int:pk>/editores/", views.editores, name="editores"),
    path("processos/<int:pk>/aditivos/novo/", views.novo_aditivo, name="novo_aditivo"),
    path("aditivos/<int:pk>/excluir/", views.excluir_aditivo, name="excluir_aditivo"),
    path("processos/<int:pk>/pagamentos/valor-antes/", views.valor_antes, name="valor_antes"),
    path("processos/<int:pk>/pagamentos/<str:mes>/", views.registrar_pagamento, name="registrar_pagamento"),
    path("pagamentos/<int:pk>/desfazer/", views.desfazer_pagamento, name="desfazer_pagamento"),
    path("pagamentos/<int:pk>/ob/", views.anexar_ob, name="anexar_ob"),
    path("pagamentos/<int:pk>/ob/arquivo/", views.arquivo_ob, name="arquivo_ob"),
    path("processos/<int:pk>/publicacoes/nova/", views.nova_publicacao, name="nova_publicacao"),
    path("publicacoes/<int:pk>/arquivo/", views.arquivo_publicacao, name="arquivo_publicacao"),
    path("publicacoes/<int:pk>/excluir/", views.excluir_publicacao, name="excluir_publicacao"),
    path("processos/<int:pk>/lembretes/novo/", views.novo_lembrete_processo, name="novo_lembrete_processo"),
    path("processos/<int:pk>/lembretes/automaticos/", views.recriar_automaticos, name="recriar_automaticos"),
    path("lembretes/", views.lembretes, name="lembretes"),
    path("lembretes/novo/", views.novo_lembrete, name="novo_lembrete"),
    path("lembretes/<int:pk>/editar/", views.editar_lembrete, name="editar_lembrete"),
    path("lembretes/<int:pk>/alternar/", views.alternar_lembrete, name="alternar_lembrete"),
    path("lembretes/<int:pk>/excluir/", views.excluir_lembrete, name="excluir_lembrete"),
    path("calendario/", views.calendario, name="calendario"),
    path("configuracoes/prazos/", views.editar_configuracao, name="editar_configuracao"),
    re_path(r"^exportar/(?P<formato>csv|xlsx)/$", views.exportar, name="exportar"),
    path("importar/", views.importar, name="importar"),
    path("importar/modelo/", views.modelo_planilha, name="modelo_planilha"),
]
