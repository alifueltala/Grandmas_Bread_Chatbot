"""Carga el catálogo base de la planta de panificación (productos, insumos, recetas y zonas).

Los valores (precios, vida útil, recetas, capacidades) son PARÁMETROS INICIALES DE EJEMPLO:
deben reemplazarse por los validados por el responsable durante la visita (fase F1).

Uso:
    python manage.py cargar_catalogo_panaderia
    python manage.py cargar_catalogo_panaderia --desactivar-otros   # oculta productos que no son de panadería
"""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from tienda.models import Categoria, Product, User, Zona
from planta.models import Proveedor, Insumo, Receta, DetalleReceta, TokenAPI, PuntoCritico

CATEGORIAS = {
    'Panes de sal': 'Pan del día para acompañar las comidas',
    'Panes dulces': 'Panes con azúcar, yema, leche o rellenos dulces',
    'Integrales': 'Panes con harinas integrales, avena y semillas',
    'Pastelería': 'Tortas, postres y repostería por porción',
    'Galletería': 'Galletas y bizcochos empacados de larga duración',
    'Salados': 'Empanadas, panes de yuca y bocaditos salados',
}

# nombre: (categoría, precio, unidad, peso_kg, vida_util_h, requiere_frio, lote_min, capacidad, rendimiento_tanda, receta)
PRODUCTOS = {
    # Panes de sal
    'Pan de agua': ('Panes de sal', '0.15', 'unidad', '0.060', 24, False, 50, 800, 50,
                    {'Harina de trigo': '3.000', 'Levadura': '0.060', 'Sal': '0.050', 'Azúcar': '0.100'}),
    'Pan enrollado': ('Panes de sal', '0.15', 'unidad', '0.060', 24, False, 50, 600, 50,
                      {'Harina de trigo': '3.000', 'Mantequilla': '0.300', 'Levadura': '0.060', 'Sal': '0.050', 'Azúcar': '0.150'}),
    'Baguette artesanal': ('Panes de sal', '0.80', 'unidad', '0.250', 24, False, 12, 120, 12,
                           {'Harina de trigo': '3.000', 'Levadura': '0.040', 'Sal': '0.060'}),
    'Pan de ajo': ('Panes de sal', '0.35', 'unidad', '0.080', 24, False, 30, 200, 30,
                   {'Harina de trigo': '2.000', 'Mantequilla': '0.400', 'Ajo': '0.150', 'Levadura': '0.040', 'Sal': '0.040'}),
    # Panes dulces
    'Pan de yema': ('Panes dulces', '0.20', 'unidad', '0.070', 24, False, 40, 500, 40,
                    {'Harina de trigo': '2.500', 'Huevos': '12', 'Azúcar': '0.300', 'Mantequilla': '0.300', 'Levadura': '0.050'}),
    'Pan de leche (paquete x6)': ('Panes dulces', '1.20', 'paquete', '0.360', 72, False, 10, 120, 10,
                                  {'Harina de trigo': '3.200', 'Leche': '1.200', 'Azúcar': '0.300', 'Mantequilla': '0.250', 'Levadura': '0.060'}),
    'Cachos': ('Panes dulces', '0.25', 'unidad', '0.060', 24, False, 40, 400, 40,
               {'Harina de trigo': '2.200', 'Mantequilla': '0.400', 'Azúcar': '0.250', 'Huevos': '6', 'Levadura': '0.040'}),
    'Rollo de canela': ('Panes dulces', '0.75', 'unidad', '0.110', 48, False, 20, 150, 20,
                        {'Harina de trigo': '1.800', 'Mantequilla': '0.400', 'Azúcar': '0.400', 'Canela': '0.040', 'Leche': '0.400', 'Levadura': '0.030'}),
    'Pan de chocolate': ('Panes dulces', '0.30', 'unidad', '0.070', 48, False, 30, 250, 30,
                         {'Harina de trigo': '1.800', 'Chocolate': '0.300', 'Azúcar': '0.250', 'Mantequilla': '0.250', 'Levadura': '0.040'}),
    # Integrales
    'Pan integral': ('Integrales', '0.20', 'unidad', '0.080', 48, False, 40, 400, 40,
                     {'Harina integral': '2.400', 'Harina de trigo': '0.800', 'Levadura': '0.050', 'Sal': '0.040'}),
    'Pan multigrano': ('Integrales', '0.30', 'unidad', '0.090', 48, False, 30, 250, 30,
                       {'Harina integral': '1.800', 'Harina de trigo': '0.600', 'Semillas': '0.300', 'Levadura': '0.040', 'Sal': '0.040'}),
    'Pan de avena': ('Integrales', '0.25', 'unidad', '0.080', 48, False, 30, 250, 30,
                     {'Avena': '0.800', 'Harina de trigo': '1.600', 'Azúcar': '0.150', 'Levadura': '0.040', 'Sal': '0.030'}),
    # Pastelería
    'Croissant': ('Pastelería', '0.60', 'unidad', '0.070', 24, False, 24, 200, 24,
                  {'Harina de trigo': '1.200', 'Mantequilla': '0.700', 'Azúcar': '0.120', 'Levadura': '0.030', 'Leche': '0.300'}),
    'Torta de chocolate (porción)': ('Pastelería', '1.50', 'unidad', '0.120', 72, True, 12, 60, 12,
                                     {'Harina de trigo': '0.600', 'Chocolate': '0.400', 'Huevos': '8', 'Azúcar': '0.500', 'Mantequilla': '0.300', 'Leche': '0.300'}),
    'Tres leches (porción)': ('Pastelería', '1.75', 'unidad', '0.150', 72, True, 12, 60, 12,
                              {'Harina de trigo': '0.500', 'Huevos': '8', 'Azúcar': '0.400', 'Leche': '1.000', 'Leche condensada': '0.400'}),
    'Torta de naranja (porción)': ('Pastelería', '1.25', 'unidad', '0.110', 72, False, 12, 60, 12,
                                   {'Harina de trigo': '0.600', 'Huevos': '6', 'Azúcar': '0.450', 'Mantequilla': '0.300', 'Naranja': '1.000'}),
    'Brownie': ('Pastelería', '1.00', 'unidad', '0.080', 96, False, 16, 120, 16,
                {'Chocolate': '0.500', 'Harina de trigo': '0.300', 'Huevos': '6', 'Azúcar': '0.500', 'Mantequilla': '0.350'}),
    'Pie de manzana (porción)': ('Pastelería', '1.50', 'unidad', '0.130', 72, False, 8, 48, 8,
                                 {'Harina de trigo': '0.500', 'Mantequilla': '0.300', 'Manzana': '1.200', 'Azúcar': '0.250', 'Canela': '0.010'}),
    # Galletería
    'Galletas de avena (paquete)': ('Galletería', '1.00', 'paquete', '0.200', 336, False, 20, 150, 20,
                                    {'Avena': '1.500', 'Harina de trigo': '0.800', 'Azúcar': '0.600', 'Mantequilla': '0.500', 'Huevos': '6'}),
    'Galletas con chispas de chocolate (paquete)': ('Galletería', '1.00', 'paquete', '0.200', 336, False, 20, 150, 20,
                                                    {'Harina de trigo': '1.600', 'Chocolate': '0.600', 'Azúcar': '0.700', 'Mantequilla': '0.700', 'Huevos': '6'}),
    'Alfajores (paquete x4)': ('Galletería', '1.50', 'paquete', '0.160', 240, False, 15, 100, 15,
                               {'Harina de trigo': '0.700', 'Maicena': '0.700', 'Mantequilla': '0.500', 'Azúcar': '0.300', 'Manjar de leche': '0.800'}),
    'Bizcochos de Cayambe (paquete)': ('Galletería', '1.25', 'paquete', '0.250', 336, False, 20, 120, 20,
                                       {'Harina de trigo': '3.000', 'Mantequilla': '0.900', 'Levadura': '0.050', 'Sal': '0.060'}),
    # Salados
    'Empanada de queso': ('Salados', '0.50', 'unidad', '0.090', 24, False, 30, 250, 30,
                          {'Harina de trigo': '1.500', 'Queso': '0.900', 'Mantequilla': '0.250', 'Sal': '0.020'}),
    'Pan de yuca': ('Salados', '0.40', 'unidad', '0.060', 12, False, 30, 300, 30,
                    {'Almidón de yuca': '0.900', 'Queso': '0.900', 'Huevos': '4', 'Mantequilla': '0.100'}),
    'Sánduche de jamón y queso': ('Salados', '1.50', 'unidad', '0.180', 24, True, 12, 80, 12,
                                  {'Harina de trigo': '0.900', 'Jamón': '0.600', 'Queso': '0.400', 'Mantequilla': '0.100', 'Levadura': '0.020'}),
}

INSUMOS = {  # nombre: (unidad, stock mínimo, proveedor)
    'Harina de trigo': ('kg', '50', 'Molinos del Norte'),
    'Harina integral': ('kg', '20', 'Molinos del Norte'),
    'Maicena': ('kg', '5', 'Molinos del Norte'),
    'Almidón de yuca': ('kg', '10', 'Molinos del Norte'),
    'Azúcar': ('kg', '20', 'Distribuidora Carchi'),
    'Sal': ('kg', '5', 'Distribuidora Carchi'),
    'Levadura': ('kg', '2', 'Distribuidora Carchi'),
    'Canela': ('kg', '1', 'Distribuidora Carchi'),
    'Semillas': ('kg', '3', 'Distribuidora Carchi'),
    'Chocolate': ('kg', '3', 'Distribuidora Carchi'),
    'Avena': ('kg', '10', 'Distribuidora Carchi'),
    'Mantequilla': ('kg', '10', 'Lácteos San Gabriel'),
    'Leche': ('l', '10', 'Lácteos San Gabriel'),
    'Leche condensada': ('kg', '3', 'Lácteos San Gabriel'),
    'Manjar de leche': ('kg', '3', 'Lácteos San Gabriel'),
    'Queso': ('kg', '5', 'Lácteos San Gabriel'),
    'Jamón': ('kg', '3', 'Embutidos Tulcán'),
    'Huevos': ('unidad', '120', 'Granja El Ángel'),
    'Ajo': ('kg', '1', 'Mercado Mayorista Tulcán'),
    'Naranja': ('kg', '5', 'Mercado Mayorista Tulcán'),
    'Manzana': ('kg', '5', 'Mercado Mayorista Tulcán'),
}

ZONAS = {  # zona: nivel de la red de distribución
    'Centro': 'regional', 'Norte': 'regional', 'Sur': 'regional', 'Campus UPEC': 'regional',
    'Ibarra': 'nacional', 'Quito': 'nacional', 'Ipiales (Colombia)': 'internacional',
}

PROVEEDORES = {  # proveedor: (ciudad, días de entrega)
    'Molinos del Norte': ('Ibarra', 3), 'Distribuidora Carchi': ('Tulcán', 1), 'Lácteos San Gabriel': ('San Gabriel', 2),
    'Granja El Ángel': ('El Ángel', 2), 'Embutidos Tulcán': ('Tulcán', 1), 'Mercado Mayorista Tulcán': ('Tulcán', 1),
}

# Puntos críticos de control de ejemplo (validar límites con el responsable de calidad)
PCC = [  # nombre, etapa, variable, unidad, mínimo, máximo, acción correctiva
    ('Temperatura interna al hornear', 'horneado', 'temperatura interna', '°C', '92', None,
     'Prolongar el horneado y volver a medir; si no alcanza, bloquear el lote'),
    ('Tiempo de fermentación', 'fermentacion', 'tiempo', 'min', '45', '120', 'Ajustar el tiempo o descartar la masa'),
    ('Temperatura antes de empacar', 'enfriamiento', 'temperatura', '°C', None, '35', 'Esperar el enfriamiento antes de empacar'),
    ('Temperatura de cámara (productos con frío)', 'almacenamiento', 'temperatura', '°C', None, '5',
     'Trasladar a otra cámara y evaluar el lote'),
    ('Temperatura de lácteos al recibir', 'recepcion', 'temperatura', '°C', None, '7', 'Rechazar la recepción'),
]


class Command(BaseCommand):
    help = 'Carga el catálogo base de panificación (valores de ejemplo a validar con el responsable)'

    def add_arguments(self, parser):
        parser.add_argument('--desactivar-otros', action='store_true',
                            help='Desactiva (no borra) los productos que no pertenecen al catálogo de panadería')

    @transaction.atomic
    def handle(self, *args, **opciones):
        call_command('crear_roles', stdout=self.stdout)
        vendedor = User.objects.filter(role='vendor').order_by('id').first()
        if not vendedor:
            vendedor = User.objects.create_user('ventas_planta', role='vendor', first_name='Ventas planta')
            vendedor.set_unusable_password()
            vendedor.save()

        responsable, creado = User.objects.get_or_create(
            username='responsable', defaults={'role': 'production', 'first_name': 'Responsable de producción', 'is_staff': True})
        if creado:
            responsable.set_unusable_password()
            responsable.save()
            self.stdout.write(self.style.WARNING(
                'Usuario "responsable" creado SIN contraseña. Asígnale una con: python manage.py changepassword responsable'))
        grupo = Group.objects.filter(name='Responsables de producción').first()
        if grupo:
            responsable.groups.add(grupo)

        cats = {}
        for orden, (n, d) in enumerate(CATEGORIAS.items(), start=1):
            cats[n], _ = Categoria.objects.update_or_create(nombre=n, defaults={'descripcion': d, 'orden': orden})
        provs = {n: Proveedor.objects.get_or_create(nombre=n)[0] for n in {v[2] for v in INSUMOS.values()}}
        insumos = {}
        for nombre, (unidad, minimo, prov) in INSUMOS.items():
            insumos[nombre], _ = Insumo.objects.get_or_create(
                nombre=nombre, defaults={'unidad': unidad, 'stock_minimo': D(minimo), 'proveedor_principal': provs[prov]})
        for z, alcance in ZONAS.items():
            Zona.objects.update_or_create(nombre=z, defaults={'alcance': alcance})
        for nombre, (ciudad, dias) in PROVEEDORES.items():
            Proveedor.objects.filter(nombre=nombre, ciudad='').update(ciudad=ciudad, dias_entrega=dias)
        for nombre, etapa, variable, unidad, minimo, maximo, accion in PCC:
            PuntoCritico.objects.get_or_create(nombre=nombre, defaults={
                'etapa': etapa, 'variable': variable, 'unidad': unidad, 'accion_correctiva': accion,
                'limite_min': D(minimo) if minimo else None, 'limite_max': D(maximo) if maximo else None})

        nombres = []
        for nombre, (cat, precio, unidad, peso, vida, frio, lmin, cap, rend, receta) in PRODUCTOS.items():
            producto, nuevo = Product.objects.get_or_create(name=nombre, defaults={
                'vendor': vendedor, 'categoria': cats[cat], 'price': D(precio), 'unidad': unidad,
                'peso_unitario_kg': D(peso), 'vida_util_horas': vida, 'requiere_frio': frio, 'lote_minimo': lmin,
                'capacidad_diaria': cap, 'stock': 0, 'description': f'{nombre} elaborado en la planta de panificación UPEC.',
                'criterio_vida_util': 'Valor de ejemplo: validar con el responsable de la planta'})
            nombres.append(nombre)
            if producto.categoria_id != cats[cat].id:
                Product.objects.filter(pk=producto.pk).update(categoria=cats[cat])
            if not producto.recetas.exists():
                r = Receta.objects.create(producto=producto, version=1, rendimiento_tanda=rend, vigente_desde=date(2026, 1, 1),
                                          notas='Receta de ejemplo: validar cantidades con la planta', creado_por=responsable)
                for insumo, cant in receta.items():
                    DetalleReceta.objects.create(receta=r, insumo=insumos[insumo], cantidad_por_tanda=D(cant))
            self.stdout.write(f'  {"+" if nuevo else "="} {nombre}')

        Categoria.objects.filter(nombre='Panes', productos__isnull=True).delete()

        if not TokenAPI.objects.exists():
            TokenAPI.objects.create(nombre='Integración externa (API)', usuario=responsable)
            self.stdout.write('Token de API creado (consúltalo en Panel Admin → Tokens de API).')

        if opciones['desactivar_otros']:
            n = Product.objects.exclude(name__in=nombres).filter(activo=True).update(activo=False)
            self.stdout.write(self.style.WARNING(f'{n} productos que no son de panadería fueron desactivados (no borrados).'))

        for p in Product.objects.all():
            p.save()  # regenera el QR con el enlace público de trazabilidad
        self.stdout.write(self.style.SUCCESS('Catálogo de panificación listo. Recuerda validar los valores de ejemplo.'))
