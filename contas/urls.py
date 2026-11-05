from django.urls import path

from . import views

app_name = "contas"

urlpatterns = [
    path("entrar/", views.entrar, name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("primeiro-acesso/", views.primeiro_acesso, name="primeiro_acesso"),
    path("solicitar-cadastro/", views.solicitar_cadastro, name="solicitar"),
    path("configuracoes/", views.configuracoes, name="configuracoes"),
    path("conta/senha/", views.trocar_senha, name="trocar_senha"),
    path("usuarios/novo/", views.novo_usuario, name="novo_usuario"),
    path("usuarios/<int:pk>/autorizar/", views.autorizar, name="autorizar"),
    path("usuarios/<int:pk>/recusar/", views.recusar, name="recusar"),
    path("usuarios/<int:pk>/situacao/", views.alternar_situacao, name="situacao"),
    path("usuarios/<int:pk>/perfil/", views.trocar_perfil, name="perfil"),
    path("usuarios/<int:pk>/senha/", views.redefinir_senha, name="redefinir_senha"),
    path("usuarios/<int:pk>/excluir/", views.excluir_usuario, name="excluir"),
]
