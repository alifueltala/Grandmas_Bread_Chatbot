"""API autenticada para mensajes entre sistemas (secciones 5.5.4 y 5.5.7).

Autenticación: cabecera  Authorization: Token <token>  (tokens creados en el panel admin).
Ver docs/CONTRATO_API.md para ejemplos.
"""
import json
from datetime import datetime
from functools import wraps

from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from tienda.models import Product
from .models import TokenAPI, Lote, DespachoCEDI
from .servicios import crear_pedido, ErrorOperacion


def error(mensaje, estado=400, **extra):
    return JsonResponse({'error': mensaje, **extra}, status=estado)


def token_requerido(vista):
    @csrf_exempt
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        cabecera = request.headers.get('Authorization', '')
        if not cabecera.startswith('Token '):
            return error('Falta la cabecera Authorization: Token <token>.', 401)
        token = TokenAPI.objects.filter(token=cabecera[6:].strip(), activo=True).select_related('usuario').first()
        if not token:
            return error('Token inválido o inactivo.', 401)
        request.token_api = token
        return vista(request, *args, **kwargs)
    return envoltura


def leer_json(request):
    try:
        return json.loads(request.body or b'{}')
    except ValueError:
        raise ErrorOperacion('El cuerpo no es JSON válido.')


@token_requerido
@require_http_methods(['GET'])
def productos(request):
    datos = [{'id': p.id, 'nombre': p.name, 'precio': str(p.price), 'unidad': p.unidad, 'disponible': p.stock,
              'categoria': p.categoria.nombre if p.categoria else None}
             for p in Product.objects.filter(activo=True).select_related('categoria')]
    return JsonResponse({'productos': datos})


@token_requerido
@require_http_methods(['POST'])
def pedidos(request):
    """Crea un pedido. La cabecera Idempotency-Key evita duplicados ante reenvíos."""
    clave = request.headers.get('Idempotency-Key')
    if not clave:
        return error('Falta la cabecera Idempotency-Key.')
    try:
        cuerpo = leer_json(request)
        cantidades = {}
        for l in cuerpo.get('lineas', []):
            pid, cant = int(l['producto_id']), int(l['cantidad'])
            if cant <= 0:
                raise ErrorOperacion('Las cantidades deben ser positivas.')
            cantidades[pid] = cantidades.get(pid, 0) + cant
        promesa = parse_datetime(cuerpo['fecha_promesa']) if cuerpo.get('fecha_promesa') else None
        if promesa and timezone.is_naive(promesa):
            promesa = timezone.make_aware(promesa)
        datos = {
            'cliente_nombre': cuerpo['cliente_nombre'], 'telefono': cuerpo.get('telefono', ''),
            'direccion': cuerpo.get('direccion', ''), 'metodo_pago': cuerpo.get('metodo_pago', 'Efectivo contra entrega'),
            'modalidad': cuerpo.get('modalidad', 'entrega'), 'fecha_promesa': promesa, 'acepta_privacidad': True,
        }
        datos['tipo_cliente'] = cuerpo.get('tipo_cliente', 'final') if cuerpo.get('tipo_cliente') in (
            'final', 'minorista', 'mayorista') else 'final'
        datos['estado_pago'] = 'pendiente' if 'efectivo' not in datos['metodo_pago'].lower() else 'contra_entrega'
        venta, creado = crear_pedido(cantidades, datos, canal='api', registrado_por=request.token_api.usuario,
                                     clave_idempotencia=f'api:{request.token_api.id}:{clave}')
    except (KeyError, ValueError, TypeError) as e:
        return error(f'Datos incompletos o inválidos: {e}')
    except ErrorOperacion as e:
        return error(str(e), 409)
    return JsonResponse({'id_pedido': venta.id, 'codigo': f'TUL-{venta.id}', 'estado': venta.estado,
                         'total': str(venta.total), 'duplicado': not creado}, status=201 if creado else 200)


@token_requerido
@require_http_methods(['GET'])
def lote(request, codigo):
    l = get_object_or_404(Lote.objects.select_related('producto', 'receta'), codigo=codigo)
    return JsonResponse({
        'codigo': l.codigo, 'producto': l.producto.name, 'estado': l.estado, 'receta': str(l.receta) if l.receta else None,
        'producido_en': l.fecha_evento.isoformat(), 'vence_en': l.vence_en.isoformat() if l.vence_en else None,
        'cantidad_producida': l.cantidad_producida, 'cantidad_aceptada': l.cantidad_aceptada, 'disponible': l.disponible,
        'insumos': [{'insumo': c.insumo.nombre, 'cantidad': str(c.cantidad), 'unidad': c.insumo.unidad,
                     'lote_proveedor': c.recepcion_origen.lote_proveedor if c.recepcion_origen else None}
                    for c in l.consumos.select_related('insumo', 'recepcion_origen')],
        'pedidos': sorted({a.detalle.venta_id for a in l.asignaciones.select_related('detalle')}),
    })


@token_requerido
@require_http_methods(['GET'])
def despacho_cedi(request, codigo):
    d = get_object_or_404(DespachoCEDI, codigo=codigo)
    if d.estado == 'borrador':
        return error('El despacho todavía no está confirmado.', 409)
    if d.estado == 'pendiente':
        d.estado = 'transmitido'
        d.save(update_fields=['estado'])
    return JsonResponse(d.contrato())


@token_requerido
@require_http_methods(['POST'])
def recepcion_cedi(request, codigo):
    """El CEDI confirma la recepción: {"id_recepcion": "...", "estado": "aceptado"|"discrepancia", ...}.

    Reenviar el mismo id_recepcion devuelve la respuesta original sin crear otra recepción.
    """
    d = get_object_or_404(DespachoCEDI, codigo=codigo)
    try:
        cuerpo = leer_json(request)
        id_recepcion, estado = cuerpo['id_recepcion'], cuerpo['estado']
    except (ErrorOperacion, KeyError) as e:
        return error(f'Mensaje inválido: {e}')
    if estado not in ('aceptado', 'discrepancia'):
        return error('estado debe ser "aceptado" o "discrepancia".')
    if d.id_recepcion_cedi:
        if d.id_recepcion_cedi == id_recepcion:
            return JsonResponse({'id_despacho': d.codigo, 'estado': d.estado, 'duplicado': True})
        return error('Este despacho ya tiene otra recepción registrada; queda en conciliación.', 409,
                     id_recepcion_registrado=d.id_recepcion_cedi)
    if d.estado not in ('pendiente', 'transmitido'):
        return error(f'El despacho está en estado "{d.get_estado_display()}".', 409)
    d.id_recepcion_cedi = id_recepcion
    d.estado = 'recibido' if estado == 'aceptado' else 'discrepancia'
    d.respuesta_cedi = cuerpo
    d.save(update_fields=['id_recepcion_cedi', 'estado', 'respuesta_cedi'])
    return JsonResponse({'id_despacho': d.codigo, 'estado': d.estado, 'duplicado': False}, status=201)
