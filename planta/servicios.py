"""Reglas operativas de inventario, lotes y pedidos.

Todas las funciones que cambian existencias deben llamarse dentro de transaction.atomic().
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from tienda.models import Product, Venta, DetalleVenta
from .models import (MovimientoInventario, AsignacionLote, Lote, MovimientoInsumo, ConsumoLote,
                     RecepcionInsumo, Receta, Faltante, Sobrante, SincronizacionOdoo, Insumo)


class ErrorOperacion(Exception):
    """Regla de negocio incumplida; el mensaje se muestra al usuario."""


# ---------------------------------------------------------------- Inventario de producto terminado

def registrar_movimiento(producto, tipo, cantidad, usuario=None, lote=None, venta=None, motivo='', fecha_evento=None,
                         es_simulado=False):
    """Crea el movimiento y actualiza el disponible. Nunca deja inventario negativo."""
    producto = Product.objects.select_for_update().get(pk=producto.pk)
    if producto.stock + cantidad < 0:
        raise ErrorOperacion(f'No hay suficiente inventario de "{producto.name}" (disponible: {producto.stock}).')
    Product.objects.filter(pk=producto.pk).update(stock=F('stock') + cantidad)
    return MovimientoInventario.objects.create(
        producto=producto, tipo=tipo, cantidad=cantidad, lote=lote, venta=venta, motivo=motivo,
        registrado_por=usuario, fecha_evento=fecha_evento or timezone.now(), es_simulado=es_simulado)


def lotes_disponibles(producto, ahora=None):
    """Lotes liberados y no vencidos, del más antiguo al más nuevo (FIFO)."""
    ahora = ahora or timezone.now()
    lotes = (Lote.objects.select_for_update().filter(producto=producto, estado='liberado', vence_en__gt=ahora)
             .order_by('fecha_evento'))
    return [l for l in lotes if l.disponible > 0]


def asignar_lotes(detalle, ahora=None):
    """Reparte la cantidad de la línea entre los lotes disponibles (FIFO)."""
    pendiente = detalle.cantidad
    for lote in lotes_disponibles(detalle.producto, ahora):
        if pendiente <= 0:
            break
        tomar = min(pendiente, lote.disponible)
        AsignacionLote.objects.create(detalle=detalle, lote=lote, cantidad=tomar)
        pendiente -= tomar
    return pendiente  # cantidad cubierta con stock sin lote (saldo inicial)


def vencer_lotes(ahora=None, usuario=None):
    """Saca del inventario vendible las unidades de lotes vencidos. Devuelve los lotes afectados.

    El destino final de esas unidades (donación, descarte...) se registra después como sobrante.
    """
    ahora = ahora or timezone.now()
    vencidos = []
    for lote in Lote.objects.select_for_update().filter(estado='liberado', vence_en__lte=ahora).select_related('producto'):
        restante = lote.disponible
        lote.estado = 'vencido'
        lote.save(update_fields=['estado'])
        if restante > 0:
            registrar_movimiento(lote.producto, 'vencimiento', -restante, usuario, lote=lote, fecha_evento=lote.vence_en,
                                 motivo=f'Lote {lote.codigo} vencido', es_simulado=lote.es_simulado)
        vencidos.append(lote)
    return vencidos


def liberar_lote(lote, usuario, ahora=None):
    if lote.estado != 'en_proceso':
        raise ErrorOperacion(f'El lote {lote.codigo} no está en verificación.')
    if lote.cantidad_aceptada <= 0:
        raise ErrorOperacion('Un lote sin unidades aceptadas no puede liberarse.')
    # Puntos críticos de control: vale la última medición de cada punto
    ultimas = {}
    for r in lote.registros_pcc.order_by('fecha_evento', 'id').select_related('punto'):
        ultimas[r.punto_id] = r
    fuera = [r.punto.nombre for r in ultimas.values() if not r.cumple]
    if fuera:
        raise ErrorOperacion(f'El lote {lote.codigo} tiene controles fuera de límite ({", ".join(fuera)}). '
                             'Registra una nueva medición conforme o bloquea el lote.')
    lote.estado = 'liberado'
    lote.liberado_en = ahora or timezone.now()
    lote.save(update_fields=['estado', 'liberado_en'])
    registrar_movimiento(lote.producto, 'produccion', lote.cantidad_aceptada, usuario, lote=lote,
                         motivo=f'Lote {lote.codigo} liberado', fecha_evento=lote.liberado_en, es_simulado=lote.es_simulado)


def bloquear_lote(lote, usuario, motivo):
    if not motivo:
        raise ErrorOperacion('Indica el motivo del bloqueo.')
    if lote.estado == 'liberado' and lote.disponible > 0:
        registrar_movimiento(lote.producto, 'bloqueo', -lote.disponible, usuario, lote=lote, motivo=motivo)
    elif lote.estado not in ('en_proceso', 'liberado'):
        raise ErrorOperacion(f'El lote {lote.codigo} ya está {lote.get_estado_display().lower()}.')
    lote.estado = 'bloqueado'
    lote.observacion = motivo
    lote.save(update_fields=['estado', 'observacion'])


# ---------------------------------------------------------------- Insumos

def registrar_recepcion(insumo, proveedor, cantidad, usuario, **extra):
    """Registra la recepción; si se acepta, entra al kardex de insumos."""
    recepcion = RecepcionInsumo.objects.create(insumo=insumo, proveedor=proveedor, cantidad=cantidad,
                                               registrado_por=usuario, **extra)
    if recepcion.aceptado:
        MovimientoInsumo.objects.create(insumo=insumo, tipo='recepcion', cantidad=cantidad, recepcion=recepcion,
                                        registrado_por=usuario, fecha_evento=recepcion.fecha_evento,
                                        es_simulado=recepcion.es_simulado)
    return recepcion


def necesidad_insumos(receta, unidades):
    """Insumos necesarios para producir 'unidades' con la receta (proporcional al rendimiento)."""
    factor = Decimal(unidades) / Decimal(receta.rendimiento_tanda)
    return {d.insumo: (d.cantidad_por_tanda * factor).quantize(Decimal('0.001')) for d in receta.detalles.select_related('insumo')}


def faltantes_insumos(receta, unidades):
    """Lista de (insumo, requerido, disponible) que no alcanzan."""
    return [(i, req, i.stock) for i, req in necesidad_insumos(receta, unidades).items() if i.stock < req]


def registrar_lote(producto, cantidad_producida, cantidad_aceptada, usuario, tanda=1, detalle_plan=None,
                   fecha_evento=None, es_simulado=False, observacion=''):
    """Registra la tanda, descuenta insumos según la receta vigente y deja el lote en verificación."""
    if cantidad_aceptada > cantidad_producida:
        raise ErrorOperacion('Las unidades aceptadas no pueden superar las producidas.')
    fecha_evento = fecha_evento or timezone.now()
    receta = Receta.vigente(producto, timezone.localtime(fecha_evento).date())
    if receta:
        faltan = faltantes_insumos(receta, cantidad_producida)
        if faltan:
            detalle = ', '.join(f'{i.nombre} (faltan {req - disp:.3f} {i.unidad})' for i, req, disp in faltan)
            raise ErrorOperacion(f'No hay insumos suficientes: {detalle}.')
    lote = Lote.objects.create(producto=producto, receta=receta, detalle_plan=detalle_plan, tanda=tanda,
                               cantidad_producida=cantidad_producida, cantidad_aceptada=cantidad_aceptada,
                               registrado_por=usuario, fecha_evento=fecha_evento, es_simulado=es_simulado,
                               observacion=observacion)
    if receta:
        for insumo, cantidad in necesidad_insumos(receta, cantidad_producida).items():
            origen = (RecepcionInsumo.objects.filter(insumo=insumo, aceptado=True)
                      .order_by('-fecha_evento').first())
            ConsumoLote.objects.create(lote=lote, insumo=insumo, cantidad=cantidad, recepcion_origen=origen)
            MovimientoInsumo.objects.create(insumo=insumo, tipo='consumo', cantidad=-cantidad, lote=lote,
                                            registrado_por=usuario, fecha_evento=fecha_evento, es_simulado=es_simulado)
    return lote


# ---------------------------------------------------------------- Cierre diario

def registrar_sobrante(producto, cantidad, destino, usuario, lote=None, motivo='', fecha=None, es_simulado=False,
                       fecha_evento=None):
    if cantidad <= 0:
        raise ErrorOperacion('La cantidad debe ser mayor que cero.')
    if lote and destino != 'venta_posterior':
        # el sobrante no puede superar lo que queda del lote (sin contar lo ya vendido)
        restante = lote.cantidad_aceptada - lote.asignado - lote.salidas
        if cantidad > restante:
            raise ErrorOperacion(f'El lote {lote.codigo} solo tiene {restante} unidades sin vender.')
    sobrante = Sobrante.objects.create(producto=producto, lote=lote, cantidad=cantidad, destino=destino, motivo=motivo,
                                       registrado_por=usuario, fecha=fecha or timezone.localdate(),
                                       es_simulado=es_simulado, fecha_evento=fecha_evento or timezone.now())
    if destino != 'venta_posterior' and not (lote and lote.estado == 'vencido'):  # un lote vencido ya salió del inventario
        registrar_movimiento(producto, 'sobrante', -cantidad, usuario, lote=lote,
                             motivo=f'{sobrante.get_destino_display()}: {motivo}'.strip(': '), es_simulado=es_simulado,
                             fecha_evento=sobrante.fecha_evento)
    return sobrante


# ---------------------------------------------------------------- Pedidos

def crear_pedido(cantidades, datos, usuario=None, canal='web', registrado_por=None, clave_idempotencia=None,
                 es_simulado=False, fecha_evento=None):
    """Crea un pedido completo o ninguno.

    cantidades: {producto_id: cantidad}. datos: campos del pedido (cliente_nombre, telefono, ...).
    Si falta stock, registra la demanda no atendida (Faltante) y lanza ErrorOperacion.
    Con clave_idempotencia, un reenvío devuelve el pedido existente sin duplicarlo.
    """
    if usuario is not None and not usuario.is_authenticated:
        usuario = None  # visitante sin sesión: los registros quedan sin usuario de origen
    if clave_idempotencia:
        existente = Venta.objects.filter(clave_idempotencia=clave_idempotencia).first()
        if existente:
            return existente, False
    if not cantidades:
        raise ErrorOperacion('El pedido no tiene productos.')

    with transaction.atomic():
        vencer_lotes(fecha_evento)
        productos = Product.objects.select_for_update().in_bulk(list(cantidades))
        if len(productos) != len(cantidades) or any(not p.activo for p in productos.values()):
            raise ErrorOperacion('Uno de los productos ya no está disponible.')

        sin_stock = [(productos[pid], cant) for pid, cant in cantidades.items() if productos[pid].stock < cant]
        if sin_stock:
            for producto, cant in sin_stock:
                Faltante.objects.create(producto=producto, cantidad=cant - producto.stock, canal=canal,
                                        motivo='agotado', registrado_por=registrado_por or usuario,
                                        es_simulado=es_simulado, fecha_evento=fecha_evento or timezone.now(),
                                        observacion=f'Solicitado {cant}, disponible {producto.stock}')
            nombres = '; '.join(f'"{p.name}" (quedan {p.stock})' for p, _ in sin_stock)
            # la transacción se confirma para conservar el registro de faltantes
            error = ErrorOperacion(f'No hay suficiente stock de {nombres}. Registramos tu solicitud para planificar mejor.')
        else:
            error = None

    if error:
        raise error

    with transaction.atomic():
        productos = Product.objects.select_for_update().in_bulk(list(cantidades))
        total = sum(productos[pid].price * cant for pid, cant in cantidades.items())
        venta = Venta.objects.create(cliente=usuario, canal=canal,
                                     registrado_por=registrado_por, total=total, clave_idempotencia=clave_idempotencia,
                                     es_simulado=es_simulado, **datos)
        if fecha_evento:
            Venta.objects.filter(pk=venta.pk).update(fecha=fecha_evento)
            venta.fecha = fecha_evento
        for pid, cant in cantidades.items():
            producto = productos[pid]
            detalle = DetalleVenta.objects.create(venta=venta, producto=producto, cantidad=cant,
                                                  precio_unitario=producto.price, subtotal=producto.price * cant)
            registrar_movimiento(producto, 'venta', -cant, registrado_por or usuario, venta=venta,
                                 motivo=f'Pedido #TUL-{venta.id}', fecha_evento=fecha_evento, es_simulado=es_simulado)
            asignar_lotes(detalle, fecha_evento)
    return venta, True


def confirmar_pedido(venta, usuario, cantidades_confirmadas=None, ahora=None):
    """Confirma el pedido. Si se confirma menos de lo solicitado, devuelve la diferencia al inventario."""
    if venta.estado != 'pendiente':
        raise ErrorOperacion(f'El pedido #TUL-{venta.id} ya está {venta.get_estado_display().lower()}.')
    cantidades_confirmadas = cantidades_confirmadas or {}
    with transaction.atomic():
        for d in venta.detalles.select_related('producto'):
            confirmada = cantidades_confirmadas.get(d.id, d.cantidad)
            if confirmada > d.cantidad:
                raise ErrorOperacion('No se puede confirmar más de lo solicitado.')
            if confirmada < d.cantidad:
                diferencia = d.cantidad - confirmada
                registrar_movimiento(d.producto, 'cancelacion', diferencia, usuario, venta=venta,
                                     motivo=f'Confirmación parcial #TUL-{venta.id}')
                _liberar_asignaciones(d, diferencia)
            d.cantidad_confirmada = confirmada
            d.save(update_fields=['cantidad_confirmada'])
        venta.estado = 'confirmado'
        venta.confirmado_en = ahora or timezone.now()
        venta.save(update_fields=['estado', 'confirmado_en'])
        SincronizacionOdoo.objects.get_or_create(venta=venta, defaults={'clave': f'UPEC-PED-{venta.id}'})
    return venta


def _liberar_asignaciones(detalle, cantidad):
    for a in detalle.asignaciones.order_by('-id'):
        if cantidad <= 0:
            break
        quitar = min(cantidad, a.cantidad)
        a.cantidad -= quitar
        cantidad -= quitar
        if a.cantidad:
            a.save(update_fields=['cantidad'])
        else:
            a.delete()


def cancelar_pedido(venta, usuario, motivo):
    if venta.estado in ('entregado', 'cancelado'):
        raise ErrorOperacion(f'El pedido #TUL-{venta.id} ya está {venta.get_estado_display().lower()}.')
    if not motivo:
        raise ErrorOperacion('Indica el motivo de la cancelación.')
    with transaction.atomic():
        for d in venta.detalles.select_related('producto'):
            vigente = d.cantidad if d.cantidad_confirmada is None else d.cantidad_confirmada
            if vigente and d.producto:
                registrar_movimiento(d.producto, 'cancelacion', vigente, usuario, venta=venta,
                                     motivo=f'Cancelación #TUL-{venta.id}: {motivo}')
            d.asignaciones.all().delete()
        venta.estado = 'cancelado'
        venta.cancelado_en = timezone.now()
        venta.motivo_cancelacion = motivo
        venta.save(update_fields=['estado', 'cancelado_en', 'motivo_cancelacion'])


def stock_insumos_bajo():
    return [i for i in Insumo.objects.all() if i.stock < i.stock_minimo]


def registrar_incidencia(venta, tipo, descripcion, usuario, producto=None, cantidad=0, destino='', lote=None):
    """Reclamo o devolución. Una devolución con reingreso vuelve al inventario con su motivo."""
    from .models import Incidencia
    if not descripcion.strip():
        raise ErrorOperacion('Describe la incidencia.')
    if destino and not (producto and cantidad > 0):
        raise ErrorOperacion('Para registrar un destino indica producto y cantidad.')
    incidencia = Incidencia.objects.create(venta=venta, tipo=tipo, descripcion=descripcion, registrado_por=usuario,
                                           producto=producto, cantidad=cantidad, destino=destino, lote=lote)
    if destino == 'reingreso':
        registrar_movimiento(producto, 'devolucion', cantidad, usuario, venta=venta, lote=lote,
                             motivo=f'Devolución #TUL-{venta.id}: {descripcion[:100]}')
    return incidencia
