"""Crea imágenes ilustrativas para los productos que no tienen foto.

No reemplaza fotos existentes: para usar fotos reales, súbelas desde
Mis productos → Editar (vendedor) o desde el panel admin.

Uso:
    python manage.py generar_imagenes_catalogo
"""
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw, ImageFont

from tienda.models import Product

FUENTE_EMOJI = 'C:/Windows/Fonts/seguiemj.ttf'

# palabra clave en el nombre → (emoji, color de fondo)
ILUSTRACIONES = [
    ('sánduche', '🥪', (110, 80, 40)),
    ('yuca', '🧀', (120, 95, 30)),
    ('alfajor', '🍪', (110, 75, 40)),
    ('chispas', '🍪', (90, 55, 30)),
    ('bizcocho', '🥖', (120, 85, 35)),
    ('pie de manzana', '🥧', (120, 70, 30)),
    ('brownie', '🍫', (70, 40, 25)),
    ('naranja', '🍊', (130, 80, 20)),
    ('tres leches', '🍰', (120, 100, 70)),
    ('pan de chocolate', '🍫', (80, 45, 25)),
    ('canela', '🥮', (110, 65, 30)),
    ('cachos', '🥐', (125, 85, 30)),
    ('ajo', '🧄', (100, 90, 60)),
    ('baguette', '🥖', (115, 75, 25)),
    ('multigrano', '🌾', (95, 70, 35)),
    ('croissant', '🥐', (120, 72, 24)),
    ('empanada', '🥟', (110, 80, 30)),
    ('torta', '🍰', (90, 40, 60)),
    ('galleta', '🍪', (100, 64, 30)),
    ('pan de agua', '🥖', (110, 70, 25)),
    ('integral', '🍞', (80, 55, 30)),
    ('yema', '🥯', (125, 90, 20)),
    ('leche', '🍞', (115, 85, 45)),
    ('pan', '🍞', (110, 70, 25)),
]


def ilustracion(producto):
    nombre = producto.name.lower()
    return next(((e, c) for clave, e, c in ILUSTRACIONES if clave in nombre), ('🧺', (40, 60, 80)))


def crear_imagen(producto, ancho=800, alto=600):
    emoji, color = ilustracion(producto)
    img = Image.new('RGB', (ancho, alto))
    d = ImageDraw.Draw(img)
    # degradado vertical del color del producto hacia el fondo oscuro de la tienda
    for y in range(alto):
        t = y / alto
        d.line([(0, y), (ancho, y)], fill=tuple(int(c * (1 - t) + f * t) for c, f in zip(color, (8, 12, 20))))
    capa = Image.new('RGBA', (ancho, alto), (0, 0, 0, 0))
    ImageDraw.Draw(capa).text((ancho // 2, alto // 2), emoji, font=ImageFont.truetype(FUENTE_EMOJI, 109),
                              embedded_color=True, anchor='mm')
    # el tamaño 109 es el que trae la fuente; se amplía y recorta al centro para que ocupe la tarjeta
    f = 2.4
    capa = capa.resize((int(ancho * f), int(alto * f)), Image.LANCZOS)
    x, y = (capa.width - ancho) // 2, (capa.height - alto) // 2
    capa = capa.crop((x, y, x + ancho, y + alto))
    img.paste(capa, (0, 0), capa)
    buffer = BytesIO()
    img.save(buffer, format='PNG', optimize=True)
    return buffer.getvalue()


class Command(BaseCommand):
    help = 'Genera imágenes ilustrativas para productos sin foto (no reemplaza fotos existentes)'

    def handle(self, *args, **o):
        n = 0
        for producto in Product.objects.filter(image=''):
            producto.image.save(f'ilustracion_producto_{producto.pk}.png', ContentFile(crear_imagen(producto)), save=False)
            Product.objects.filter(pk=producto.pk).update(image=producto.image.name)
            self.stdout.write(f'  + {producto.name}')
            n += 1
        self.stdout.write(self.style.SUCCESS(f'{n} imágenes generadas.'))
