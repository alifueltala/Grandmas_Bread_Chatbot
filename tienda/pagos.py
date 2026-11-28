"""Pagos por transferencia o QR (Deuna) y su verificación por el personal."""
from django.utils import timezone

from planta.servicios import ErrorOperacion

METODOS_CON_COMPROBANTE = ('Transferencia Bancaria', 'Pago por QR Deuna / Pichincha')
TAMANO_MAXIMO = 5 * 1024 * 1024  # 5 MB
EXTENSIONES = ('.jpg', '.jpeg', '.png', '.webp', '.pdf')


def requiere_comprobante(metodo_pago):
    return metodo_pago in METODOS_CON_COMPROBANTE


def validar_comprobante(archivo):
    if not archivo:
        return
    if archivo.size > TAMANO_MAXIMO:
        raise ErrorOperacion('El comprobante no puede pesar más de 5 MB.')
    if not archivo.name.lower().endswith(EXTENSIONES):
        raise ErrorOperacion('El comprobante debe ser una imagen (JPG, PNG, WEBP) o un PDF.')


def estado_inicial(metodo_pago, archivo=None, referencia=''):
    if not requiere_comprobante(metodo_pago):
        return 'contra_entrega'
    return 'por_verificar' if (archivo or referencia.strip()) else 'pendiente'


def adjuntar_comprobante(venta, archivo=None, referencia='', cuenta=None):
    """El cliente envía (o reenvía) su comprobante; el pago queda por verificar."""
    if not requiere_comprobante(venta.metodo_pago):
        raise ErrorOperacion('Este pedido se paga en efectivo al recibirlo.')
    if venta.estado_pago == 'verificado':
        raise ErrorOperacion('El pago de este pedido ya fue verificado.')
    if not (archivo or referencia.strip()):
        raise ErrorOperacion('Adjunta el comprobante o escribe el número de referencia.')
    validar_comprobante(archivo)
    if archivo:
        if venta.comprobante_pago:
            venta.comprobante_pago.delete(save=False)
        venta.comprobante_pago.save(archivo.name, archivo, save=False)
    if referencia.strip():
        venta.referencia_pago = referencia.strip()[:60]
    if cuenta:
        venta.cuenta_pago = cuenta
    venta.estado_pago = 'por_verificar'
    venta.save(update_fields=['comprobante_pago', 'referencia_pago', 'cuenta_pago', 'estado_pago'])


def verificar_pago(venta, usuario, nota=''):
    if venta.estado_pago == 'verificado':
        raise ErrorOperacion(f'El pago del pedido #TUL-{venta.id} ya estaba verificado.')
    if venta.estado_pago == 'pendiente' and not nota.strip():
        raise ErrorOperacion('El cliente no envió comprobante: indica cómo comprobaste el pago.')
    venta.estado_pago = 'verificado'
    venta.pago_verificado_por = usuario
    venta.pago_verificado_en = timezone.now()
    venta.nota_pago = nota.strip()[:250]
    venta.save(update_fields=['estado_pago', 'pago_verificado_por', 'pago_verificado_en', 'nota_pago'])


def rechazar_pago(venta, usuario, motivo):
    if not motivo.strip():
        raise ErrorOperacion('Indica el motivo del rechazo (el cliente lo verá).')
    if venta.estado_pago not in ('pendiente', 'por_verificar'):
        raise ErrorOperacion('Solo se rechazan pagos pendientes o por verificar.')
    venta.estado_pago = 'rechazado'
    venta.pago_verificado_por = usuario
    venta.pago_verificado_en = timezone.now()
    venta.nota_pago = motivo.strip()[:250]
    venta.save(update_fields=['estado_pago', 'pago_verificado_por', 'pago_verificado_en', 'nota_pago'])


def registrar_cobro_efectivo(venta, usuario):
    if venta.estado_pago != 'contra_entrega':
        raise ErrorOperacion('Este pedido no es de pago en efectivo.')
    venta.estado_pago = 'verificado'
    venta.pago_verificado_por = usuario
    venta.pago_verificado_en = timezone.now()
    venta.nota_pago = 'Cobro en efectivo registrado'
    venta.save(update_fields=['estado_pago', 'pago_verificado_por', 'pago_verificado_en', 'nota_pago'])
