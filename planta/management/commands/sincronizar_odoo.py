"""Envía a Odoo los pedidos confirmados pendientes (programable cada pocos minutos).

Requiere las variables ODOO_URL, ODOO_DB, ODOO_USER y ODOO_PASSWORD.
"""
from django.core.management.base import BaseCommand

from planta.odoo import sincronizar_pendientes


class Command(BaseCommand):
    help = 'Envía a Odoo los pedidos pendientes o con error (idempotente)'

    def handle(self, *args, **o):
        enviados, errores = sincronizar_pendientes()
        estilo = self.style.ERROR if errores else self.style.SUCCESS
        self.stdout.write(estilo(f'Enviados: {enviados}. Con error: {errores}.'))
