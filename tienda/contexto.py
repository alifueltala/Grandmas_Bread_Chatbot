"""Datos disponibles en todas las plantillas."""
from django.conf import settings


def marca(request):
    return {'NOMBRE_SISTEMA': settings.NOMBRE_SISTEMA, 'SUBTITULO_SISTEMA': settings.SUBTITULO_SISTEMA}
