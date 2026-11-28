"""Integración con Odoo por XML-RPC (sección 5.3.5, fase F5).

Configuración por variables de entorno (no se guardan contraseñas en el código):
    ODOO_URL, ODOO_DB, ODOO_USER, ODOO_PASSWORD

Correspondencia: cada producto se busca en Odoo por su referencia interna "UPEC-<id>".
Idempotencia: el pedido se crea con client_order_ref = clave; antes de crear se busca esa
referencia, así un reintento no duplica la venta.
"""
import os
import xmlrpc.client

from django.utils import timezone

from .models import SincronizacionOdoo


class OdooNoConfigurado(Exception):
    pass


def configuracion():
    cfg = {k: os.environ.get(f'ODOO_{k.upper()}') for k in ('url', 'db', 'user', 'password')}
    if not all(cfg.values()):
        raise OdooNoConfigurado('Faltan las variables ODOO_URL, ODOO_DB, ODOO_USER u ODOO_PASSWORD.')
    return cfg


class ClienteOdoo:
    def __init__(self, cfg=None, proxy=xmlrpc.client.ServerProxy):
        self.cfg = cfg or configuracion()
        comun = proxy(f'{self.cfg["url"]}/xmlrpc/2/common')
        self.uid = comun.authenticate(self.cfg['db'], self.cfg['user'], self.cfg['password'], {})
        if not self.uid:
            raise PermissionError('Odoo rechazó el usuario o la contraseña.')
        self.modelos = proxy(f'{self.cfg["url"]}/xmlrpc/2/object')

    def ejecutar(self, modelo, metodo, *args, **kwargs):
        return self.modelos.execute_kw(self.cfg['db'], self.uid, self.cfg['password'], modelo, metodo, list(args), kwargs)

    def buscar_o_crear_cliente(self, venta):
        ids = self.ejecutar('res.partner', 'search', [['ref', '=', f'UPEC-CLI-{venta.cliente_id or venta.id}']], limit=1)
        if ids:
            return ids[0]
        return self.ejecutar('res.partner', 'create', {
            'name': venta.cliente_nombre, 'phone': venta.telefono, 'street': venta.direccion,
            'ref': f'UPEC-CLI-{venta.cliente_id or venta.id}'})

    def producto_odoo(self, producto):
        ids = self.ejecutar('product.product', 'search', [['default_code', '=', f'UPEC-{producto.id}']], limit=1)
        if not ids:
            raise LookupError(f'El producto "{producto.name}" no existe en Odoo con referencia UPEC-{producto.id}.')
        return ids[0]

    def enviar_pedido(self, sinc):
        existente = self.ejecutar('sale.order', 'search', [['client_order_ref', '=', sinc.clave]], limit=1)
        if existente:
            return existente[0]  # ya se había creado: no se duplica
        venta = sinc.venta
        lineas = [(0, 0, {'product_id': self.producto_odoo(d.producto),
                          'product_uom_qty': d.cantidad_confirmada if d.cantidad_confirmada is not None else d.cantidad,
                          'price_unit': float(d.precio_unitario or d.producto.price)})
                  for d in venta.detalles.select_related('producto') if d.producto]
        return self.ejecutar('sale.order', 'create', {
            'partner_id': self.buscar_o_crear_cliente(venta), 'client_order_ref': sinc.clave, 'order_line': lineas})


def sincronizar_pendientes(cliente=None, limite=50):
    """Envía los pedidos pendientes o con error. Devuelve (enviados, errores)."""
    pendientes = SincronizacionOdoo.objects.filter(estado__in=['pendiente', 'error']).select_related('venta')[:limite]
    if not pendientes:
        return 0, 0
    try:
        cliente = cliente or ClienteOdoo()
    except Exception as e:  # sin configuración o sin conexión: queda visible para el responsable
        for s in pendientes:
            s.intentos += 1
            s.estado = 'error'
            s.ultimo_error = f'{timezone.now():%d/%m %H:%M} {e}'
            s.save(update_fields=['intentos', 'estado', 'ultimo_error', 'actualizado_en'])
        return 0, len(pendientes)
    enviados = errores = 0
    for s in pendientes:
        s.intentos += 1
        try:
            s.odoo_id = cliente.enviar_pedido(s)
            s.estado, s.ultimo_error = 'enviado', ''
            enviados += 1
        except Exception as e:
            s.estado, s.ultimo_error = 'error', f'{timezone.now():%d/%m %H:%M} {e}'
            errores += 1
        s.save()
    return enviados, errores
