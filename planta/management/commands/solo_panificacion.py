"""Deja la tienda solo con categorías de panificación (los demás productos se desactivan, no se borran).

Uso:
    python manage.py solo_panificacion
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from tienda.models import Categoria, Product

CATEGORIAS_PAN = ['Panes de sal', 'Panes dulces', 'Integrales', 'Pastelería', 'Galletería', 'Salados']


class Command(BaseCommand):
    help = 'Deja solo las categorías de panificación y carga los datos de los módulos de la cadena'

    @transaction.atomic
    def handle(self, *args, **o):
        call_command('cargar_catalogo_panaderia', stdout=self.stdout)
        otras = Categoria.objects.exclude(nombre__in=CATEGORIAS_PAN)
        n = Product.objects.filter(categoria__in=otras, activo=True).update(activo=False)
        sin_categoria = Product.objects.filter(categoria__isnull=True, activo=True).update(activo=False)
        nombres = list(otras.values_list('nombre', flat=True))
        otras.delete()
        self.stdout.write(self.style.SUCCESS(
            f'{n + sin_categoria} productos desactivados (no borrados). Categorías eliminadas: {", ".join(nombres) or "ninguna"}.'))
        activos = Product.objects.filter(activo=True).count()
        self.stdout.write(self.style.SUCCESS(f'Quedan {Categoria.objects.count()} categorías y {activos} productos a la venta.'))
