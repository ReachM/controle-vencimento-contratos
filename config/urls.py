from django.urls import include, path

urlpatterns = [
    path("", include("contas.urls")),
    path("", include("contratos.urls")),
    path("", include("auditoria.urls")),
]
