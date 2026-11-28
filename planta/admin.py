from django.contrib import admin

from .models import (Proveedor, Insumo, RecepcionInsumo, MovimientoInsumo, Receta, DetalleReceta, PlanProduccion,
                     DetallePlan, Pronostico, Lote, ConsumoLote, MovimientoInventario, AsignacionLote, Sobrante, Faltante,
                     Incidencia, DespachoCEDI, LineaDespacho, TokenAPI, SincronizacionOdoo)


class SoloLecturaMixin:
    """Registros de eventos: no se editan ni se borran; se corrigen con movimientos compensatorios."""

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'ruc', 'contacto', 'telefono')
    search_fields = ('nombre', 'ruc')


@admin.register(Insumo)
class InsumoAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'unidad', 'stock', 'stock_minimo', 'proveedor_principal')
    search_fields = ('nombre',)


class DetalleRecetaInline(admin.TabularInline):
    model = DetalleReceta
    extra = 1


@admin.register(Receta)
class RecetaAdmin(admin.ModelAdmin):
    list_display = ('producto', 'version', 'vigente_desde', 'rendimiento_tanda', 'activa')
    list_filter = ('activa',)
    inlines = [DetalleRecetaInline]

    def save_model(self, request, obj, form, change):
        if not obj.creado_por_id:
            obj.creado_por = request.user
        super().save_model(request, obj, form, change)


@admin.register(RecepcionInsumo)
class RecepcionInsumoAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha_evento', 'insumo', 'proveedor', 'cantidad', 'lote_proveedor', 'aceptado', 'registrado_por')
    list_filter = ('aceptado', 'insumo')

    def has_add_permission(self, request):
        return False  # se registran desde Planta → Insumos para crear el movimiento


@admin.register(MovimientoInsumo)
class MovimientoInsumoAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha_evento', 'insumo', 'tipo', 'cantidad', 'lote', 'motivo', 'registrado_por')
    list_filter = ('tipo', 'insumo')

    def has_add_permission(self, request):
        return request.user.is_superuser  # ajustes con motivo


class DetallePlanInline(admin.TabularInline):
    model = DetallePlan
    extra = 0
    readonly_fields = ('producto', 'demanda_pronosticada', 'pedidos_firmes', 'stock_utilizable', 'cantidad_recomendada',
                       'cantidad_aprobada', 'motivo_ajuste')
    can_delete = False


@admin.register(PlanProduccion)
class PlanProduccionAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha', 'origen', 'estado', 'creado_por', 'aprobado_por', 'minutos_planificacion', 'es_simulado')
    list_filter = ('estado', 'origen', 'es_simulado')
    inlines = [DetallePlanInline]


@admin.register(Pronostico)
class PronosticoAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha_objetivo', 'producto', 'modelo', 'valor', 'datos_hasta', 'calculado_en')
    list_filter = ('modelo',)


class ConsumoInline(admin.TabularInline):
    model = ConsumoLote
    extra = 0
    can_delete = False
    readonly_fields = ('insumo', 'cantidad', 'recepcion_origen')


@admin.register(Lote)
class LoteAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('codigo', 'producto', 'fecha_evento', 'cantidad_producida', 'cantidad_aceptada', 'estado', 'vence_en',
                    'es_simulado')
    list_filter = ('estado', 'producto', 'es_simulado')
    search_fields = ('codigo',)
    inlines = [ConsumoInline]

    def has_add_permission(self, request):
        return False  # se registran desde Planta → Lotes (descuenta insumos)


@admin.register(MovimientoInventario)
class MovimientoInventarioAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha_evento', 'producto', 'tipo', 'cantidad', 'lote', 'venta', 'motivo', 'registrado_por')
    list_filter = ('tipo', 'producto', 'es_simulado')

    def has_add_permission(self, request):
        return False  # usar servicios.registrar_movimiento para mantener el disponible


@admin.register(Sobrante)
class SobranteAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha', 'producto', 'lote', 'cantidad', 'destino', 'motivo', 'es_simulado')
    list_filter = ('destino', 'es_simulado')

    def has_add_permission(self, request):
        return False


@admin.register(Faltante)
class FaltanteAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('fecha_evento', 'producto', 'cantidad', 'canal', 'motivo', 'es_simulado')
    list_filter = ('motivo', 'canal', 'es_simulado')


@admin.register(Incidencia)
class IncidenciaAdmin(admin.ModelAdmin):
    list_display = ('fecha_evento', 'venta', 'tipo', 'producto', 'cantidad', 'destino', 'resuelta')
    list_filter = ('tipo', 'resuelta')


class LineaDespachoInline(admin.TabularInline):
    model = LineaDespacho
    extra = 0
    can_delete = False
    readonly_fields = ('lote', 'cantidad')


@admin.register(DespachoCEDI)
class DespachoCEDIAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('codigo', 'fecha_evento', 'destino', 'estado', 'id_recepcion_cedi')
    list_filter = ('estado',)
    inlines = [LineaDespachoInline]

    def has_add_permission(self, request):
        return False


@admin.register(TokenAPI)
class TokenAPIAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'usuario', 'activo', 'creado_en', 'token')
    readonly_fields = ('token',)


@admin.register(SincronizacionOdoo)
class SincronizacionOdooAdmin(SoloLecturaMixin, admin.ModelAdmin):
    list_display = ('venta', 'clave', 'estado', 'intentos', 'odoo_id', 'actualizado_en')
    list_filter = ('estado',)
