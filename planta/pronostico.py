"""Pronóstico de demanda diaria por producto (secciones 5.3.2 y 5.5.6).

Definición de demanda (D) de un producto en un día:
    unidades solicitadas en pedidos no cancelados cuya promesa (o, si no tiene, su recepción) cae ese día
    + unidades registradas como faltante ese día (demanda no atendida).
Los días sin ningún pedido en la planta se consideran "sin operación" y no se evalúan
(no se convierten en ventas cero).

Modelos de referencia (se comparan con los mismos cortes temporales):
    semana_anterior: D del mismo día de la semana anterior.
    promedio_4_semanas: promedio de D del mismo día de la semana en las 4 semanas previas disponibles.
Solo se usan datos anteriores al día pronosticado (sin fuga de información futura).
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Sum
from django.db.models.functions import Coalesce, TruncDate

from tienda.models import DetalleVenta
from .models import Faltante

MODELOS = {
    'semana_anterior': 'Mismo día de la semana anterior',
    'promedio_4_semanas': 'Promedio del mismo día en 4 semanas',
}
VERSION = 'referencias-v1'


def serie_demanda(producto_ids=None, hasta=None, incluir_simulados=True):
    """Devuelve ({(producto_id, fecha): D}, conjunto de días con operación)."""
    detalles = DetalleVenta.objects.exclude(venta__estado='cancelado')
    faltantes = Faltante.objects.all()
    if not incluir_simulados:
        detalles = detalles.filter(venta__es_simulado=False)
        faltantes = faltantes.filter(es_simulado=False)
    if producto_ids is not None:
        detalles = detalles.filter(producto_id__in=producto_ids)
        faltantes = faltantes.filter(producto_id__in=producto_ids)

    demanda = defaultdict(float)
    dias = set()
    filas = (detalles.annotate(dia=TruncDate(Coalesce('venta__fecha_promesa', 'venta__fecha')))
             .values('producto_id', 'dia').annotate(total=Sum('cantidad')))
    for f in filas:
        if hasta and f['dia'] > hasta:
            continue
        demanda[(f['producto_id'], f['dia'])] += f['total']
        dias.add(f['dia'])
    for f in faltantes.annotate(dia=TruncDate('fecha_evento')).values('producto_id', 'dia').annotate(total=Sum('cantidad')):
        if hasta and f['dia'] > hasta:
            continue
        demanda[(f['producto_id'], f['dia'])] += f['total']
        dias.add(f['dia'])
    return demanda, dias


def pronosticar(producto_id, fecha, demanda, dias, modelo='promedio_4_semanas'):
    """Pronóstico para 'fecha' usando solo días anteriores. Devuelve None si no hay histórico."""
    previos = [fecha - timedelta(weeks=k) for k in range(1, 5)]
    previos = [d for d in previos if d in dias]
    if not previos:
        return None
    if modelo == 'semana_anterior':
        anterior = fecha - timedelta(weeks=1)
        return demanda.get((producto_id, anterior), 0.0) if anterior in dias else None
    return sum(demanda.get((producto_id, d), 0.0) for d in previos) / len(previos)


def evaluar(producto_ids, desde, hasta, incluir_simulados=True):
    """Evaluación con origen móvil: cada día del periodo se pronostica solo con datos previos.

    Devuelve {modelo: {'n', 'mae', 'wape', 'mape', 'cobertura_mape', 'sesgo', 'por_producto': {...}}}.
    """
    demanda, dias = serie_demanda(producto_ids, hasta=hasta, incluir_simulados=incluir_simulados)
    resultados = {}
    for modelo in MODELOS:
        filas = []
        dia = desde
        while dia <= hasta:
            if dia in dias:
                for pid in producto_ids:
                    p = pronosticar(pid, dia, demanda, dias, modelo)
                    if p is not None:
                        filas.append((pid, demanda.get((pid, dia), 0.0), p))
            dia += timedelta(days=1)
        resultados[modelo] = _metricas(filas)
        por_producto = defaultdict(list)
        for f in filas:
            por_producto[f[0]].append(f)
        resultados[modelo]['por_producto'] = {pid: _metricas(fs) for pid, fs in por_producto.items()}
    return resultados


def _metricas(filas):
    n = len(filas)
    if not n:
        return {'n': 0, 'mae': None, 'wape': None, 'mape': None, 'cobertura_mape': None, 'sesgo': None}
    errores = [abs(d - p) for _, d, p in filas]
    suma_d = sum(d for _, d, _ in filas)
    positivos = [(d, p) for _, d, p in filas if d > 0]
    return {
        'n': n,
        'mae': round(sum(errores) / n, 2),
        'wape': round(100 * sum(errores) / suma_d, 1) if suma_d > 0 else None,
        'mape': round(100 * sum(abs(d - p) / d for d, p in positivos) / len(positivos), 1) if positivos else None,
        'cobertura_mape': f'{len(positivos)} de {n}',
        'sesgo': round(sum(p - d for _, d, p in filas) / n, 2),  # positivo = sobreestima
    }
