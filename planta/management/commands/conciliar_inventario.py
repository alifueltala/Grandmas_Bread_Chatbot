"""Comprueba que el disponible de cada producto coincida con la suma de su kardex."""
from django.core.management.base import BaseCommand

from planta.indicadores import conciliar_inventario


class Command(BaseCommand):
    help = 'Concilia el disponible de cada producto con su kardex'

    def handle(self, *args, **o):
        diferencias = conciliar_inventario()
        if not diferencias:
            self.stdout.write(self.style.SUCCESS('Inventario conciliado: todos los productos cuadran con su kardex.'))
        for p, disponible, kardex in diferencias:
            self.stdout.write(self.style.ERROR(f'{p.name}: disponible {disponible} ≠ kardex {kardex}'))
