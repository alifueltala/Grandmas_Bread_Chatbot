from django.contrib.auth import views as auth_views
from django.urls import path
from . import views
from planta.chatbot import mensaje as chatbot_mensaje

urlpatterns = [
    path('chatbot/mensaje/', chatbot_mensaje, name='chatbot_mensaje'),
    path('', views.lista_productos, name='lista_productos'),
    path('reportes/', views.panel_reportes, name='panel_reportes'),
    path('procesar-pedido/', views.procesar_pedido, name='procesar_pedido'),
    path('exportar-excel/', views.exportar_ventas_excel, name='exportar_ventas_excel'),
    path('privacidad/', views.privacidad, name='privacidad'),
    path('creditos/', views.creditos, name='creditos'),

    # Trazabilidad pública (destino de los códigos QR)
    path('trazabilidad/producto/<int:pk>/', views.trazabilidad_producto, name='trazabilidad_producto'),
    path('trazabilidad/lote/<str:codigo>/', views.trazabilidad_lote, name='trazabilidad_lote'),
    path('qr/producto/<int:pk>.png', views.qr_producto, name='qr_producto'),
    path('qr/lote/<str:codigo>.png', views.qr_lote, name='qr_lote'),

    # Cuentas
    path('ingresar/', auth_views.LoginView.as_view(template_name='tienda/login.html'), name='login'),
    path('salir/', auth_views.LogoutView.as_view(), name='logout'),
    path('registro/', views.registro, name='registro'),
    path('mi-cuenta/', views.despues_login, name='despues_login'),

    # Cliente
    path('mis-pedidos/', views.mis_pedidos, name='mis_pedidos'),
    path('mis-pedidos/<int:pk>/reclamo/', views.cliente_reclamo, name='cliente_reclamo'),

    # Vendedor
    path('vendedor/productos/', views.vendedor_productos, name='vendedor_productos'),
    path('vendedor/productos/nuevo/', views.vendedor_producto_form, name='vendedor_producto_nuevo'),
    path('vendedor/productos/<int:pk>/editar/', views.vendedor_producto_form, name='vendedor_producto_editar'),
    path('vendedor/productos/<int:pk>/activar/', views.vendedor_producto_eliminar, name='vendedor_producto_eliminar'),
    path('vendedor/ventas/', views.vendedor_ventas, name='vendedor_ventas'),

    # Gestión de pedidos
    path('gestion/pedidos/', views.gestion_pedidos, name='gestion_pedidos'),
    path('gestion/pedidos/nuevo/', views.pedido_telefonico, name='pedido_telefonico'),
    path('gestion/pedidos/<int:pk>/', views.gestion_pedido, name='gestion_pedido'),

    # Pagos
    path('gestion/pagos/', views.gestion_pagos, name='gestion_pagos'),
    path('gestion/pagos/<int:pk>/comprobante/', views.comprobante_pago, name='comprobante_pago'),
    path('gestion/cuentas/', views.cuentas_bancarias, name='cuentas_bancarias'),
    path('gestion/cuentas/<int:pk>/', views.cuentas_bancarias, name='cuenta_bancaria_editar'),
    path('mis-pedidos/<int:pk>/comprobante/', views.cliente_comprobante, name='cliente_comprobante'),

    # Repartidor
    path('repartidor/', views.repartidor_entregas, name='repartidor_entregas'),
    path('repartidor/<int:pk>/tomar/', views.repartidor_tomar, name='repartidor_tomar'),
    path('repartidor/<int:pk>/entregar/', views.repartidor_entregar, name='repartidor_entregar'),
    path('repartidor/<int:pk>/incidencia/', views.repartidor_incidencia, name='repartidor_incidencia'),
]
