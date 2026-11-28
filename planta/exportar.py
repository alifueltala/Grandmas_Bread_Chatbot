"""Exportación para Power BI en esquema estrella (sección 5.3.5, fase F7).

Hechos separados (ventas, producción, sobrantes, faltantes, entregas) y
dimensiones compartidas (fecha, producto, zona, cliente anonimizado), para evitar
multiplicar filas al combinar procesos. No se exportan nombres, teléfonos, direcciones
ni coordenadas de clientes (LOPDP, sección 5.3.4).
"""
import csv
import hashlib
import io
import zipfile
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from tienda.models import Product, Zona, Venta, DetalleVenta
from .models import Lote, Sobrante, Faltante


def codigo_cliente(venta):
    base = f'{settings.SECRET_KEY}:{venta.cliente_id or venta.telefono}'
    return 'CLI-' + hashlib.sha256(base.encode()).hexdigest()[:10].upper()


def _fecha(dt):
    return timezone.localtime(dt).date().isoformat() if dt else ''


def tablas(incluir_simulados=False):
    def f(qs, campo='es_simulado'):
        return qs if incluir_simulados else qs.filter(**{campo: False})

    ventas = f(Venta.objects.all())
    t = {}
    t['dim_producto'] = [['producto_id', 'producto', 'categoria', 'unidad', 'peso_unitario_kg', 'vida_util_horas', 'activo']] + [
        [p.id, p.name, p.categoria.nombre if p.categoria else '', p.unidad, p.peso_unitario_kg, p.vida_util_horas, p.activo]
        for p in Product.objects.select_related('categoria')]
    t['dim_zona'] = [['zona_id', 'zona']] + [[z.id, z.nombre] for z in Zona.objects.all()]

    fechas = set()
    t['hechos_ventas'] = [['linea_id', 'pedido_id', 'fecha', 'fecha_promesa', 'producto_id', 'cliente', 'zona_id', 'canal',
                           'modalidad', 'estado', 'cantidad_solicitada', 'cantidad_confirmada', 'precio_unitario', 'subtotal',
                           'es_simulado']]
    for d in f(DetalleVenta.objects.select_related('venta'), 'venta__es_simulado'):
        v = d.venta
        fechas.add(_fecha(v.fecha))
        t['hechos_ventas'].append([d.id, v.id, _fecha(v.fecha), _fecha(v.fecha_promesa), d.producto_id, codigo_cliente(v),
                                   v.zona_id or '', v.canal, v.modalidad, v.estado, d.cantidad,
                                   '' if d.cantidad_confirmada is None else d.cantidad_confirmada,
                                   d.precio_unitario or '', d.subtotal, v.es_simulado])

    t['hechos_entregas'] = [['pedido_id', 'fecha', 'canal', 'modalidad', 'zona_id', 'estado', 'a_tiempo', 'completo', 'otif',
                             'lead_time_min', 'es_simulado']]
    for v in ventas.prefetch_related('detalles', 'incidencias'):
        t['hechos_entregas'].append([v.id, _fecha(v.fecha), v.canal, v.modalidad, v.zona_id or '', v.estado,
                                     '' if v.a_tiempo is None else v.a_tiempo, v.completo, v.otif,
                                     '' if v.lead_time_min is None else v.lead_time_min, v.es_simulado])

    t['hechos_produccion'] = [['lote', 'fecha', 'producto_id', 'tanda', 'cantidad_producida', 'cantidad_aceptada', 'estado',
                               'plan_id', 'es_simulado']]
    for l in f(Lote.objects.select_related('detalle_plan')):
        fechas.add(_fecha(l.fecha_evento))
        t['hechos_produccion'].append([l.codigo, _fecha(l.fecha_evento), l.producto_id, l.tanda, l.cantidad_producida,
                                       l.cantidad_aceptada, l.estado, l.detalle_plan.plan_id if l.detalle_plan else '',
                                       l.es_simulado])

    t['hechos_sobrantes'] = [['sobrante_id', 'fecha', 'producto_id', 'lote', 'cantidad', 'peso_kg', 'destino', 'es_simulado']]
    for s in f(Sobrante.objects.select_related('producto', 'lote')):
        fechas.add(s.fecha.isoformat())
        t['hechos_sobrantes'].append([s.id, s.fecha.isoformat(), s.producto_id, s.lote.codigo if s.lote else '', s.cantidad,
                                      s.peso_kg, s.destino, s.es_simulado])

    t['hechos_faltantes'] = [['faltante_id', 'fecha', 'producto_id', 'cantidad', 'canal', 'motivo', 'es_simulado']]
    for x in f(Faltante.objects.all()):
        fechas.add(_fecha(x.fecha_evento))
        t['hechos_faltantes'].append([x.id, _fecha(x.fecha_evento), x.producto_id, x.cantidad, x.canal, x.motivo,
                                      x.es_simulado])

    fechas.discard('')
    t['dim_fecha'] = [['fecha', 'anio', 'mes', 'dia_semana', 'semana_iso']]
    if fechas:
        from datetime import date
        dia, fin = date.fromisoformat(min(fechas)), date.fromisoformat(max(fechas))
        nombres = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']
        while dia <= fin:
            t['dim_fecha'].append([dia.isoformat(), dia.year, dia.month, nombres[dia.weekday()], dia.isocalendar()[1]])
            dia += timedelta(days=1)
    return t


def zip_csv(incluir_simulados=False):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        for nombre, filas in tablas(incluir_simulados).items():
            texto = io.StringIO()
            csv.writer(texto).writerows(filas)
            z.writestr(f'{nombre}.csv', '﻿' + texto.getvalue())  # BOM para que Excel/Power BI lean tildes
        z.writestr('LEEME.txt', f'Exportado {timezone.localtime():%Y-%m-%d %H:%M}. '
                                f'Datos simulados incluidos: {"sí" if incluir_simulados else "no"}.\n'
                                'Relacionar hechos_* con dim_* por producto_id, fecha y zona_id (esquema estrella).\n'
                                'Los clientes aparecen solo como código anónimo.\n')
    return buffer.getvalue()
