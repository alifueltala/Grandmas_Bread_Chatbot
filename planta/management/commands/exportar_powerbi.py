"""Exporta los CSV del esquema estrella para Power BI.

Uso:
    python manage.py exportar_powerbi                     # solo datos reales
    python manage.py exportar_powerbi --incluir-simulados
"""
import io
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from planta.exportar import zip_csv


class Command(BaseCommand):
    help = 'Exporta CSV en esquema estrella para Power BI (clientes anonimizados)'

    def add_arguments(self, parser):
        parser.add_argument('--incluir-simulados', action='store_true')
        parser.add_argument('--carpeta', default=str(Path(settings.BASE_DIR) / 'exportes' / 'powerbi'))

    def handle(self, *args, **o):
        carpeta = Path(o['carpeta'])
        carpeta.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_csv(o['incluir_simulados']))) as z:
            z.extractall(carpeta)
            nombres = z.namelist()
        self.stdout.write(self.style.SUCCESS(f'{len(nombres)} archivos en {carpeta}'))
        for n in nombres:
            self.stdout.write(f'  {n}')
