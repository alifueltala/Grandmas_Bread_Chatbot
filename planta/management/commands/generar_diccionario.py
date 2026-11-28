"""Genera docs/DICCIONARIO_DATOS.md a partir de los modelos (siempre coincide con el código)."""
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import models

ENCABEZADO = """# Diccionario de datos

Generado automáticamente con `python manage.py generar_diccionario` a partir de los modelos.

## Reglas generales

- **Unidades.** Las cantidades de producto terminado son enteras en la unidad del producto (`unidad`, `paquete`, `kg`).
  Las cantidades de insumo usan la unidad del insumo (kg, l, unidad) con 3 decimales. El dinero usa 2 decimales en USD.
  El desperdicio se expresa en kg con `peso_unitario_kg`. Unidades, kilogramos y dinero nunca se mezclan en un campo.
- **Auditoría.** Los eventos guardan `fecha_evento` (cuándo ocurrió), `creado_en` (cuándo se registró) y
  `registrado_por` (usuario de origen).
- **Datos simulados.** `es_simulado = true` identifica datos de demostración; se excluyen de los indicadores por defecto.
- **Correcciones.** No se borran eventos usados en el análisis: se registran movimientos compensatorios con motivo.
- **Inventario.** El disponible de un producto (`Product.stock`) es siempre la suma de `MovimientoInventario.cantidad`
  (verificable con `python manage.py conciliar_inventario`).
- **Demanda (D) para el pronóstico.** Unidades solicitadas en pedidos no cancelados, por día de promesa (o de recepción si
  no hay promesa), más los faltantes registrados ese día. Los días sin operación no se cuentan como ventas cero.
- **Datos personales.** Nombre, teléfono, dirección y coordenadas de clientes solo se usan para el pedido; la exportación
  analítica los reemplaza por un código anónimo (`CLI-xxxxxxxxxx`).

"""


class Command(BaseCommand):
    help = 'Genera docs/DICCIONARIO_DATOS.md desde los modelos'

    def handle(self, *args, **o):
        partes = [ENCABEZADO]
        for etiqueta in ('tienda', 'planta'):
            config = apps.get_app_config(etiqueta)
            partes.append(f'## Aplicación `{etiqueta}` — {config.verbose_name}\n')
            for modelo in config.get_models():
                meta = modelo._meta
                partes.append(f'### {meta.object_name} (`{meta.db_table}`)\n')
                if modelo.__doc__ and not modelo.__doc__.startswith(meta.object_name + '('):
                    partes.append(modelo.__doc__.strip().split('\n')[0] + '\n')
                partes.append('| Campo | Tipo | Obligatorio | Descripción / valores permitidos |\n|---|---|---|---|')
                for campo in meta.get_fields():
                    if campo.auto_created and not campo.concrete:
                        continue
                    if not campo.concrete and not isinstance(campo, models.ManyToManyField):
                        continue
                    if etiqueta == 'tienda' and meta.object_name == 'User' and campo.name in (
                            'password', 'last_login', 'is_superuser', 'groups', 'user_permissions', 'date_joined'):
                        continue
                    tipo = campo.get_internal_type()
                    if campo.is_relation and campo.related_model:
                        tipo += f' → {campo.related_model._meta.object_name}'
                    if isinstance(campo, models.DecimalField):
                        tipo += f'({campo.max_digits},{campo.decimal_places})'
                    obligatorio = 'no' if (getattr(campo, 'null', False) or getattr(campo, 'blank', False)) else 'sí'
                    desc = str(getattr(campo, 'help_text', '') or '')
                    vn = str(getattr(campo, 'verbose_name', '') or '')
                    if vn and vn.replace('_', ' ') != campo.name.replace('_', ' '):
                        desc = f'{vn}. {desc}'.strip()
                    if getattr(campo, 'choices', None):
                        desc += (' ' if desc else '') + 'Valores: ' + ', '.join(f'`{v}` ({n})' for v, n in campo.choices if v != '')
                    if getattr(campo, 'unique', False) and not campo.primary_key:
                        desc += ' Único.'
                    partes.append(f'| `{campo.name}` | {tipo} | {obligatorio} | {desc.strip() or "—"} |')
                partes.append('')
        destino = Path(settings.BASE_DIR) / 'docs' / 'DICCIONARIO_DATOS.md'
        destino.parent.mkdir(exist_ok=True)
        destino.write_text('\n'.join(partes), encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(f'Diccionario generado en {destino}'))
