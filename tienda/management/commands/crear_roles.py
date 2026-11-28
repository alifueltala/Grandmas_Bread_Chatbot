from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

# Permisos del panel admin por grupo, en formato "app.accion_modelo"
VER_PLANTA = [f'planta.view_{m}' for m in (
    'lote', 'movimientoinventario', 'movimientoinsumo', 'recepcioninsumo', 'planproduccion', 'pronostico', 'sobrante',
    'faltante', 'despachocedi', 'sincronizacionodoo')]

ROLES = {
    'Vendedores': [
        'tienda.view_categoria', 'tienda.add_product', 'tienda.change_product', 'tienda.view_product',
        'tienda.view_venta', 'tienda.view_detalleventa',
    ],
    'Repartidores': [
        'tienda.view_venta', 'tienda.view_detalleventa',
    ],
    'Clientes': [
        'tienda.view_product', 'tienda.view_categoria',
    ],
    'Responsables de producción': [
        # catálogos que el responsable mantiene desde el panel admin
        *[f'planta.{a}_{m}' for m in ('proveedor', 'insumo', 'receta', 'detallereceta')
          for a in ('add', 'change', 'view')],
        *[f'tienda.{a}_{m}' for m in ('zona', 'categoria') for a in ('add', 'change', 'view')],
        'tienda.view_product', 'tienda.change_product', 'tienda.view_venta', 'tienda.view_detalleventa',
        'planta.view_incidencia', 'planta.change_incidencia',
        *VER_PLANTA,
    ],
}


class Command(BaseCommand):
    help = 'Crea los grupos Vendedores, Repartidores, Clientes y Responsables de producción con sus permisos'

    def handle(self, *args, **options):
        for nombre, permisos_txt in ROLES.items():
            grupo, creado = Group.objects.get_or_create(name=nombre)
            permisos = []
            for p in permisos_txt:
                app, codename = p.split('.')
                permiso = Permission.objects.filter(content_type__app_label=app, codename=codename).first()
                if permiso:
                    permisos.append(permiso)
                else:
                    self.stdout.write(self.style.WARNING(f'  Permiso no encontrado: {p}'))
            grupo.permissions.set(permisos)
            estado = 'creado' if creado else 'actualizado'
            self.stdout.write(self.style.SUCCESS(f'Grupo "{nombre}" {estado} con {len(permisos)} permisos'))
