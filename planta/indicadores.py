"""Indicadores de la tabla 5C y balance material por producto y jornada (sección 5.3.1)."""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Sum, F
from django.db.models.functions import TruncDate

from tienda.models import Venta, Product
from .models import Lote, Sobrante, Faltante, PlanProduccion, MovimientoInventario


def _filtro_sim(qs, incluir_simulados, campo='es_simulado'):
    return qs if incluir_simulados else qs.filter(**{campo: False})


def _pct(a, b):
    return round(100 * a / b, 1) if b else None


def calcular(desde, hasta, incluir_simulados=False):
    """Indicadores del periodo [desde, hasta] (fechas locales)."""
    lotes = _filtro_sim(Lote.objects.filter(fecha_evento__date__range=(desde, hasta),
                                            estado__in=['liberado', 'vencido']), incluir_simulados)
    producido = lotes.aggregate(t=Sum('cantidad_aceptada'))['t'] or 0
    sobrantes = _filtro_sim(Sobrante.objects.filter(fecha__range=(desde, hasta)), incluir_simulados)
    sobrante_u = sobrantes.aggregate(t=Sum('cantidad'))['t'] or 0
    desperdicio_kg = sum(float(s.peso_kg) for s in sobrantes.filter(destino='descarte').select_related('producto'))
    faltantes = _filtro_sim(Faltante.objects.filter(fecha_evento__date__range=(desde, hasta)), incluir_simulados)
    faltante_u = faltantes.aggregate(t=Sum('cantidad'))['t'] or 0

    pedidos = _filtro_sim(Venta.objects.filter(fecha__date__range=(desde, hasta)), incluir_simulados)
    revisados = pedidos.filter(estado__in=['confirmado', 'en_camino', 'entregado'])
    sin_error = [v for v in revisados.prefetch_related('detalles', 'incidencias')
                 if v.completo and not v.incidencias.filter(tipo='error_registro').exists()]
    elegibles = pedidos.filter(estado='entregado').prefetch_related('detalles', 'incidencias')
    otif = [v for v in elegibles if v.otif]
    lead = [v.lead_time_min for v in elegibles if v.lead_time_min is not None]

    planes = _filtro_sim(PlanProduccion.objects.filter(fecha__range=(desde, hasta)), incluir_simulados)
    tiempos = [p.minutos_planificacion for p in planes.filter(estado='aprobado') if p.minutos_planificacion is not None]

    por_canal = {}
    for canal, nombre in Venta.CANAL_CHOICES:
        pc = pedidos.filter(canal=canal)
        if not pc.exists():
            continue
        rev = [v for v in sin_error if v.canal == canal]
        tot = revisados.filter(canal=canal).count()
        ent = [v for v in elegibles if v.canal == canal]
        lt = [v.lead_time_min for v in ent if v.lead_time_min is not None]
        por_canal[nombre] = {
            'pedidos': pc.count(),
            'sin_error': _pct(len(rev), tot),
            'otif': _pct(len([v for v in ent if v.otif]), len(ent)),
            'lead_time': round(sum(lt) / len(lt)) if lt else None,
        }

    return {
        'producido': producido,
        'sobrante_unidades': sobrante_u,
        'sobrante_pct': _pct(sobrante_u, producido),
        'desperdicio_kg': round(desperdicio_kg, 2),
        'faltante_unidades': faltante_u,
        'pedidos': pedidos.count(),
        'pedidos_revisados': revisados.count(),
        'pedido_sin_error_pct': _pct(len(sin_error), revisados.count()),
        'entregados': elegibles.count(),
        'otif_pct': _pct(len(otif), elegibles.count()),
        'lead_time_min': round(sum(lead) / len(lead)) if lead else None,
        'planes_aprobados': len(tiempos),
        'tiempo_planificacion_min': round(sum(tiempos) / len(tiempos), 1) if tiempos else None,
        'por_canal': por_canal,
    }


def comparar_planes(desde, hasta, incluir_simulados=False):
    """E3: agente frente a responsable, con la demanda observada después."""
    from .pronostico import serie_demanda
    planes = _filtro_sim(PlanProduccion.objects.filter(fecha__range=(desde, hasta)), incluir_simulados)
    demanda, _ = serie_demanda(hasta=hasta, incluir_simulados=incluir_simulados)
    resumen = {}
    for origen, nombre in PlanProduccion.ORIGENES:
        ps = planes.filter(origen=origen).prefetch_related('detalles')
        if not ps:
            continue
        errores, ajustes, total_lineas, tiempos = [], 0, 0, []
        for p in ps:
            if p.estado == 'aprobado' and p.minutos_planificacion is not None:
                tiempos.append(p.minutos_planificacion)  # tiempo hasta un plan listo para ejecutar
            for d in p.detalles.all():
                total_lineas += 1
                if d.cantidad_aprobada is not None and d.cantidad_aprobada != d.cantidad_recomendada:
                    ajustes += 1
                real = demanda.get((d.producto_id, p.fecha))
                if real is not None:
                    errores.append(abs(d.cantidad_recomendada + d.stock_utilizable - real))
        resumen[nombre] = {
            'planes': len(ps),
            'aprobados': ps.filter(estado='aprobado').count(),
            'rechazados': ps.filter(estado='rechazado').count(),
            'tiempo_min': round(sum(tiempos) / len(tiempos), 1) if tiempos else None,
            'lineas_ajustadas_pct': _pct(ajustes, total_lineas),
            'error_frente_demanda': round(sum(errores) / len(errores), 2) if errores else None,
        }
    return resumen


def balance_material(fecha, incluir_simulados=True):
    """Para cada producto: inicial + producción + reingresos = ventas + salidas + final (en unidades)."""
    movs = MovimientoInventario.objects.all()
    if not incluir_simulados:
        movs = movs.filter(es_simulado=False)
    filas = []
    for p in Product.objects.filter(activo=True).order_by('name'):
        mp = movs.filter(producto=p)
        inicial = mp.filter(fecha_evento__date__lt=fecha).aggregate(t=Sum('cantidad'))['t'] or 0
        del_dia = defaultdict(int)
        for m in mp.filter(fecha_evento__date=fecha).values('tipo').annotate(t=Sum('cantidad')):
            del_dia[m['tipo']] = m['t']
        final = inicial + sum(del_dia.values())
        if not (inicial or del_dia):
            continue
        filas.append({
            'producto': p,
            'inicial': inicial,
            'produccion': del_dia['produccion'] + del_dia['inicial'],
            'reingresos': del_dia['cancelacion'] + del_dia['devolucion'],
            'ventas': -del_dia['venta'],
            'sobrantes': -del_dia['sobrante'],
            'otras_salidas': -(del_dia['bloqueo'] + del_dia['vencimiento'] + del_dia['despacho_cedi'] + min(del_dia['ajuste'], 0)),
            'ajustes_positivos': max(del_dia['ajuste'], 0),
            'final': final,
            'cuadra': final == (p.stock if fecha >= _hoy() else final),
        })
    return filas


def _hoy():
    from django.utils import timezone
    return timezone.localdate()


def conciliar_inventario():
    """Productos cuyo disponible no coincide con la suma del kardex."""
    diferencias = []
    for p in Product.objects.all():
        kardex = p.movimientos.aggregate(t=Sum('cantidad'))['t'] or 0
        if kardex != p.stock:
            diferencias.append((p, p.stock, kardex))
    return diferencias
