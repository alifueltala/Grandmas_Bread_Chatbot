"""Cálculos de los módulos de la cadena de suministro: inventarios, demanda, capacidad, rutas y red."""
import math
import statistics
from collections import defaultdict, OrderedDict
from datetime import timedelta
from urllib.parse import quote

from django.db.models import Sum, Count, Q
from django.utils import timezone

from tienda.models import Product, Venta, Zona, User, ALCANCES, TIPOS_CLIENTE
from . import pronostico
from .models import Insumo, MovimientoInsumo, Lote, DetallePlan, Proveedor, RecepcionInsumo

Z_SERVICIO = 1.65  # nivel de servicio del 95 % para el stock de seguridad
DIAS_HISTORIA = 28


# ---------------------------------------------------------------- Inventarios

def modelo_inventario_insumos(hoy=None):
    """Punto de reorden con stock de seguridad: ROP = d·LT + z·σ·√LT (por insumo)."""
    hoy = hoy or timezone.localdate()
    desde = hoy - timedelta(days=DIAS_HISTORIA)
    filas = []
    for insumo in Insumo.objects.select_related('proveedor_principal'):
        diario = defaultdict(float)
        for m in MovimientoInsumo.objects.filter(insumo=insumo, tipo='consumo', fecha_evento__date__gte=desde,
                                                 fecha_evento__date__lt=hoy).values('fecha_evento__date').annotate(
                t=Sum('cantidad')):
            diario[m['fecha_evento__date']] += -float(m['t'])
        serie = [diario.get(desde + timedelta(days=i), 0.0) for i in range(DIAS_HISTORIA)]
        d = sum(serie) / DIAS_HISTORIA
        sigma = statistics.pstdev(serie) if len(serie) > 1 else 0.0
        lt = insumo.proveedor_principal.dias_entrega if insumo.proveedor_principal else 2
        ss = Z_SERVICIO * sigma * math.sqrt(lt)
        rop = max(d * lt + ss, float(insumo.stock_minimo))
        stock = float(insumo.stock)
        sugerido = max(0.0, rop + d * 7 - stock) if stock <= rop else 0.0
        filas.append({
            'insumo': insumo, 'stock': stock, 'consumo_diario': d, 'desviacion': sigma, 'lead_time': lt,
            'stock_seguridad': ss, 'punto_reorden': rop,
            'cobertura_dias': (stock / d) if d > 0 else None,
            'reponer': stock <= rop, 'sugerido': sugerido,
        })
    return sorted(filas, key=lambda f: (not f['reponer'], f['insumo'].nombre))


def stock_productos(hoy=None):
    hoy = hoy or timezone.localdate()
    desde = hoy - timedelta(days=DIAS_HISTORIA)
    productos = list(Product.objects.filter(activo=True).select_related('categoria').order_by('categoria__orden', 'name'))
    demanda, dias = pronostico.serie_demanda([p.id for p in productos], hasta=hoy - timedelta(days=1))
    dias_operacion = [x for x in dias if x >= desde] or [hoy]
    filas = []
    for p in productos:
        prom = sum(demanda.get((p.id, x), 0.0) for x in dias_operacion) / len(dias_operacion)
        mov = p.movimientos.filter(fecha_evento__date__gte=hoy - timedelta(days=6))
        filas.append({
            'producto': p, 'stock': p.stock, 'demanda_diaria': prom,
            'cobertura_dias': (p.stock / prom) if prom > 0 else None,
            'entradas_7d': mov.filter(cantidad__gt=0).aggregate(t=Sum('cantidad'))['t'] or 0,
            'salidas_7d': -(mov.filter(cantidad__lt=0).aggregate(t=Sum('cantidad'))['t'] or 0),
        })
    return filas


def bodega(ahora=None):
    """Existencias físicas: lotes liberados vigentes (producto terminado)."""
    ahora = ahora or timezone.now()
    lotes = Lote.objects.filter(estado='liberado', vence_en__gt=ahora).select_related('producto').order_by('vence_en')
    return [(l, l.disponible) for l in lotes if l.disponible > 0]


def demanda_proxima(dias=7, hoy=None):
    """Pronóstico (promedio de 4 semanas) para los próximos días por producto."""
    hoy = hoy or timezone.localdate()
    productos = list(Product.objects.filter(activo=True).order_by('categoria__orden', 'name'))
    demanda, historicos = pronostico.serie_demanda([p.id for p in productos], hasta=hoy - timedelta(days=1))
    fechas = [hoy + timedelta(days=i) for i in range(dias)]
    filas = []
    for p in productos:
        valores = [pronostico.pronosticar(p.id, f, demanda, historicos, 'promedio_4_semanas') for f in fechas]
        filas.append({'producto': p, 'valores': valores, 'total': sum(v or 0 for v in valores)})
    return fechas, filas


def demanda_por_tipo_cliente(desde, hasta, incluir_simulados=False):
    ventas = Venta.objects.filter(fecha__date__range=(desde, hasta)).exclude(estado='cancelado')
    if not incluir_simulados:
        ventas = ventas.filter(es_simulado=False)
    filas = []
    for codigo, nombre in TIPOS_CLIENTE:
        v = ventas.filter(tipo_cliente=codigo)
        filas.append({'tipo': nombre, 'pedidos': v.count(), 'total': v.aggregate(t=Sum('total'))['t'] or 0,
                      'unidades': v.aggregate(t=Sum('detalles__cantidad'))['t'] or 0})
    return filas


# ---------------------------------------------------------------- Producción

def capacidad(fecha):
    """Utilización de la capacidad diaria frente al plan aprobado y a lo producido."""
    filas = []
    for p in Product.objects.filter(activo=True).order_by('categoria__orden', 'name'):
        plan = DetallePlan.objects.filter(plan__fecha=fecha, plan__estado='aprobado', producto=p).first()
        aprobado = plan.cantidad_aprobada if plan and plan.cantidad_aprobada is not None else 0
        producido = Lote.objects.filter(producto=p, fecha_evento__date=fecha).aggregate(
            t=Sum('cantidad_producida'))['t'] or 0
        cap = p.capacidad_diaria
        filas.append({'producto': p, 'capacidad': cap, 'aprobado': aprobado, 'producido': producido,
                      'uso_plan': round(100 * aprobado / cap, 1) if cap else None,
                      'uso_real': round(100 * producido / cap, 1) if cap else None})
    return filas


# ---------------------------------------------------------------- Distribución

ORIGEN = 'Universidad Politécnica Estatal del Carchi, Tulcán, Ecuador'


def _direccion(v):
    return f'{v.direccion}, Tulcán, Ecuador' if v.direccion else 'Tulcán, Ecuador'


def rutas(fecha):
    """Entregas del día agrupadas por zona, ordenadas por hora prometida, con enlace de recorrido."""
    pedidos = (Venta.objects.filter(modalidad='entrega', fecha_promesa__date=fecha,
                                    estado__in=['pendiente', 'confirmado', 'en_camino'])
               .select_related('zona', 'repartidor').prefetch_related('detalles__producto').order_by('fecha_promesa'))
    grupos = OrderedDict()
    for v in pedidos:
        grupos.setdefault(v.zona.nombre if v.zona else 'Sin zona', []).append(v)
    resultado = []
    for zona, lista in grupos.items():
        paradas = [_direccion(v) for v in lista]
        url = ('https://www.google.com/maps/dir/?api=1&travelmode=driving&origin=' + quote(ORIGEN) +
               '&destination=' + quote(paradas[-1]) +
               ('&waypoints=' + quote('|'.join(paradas[:-1])) if len(paradas) > 1 else ''))
        resultado.append({'zona': zona, 'pedidos': lista, 'mapa': url,
                          'total': sum(v.total for v in lista)})
    return resultado


# ---------------------------------------------------------------- Red de distribución

def red_distribucion(incluir_simulados=False):
    ventas = Venta.objects.exclude(estado='cancelado')
    if not incluir_simulados:
        ventas = ventas.filter(es_simulado=False)
    proveedores = (Proveedor.objects.filter(activo=True)
                   .annotate(recepciones=Count('recepcioninsumo')).order_by('nombre'))
    niveles = []
    for codigo, nombre in ALCANCES:
        zonas = []
        for z in Zona.objects.filter(alcance=codigo):
            zonas.append({'zona': z, 'clientes': User.objects.filter(role='client', zona=z).count(),
                          'pedidos': ventas.filter(zona=z).count()})
        niveles.append({'nivel': nombre, 'zonas': zonas, 'pedidos': sum(z['pedidos'] for z in zonas)})
    return {'proveedores': proveedores, 'niveles': niveles,
            'retiro_en_planta': ventas.filter(modalidad='retiro').count()}
