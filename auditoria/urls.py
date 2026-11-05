from django.urls import path

from . import views

app_name = "auditoria"

urlpatterns = [
    path("auditoria/", views.consultar, name="consultar"),
]
