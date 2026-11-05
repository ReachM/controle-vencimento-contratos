from django import template

from contratos import formatos

register = template.Library()


@register.filter
def brl(valor):
    return formatos.brl(valor)
