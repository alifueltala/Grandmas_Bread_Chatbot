"""Agente de apoyo a la planificación (secciones 5.3.6 y 5.5.8, experimento E3).

El agente NO decide: consulta herramientas verificables (pedidos, pronóstico, inventario,
recetas, capacidad), calcula una propuesta, explica de dónde sale cada cantidad y la deja
"pendiente de aprobación". Solo el responsable de producción puede aprobarla, y la aprobación
vuelve a comprobar todas las restricciones. Se conservan los datos consultados, la versión del
modelo, la cantidad original y los cambios humanos con su motivo.

Regla de cálculo (documentada también en la pantalla):
    necesidad   = max(pronóstico de demanda total, pedidos firmes)   # los firmes no se suman dos veces
    a producir  = necesidad - stock utilizable - unidades ya reservadas para esos pedidos
    se redondea hacia arriba a tandas completas y al lote mínimo; se limita a la capacidad diaria.
"""
import math
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from tienda.models import Product, DetalleVenta
from . import pronostico
from .models import PlanProduccion, DetallePlan, Pronostico, Lote, Receta, AsignacionLote
from .servicios import ErrorOperacion, necesidad_insumos

MODELO_PRONOSTICO = 'promedio_4_semanas'
VERSION_AGENTE = f'agente-reglas-v1/{pronostico.VERSION}/{MODELO_PRONOSTICO}'


# ---------------------------------------------------------------- Herramientas (solo lectura)

def _inicio_dia(fecha):
    return timezone.make_aware(datetime.combine(fecha, time.min))


def herramienta_pedidos_firmes(producto, fecha):
    lineas = DetalleVenta.objects.filter(producto=producto, venta__estado__in=['pendiente', 'confirmado'],
                                         venta__fecha_promesa__date=fecha)
    firmes = sum(d.cantidad if d.cantidad_confirmada is None else d.cantidad_confirmada for d in lineas)
    cubiertos = AsignacionLote.objects.filter(detalle__in=lineas, lote__vence_en__gt=_inicio_dia(fecha)).aggregate(
        t=Sum('cantidad'))['t'] or 0
    return firmes, cubiertos


def herramienta_stock_utilizable(producto, fecha):
    """Unidades libres en lotes liberados que seguirán vigentes al inicio de la jornada."""
    lotes = Lote.objects.filter(producto=producto, estado='liberado', vence_en__gt=_inicio_dia(fecha) + timedelta(hours=6))
    return sum(l.disponible for l in lotes)


def herramienta_pronostico(producto, fecha, serie=None):
    demanda, dias = serie or pronostico.serie_demanda([producto.id], hasta=fecha - timedelta(days=1))
    valor = pronostico.pronosticar(producto.id, fecha, demanda, dias, MODELO_PRONOSTICO)
    return valor


def herramienta_restricciones(producto, fecha):
    receta = Receta.vigente(producto, fecha)
    return {
        'lote_minimo': producto.lote_minimo,
        'capacidad_diaria': producto.capacidad_diaria,
        'receta': str(receta) if receta else None,
        'rendimiento_tanda': receta.rendimiento_tanda if receta else 1,
    }


def verificar_insumos(cantidades, fecha):
    """cantidades: {producto: unidades}. Devuelve lista de textos con insumos que no alcanzan."""
    requerido = defaultdict(float)
    insumos = {}
    for producto, unidades in cantidades.items():
        receta = Receta.vigente(producto, fecha)
        if receta and unidades:
            for insumo, cant in necesidad_insumos(receta, unidades).items():
                requerido[insumo.id] += float(cant)
                insumos[insumo.id] = insumo
    return [f'{insumos[i].nombre}: se requieren {req:.3f} {insumos[i].unidad}, hay {float(insumos[i].stock):.3f}'
            for i, req in requerido.items() if float(insumos[i].stock) < req]


def fotografia_datos(fecha, productos):
    """Datos que vio quien planificó (mismos para el agente y el responsable en E3)."""
    serie = pronostico.serie_demanda([p.id for p in productos], hasta=fecha - timedelta(days=1))
    datos = {'fecha_plan': fecha.isoformat(), 'consultado_en': timezone.now().isoformat(),
             'datos_hasta': (fecha - timedelta(days=1)).isoformat(), 'productos': {}}
    for p in productos:
        firmes, cubiertos = herramienta_pedidos_firmes(p, fecha)
        datos['productos'][str(p.id)] = {
            'nombre': p.name,
            'pronostico': herramienta_pronostico(p, fecha, serie),
            'pedidos_firmes': firmes,
            'reservado_para_firmes': cubiertos,
            'stock_utilizable': herramienta_stock_utilizable(p, fecha),
            **herramienta_restricciones(p, fecha),
        }
    return datos


# ---------------------------------------------------------------- Propuesta del agente

def _redondear(cantidad, rendimiento, lote_minimo):
    if cantidad <= 0:
        return 0
    cantidad = math.ceil(cantidad / rendimiento) * rendimiento
    return max(cantidad, lote_minimo)


def proponer_plan(fecha, usuario, productos=None, es_simulado=False):
    productos = list(productos or Product.objects.filter(activo=True).order_by('name'))
    inicio = timezone.now()
    datos = fotografia_datos(fecha, productos)
    lineas, explicacion, conflictos = [], [], []

    for p in productos:
        d = datos['productos'][str(p.id)]
        pron = d['pronostico']
        necesidad = max(pron or 0, d['pedidos_firmes'])
        bruto = necesidad - d['stock_utilizable'] - d['reservado_para_firmes']
        cantidad = _redondear(bruto, d['rendimiento_tanda'], d['lote_minimo'])
        texto = (f'• {p.name}: pronóstico {"sin histórico" if pron is None else f"{pron:.1f}"}, '
                 f'pedidos firmes {d["pedidos_firmes"]}, ya reservados {d["reservado_para_firmes"]}, '
                 f'stock utilizable {d["stock_utilizable"]} → necesidad {necesidad:.1f}, '
                 f'producir {cantidad}')
        if d['rendimiento_tanda'] > 1 and cantidad:
            tandas = cantidad // d['rendimiento_tanda']
            texto += f' ({tandas} tanda{"s" if tandas != 1 else ""} de {d["rendimiento_tanda"]})'
        if d['capacidad_diaria'] and cantidad > d['capacidad_diaria']:
            conflictos.append(f'{p.name}: la necesidad ({cantidad}) supera la capacidad diaria ({d["capacidad_diaria"]}); '
                              f'se propone la capacidad máxima.')
            cantidad = d['capacidad_diaria']
        if pron is None:
            texto += ' — sin histórico suficiente: el responsable debe estimarlo'
        explicacion.append(texto + '.')
        lineas.append((p, pron, d, cantidad))

    faltan = verificar_insumos({p: c for p, _, _, c in lineas}, fecha)
    conflictos += [f'Insumo insuficiente — {t}' for t in faltan]

    with transaction.atomic():
        plan = PlanProduccion.objects.create(
            fecha=fecha, origen='agente', creado_por=usuario, inicio_planificacion=inicio, plan_listo_en=timezone.now(),
            version_modelo=VERSION_AGENTE, datos_consultados=datos, es_simulado=es_simulado,
            explicacion='\n'.join(
                ['Propuesta calculada con datos hasta el ' + datos['datos_hasta'] + '.'] + explicacion +
                (['', 'Conflictos que debe resolver el responsable:'] + [f'⚠ {c}' for c in conflictos] if conflictos
                 else ['', 'Sin conflictos de capacidad ni de insumos.'])))
        for p, pron, d, cantidad in lineas:
            detalle = DetallePlan.objects.create(
                plan=plan, producto=p, demanda_pronosticada=pron or 0, pedidos_firmes=d['pedidos_firmes'],
                stock_utilizable=d['stock_utilizable'], cantidad_recomendada=cantidad)
            if pron is not None:
                Pronostico.objects.create(producto=p, fecha_objetivo=fecha, modelo=MODELO_PRONOSTICO, valor=pron,
                                          datos_hasta=fecha - timedelta(days=1), detalle_plan=detalle)
    return plan


def crear_plan_manual(fecha, usuario, cantidades, inicio=None, comentario='', es_simulado=False):
    """Plan elaborado por el responsable con la misma fotografía de datos (E3)."""
    productos = list(cantidades)
    datos = fotografia_datos(fecha, productos)
    with transaction.atomic():
        plan = PlanProduccion.objects.create(fecha=fecha, origen='manual', creado_por=usuario,
                                             inicio_planificacion=inicio or timezone.now(), plan_listo_en=timezone.now(),
                                             datos_consultados=datos, comentario=comentario, es_simulado=es_simulado,
                                             version_modelo='manual')
        for p, cantidad in cantidades.items():
            d = datos['productos'][str(p.id)]
            DetallePlan.objects.create(plan=plan, producto=p, demanda_pronosticada=d['pronostico'] or 0,
                                       pedidos_firmes=d['pedidos_firmes'], stock_utilizable=d['stock_utilizable'],
                                       cantidad_recomendada=cantidad)
    return plan


# ---------------------------------------------------------------- Aprobación humana

def puede_aprobar(usuario):
    return usuario.is_authenticated and (usuario.role == 'production' or usuario.is_superuser)


def aprobar_plan(plan, usuario, ajustes=None, ahora=None):
    """ajustes: {detalle_id: (cantidad_aprobada, motivo)}. Vuelve a comprobar todas las restricciones."""
    if not puede_aprobar(usuario):
        raise ErrorOperacion('Solo el responsable de producción puede aprobar planes.')
    if plan.estado != 'propuesto':
        raise ErrorOperacion('Este plan ya fue revisado.')
    if PlanProduccion.objects.filter(fecha=plan.fecha, estado='aprobado').exclude(pk=plan.pk).exists():
        raise ErrorOperacion(f'Ya existe un plan aprobado para el {plan.fecha:%d/%m/%Y}.')
    ajustes = ajustes or {}
    errores, cantidades = [], {}
    detalles = list(plan.detalles.select_related('producto'))
    for d in detalles:
        cantidad, motivo = ajustes.get(d.id, (d.cantidad_recomendada, ''))
        if cantidad < 0:
            errores.append(f'{d.producto.name}: la cantidad no puede ser negativa.')
        if cantidad != d.cantidad_recomendada and not motivo.strip():
            errores.append(f'{d.producto.name}: indica el motivo del cambio ({d.cantidad_recomendada} → {cantidad}).')
        if 0 < cantidad < d.producto.lote_minimo:
            errores.append(f'{d.producto.name}: el lote mínimo es {d.producto.lote_minimo}.')
        if d.producto.capacidad_diaria and cantidad > d.producto.capacidad_diaria:
            errores.append(f'{d.producto.name}: supera la capacidad diaria ({d.producto.capacidad_diaria}).')
        cantidades[d.producto] = cantidad
        d._nueva = (cantidad, motivo.strip())
    errores += [f'Insumo insuficiente — {t}' for t in verificar_insumos(cantidades, plan.fecha)]
    if errores:
        raise ErrorOperacion(' '.join(errores))
    with transaction.atomic():
        for d in detalles:
            d.cantidad_aprobada, d.motivo_ajuste = d._nueva
            d.save(update_fields=['cantidad_aprobada', 'motivo_ajuste'])
        plan.estado = 'aprobado'
        plan.aprobado_por = usuario
        plan.aprobado_en = ahora or timezone.now()
        plan.save(update_fields=['estado', 'aprobado_por', 'aprobado_en'])
    return plan


def rechazar_plan(plan, usuario, comentario, ahora=None):
    if not puede_aprobar(usuario):
        raise ErrorOperacion('Solo el responsable de producción puede rechazar planes.')
    if plan.estado != 'propuesto':
        raise ErrorOperacion('Este plan ya fue revisado.')
    if not comentario.strip():
        raise ErrorOperacion('Indica por qué se rechaza la propuesta.')
    plan.estado = 'rechazado'
    plan.comentario = comentario
    plan.aprobado_por = usuario
    plan.aprobado_en = ahora or timezone.now()
    plan.save(update_fields=['estado', 'comentario', 'aprobado_por', 'aprobado_en'])
