"""Códigos QR generados al momento con una dirección que el celular pueda abrir.

Si el QR apuntara a 127.0.0.1 o localhost, el celular buscaría la página en sí mismo.
Orden para decidir la dirección pública:
  1. SITE_URL (variable de entorno), si está definida: p. ej. un dominio o una IP fija.
  2. La dirección con la que se abrió la página, si no es local (p. ej. 172.20.225.228:8000).
  3. Si se abrió como localhost, la IP de este computador en la red local.
"""
import socket
from io import BytesIO

import qrcode
from django.conf import settings

LOCALES = ('127.0.0.1', 'localhost', '::1', '[::1]', 'testserver')


def ip_local():
    """IP de este equipo en la red (no envía datos: solo consulta la ruta de salida)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.255.255.255', 1))
            return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return '127.0.0.1'


def base_publica(request=None):
    if settings.SITE_URL:
        return settings.SITE_URL.rstrip('/')
    if request is None:
        return f'http://{ip_local()}:8000'
    host = request.get_host()
    nombre, _, puerto = host.rpartition(':') if host.count(':') == 1 else (host, '', '')
    if nombre in LOCALES:
        return f'{request.scheme}://{ip_local()}' + (f':{puerto}' if puerto else '')
    return f'{request.scheme}://{host}'


def png(texto):
    imagen = qrcode.make(texto, box_size=10, border=2)
    buffer = BytesIO()
    imagen.save(buffer, format='PNG')
    return buffer.getvalue()
