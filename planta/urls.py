from django.urls import path
from . import views, views_cadena as cadena, api

urlpatterns = [
    # Pantallas del responsable de producción
    path('planta/', views.panel, name='planta_panel'),
    path('planta/planes/', views.planes, name='planta_planes'),
    path('planta/planes/manual/', views.plan_manual, name='planta_plan_manual'),
    path('planta/planes/<int:pk>/', views.plan, name='planta_plan'),
    path('planta/lotes/', views.lotes, name='planta_lotes'),
    path('planta/lotes/<int:pk>/<str:accion>/', views.lote_accion, name='planta_lote_accion'),
    path('planta/insumos/', views.insumos, name='planta_insumos'),
    path('planta/cierre/', views.cierre, name='planta_cierre'),
    path('planta/despachos/', views.despachos, name='planta_despachos'),
    path('planta/indicadores/', views.indicadores_vista, name='planta_indicadores'),
    path('planta/exportar-powerbi/', views.exportar_powerbi, name='planta_exportar_powerbi'),
    path('planta/odoo/', views.odoo, name='planta_odoo'),

    # Cadena de suministro
    path('abastecimiento/proveedores/', cadena.proveedores, name='cadena_proveedores'),
    path('abastecimiento/proveedores/<int:pk>/', cadena.proveedores, name='cadena_proveedor_editar'),
    path('produccion/pcc/', cadena.pcc, name='cadena_pcc'),
    path('produccion/capacidad/', cadena.capacidad, name='cadena_capacidad'),
    path('produccion/bodega/', cadena.bodega, name='cadena_bodega'),
    path('inventarios/stock/', cadena.stock, name='cadena_stock'),
    path('inventarios/modelo/', cadena.modelo_inventario, name='cadena_modelo'),
    path('inventarios/demanda/', cadena.demanda, name='cadena_demanda'),
    path('distribucion/rutas/', cadena.rutas, name='cadena_rutas'),
    path('clientes/', cadena.clientes, name='cadena_clientes'),
    path('talento-humano/', cadena.talento, name='cadena_talento'),
    path('red-distribucion/', cadena.red, name='cadena_red'),

    # API autenticada (ver docs/CONTRATO_API.md)
    path('api/v1/productos/', api.productos, name='api_productos'),
    path('api/v1/pedidos/', api.pedidos, name='api_pedidos'),
    path('api/v1/lotes/<str:codigo>/', api.lote, name='api_lote'),
    path('api/v1/cedi/despachos/<str:codigo>/', api.despacho_cedi, name='api_despacho'),
    path('api/v1/cedi/despachos/<str:codigo>/recepcion/', api.recepcion_cedi, name='api_recepcion_cedi'),
]
