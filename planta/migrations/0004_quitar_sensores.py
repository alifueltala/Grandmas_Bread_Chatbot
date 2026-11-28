"""Elimina el módulo de sensores (equipos y lecturas de temperatura)."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('planta', '0003_tipo_vencimiento'),
    ]

    operations = [
        migrations.DeleteModel(name='LecturaSensor'),
        migrations.DeleteModel(name='Equipo'),
    ]
