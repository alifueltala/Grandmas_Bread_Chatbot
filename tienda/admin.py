from django.contrib import admin
from .models import User, Product, Categoria, Venta, DetalleVenta, CuentaBancaria, Zona

admin.site.register(User)
admin.site.register(Product)
admin.site.register(Categoria)


class DetalleVentaInline(admin.TabularInline):
    model = DetalleVenta
    extra = 0


@admin.register(Venta)
class VentaAdmin(admin.ModelAdmin):
    list_display = ('id', 'cliente_nombre', 'telefono', 'metodo_pago', 'total', 'estado', 'repartidor', 'fecha')
    list_filter = ('estado', 'metodo_pago', 'fecha')
    search_fields = ('cliente_nombre', 'telefono', 'direccion')
    inlines = [DetalleVentaInline]


@admin.register(CuentaBancaria)
class CuentaBancariaAdmin(admin.ModelAdmin):
    list_display = ('banco', 'tipo', 'numero', 'titular', 'activa', 'orden')


admin.site.register(Zona)
