"""Convierte el stock existente en el movimiento de saldo inicial del kardex."""
from django.db import migrations


def crear_saldos(apps, schema_editor):
    Product = apps.get_model('tienda', 'Product')
    MovimientoInventario = apps.get_model('planta', 'MovimientoInventario')
    for p in Product.objects.filter(stock__gt=0):
        if not MovimientoInventario.objects.filter(producto=p).exists():
            MovimientoInventario.objects.create(producto=p, tipo='inicial', cantidad=p.stock,
                                                motivo='Saldo inicial al implementar el kardex')


def quitar_saldos(apps, schema_editor):
    apps.get_model('planta', 'MovimientoInventario').objects.filter(tipo='inicial').delete()


class Migration(migrations.Migration):
    dependencies = [('planta', '0001_initial')]
    operations = [migrations.RunPython(crear_saldos, quitar_saldos)]
