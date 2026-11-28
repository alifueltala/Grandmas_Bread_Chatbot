from datetime import datetime, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from tienda.models import Product, Venta
from . import agente, indicadores, pronostico
from .exportar import zip_csv
from .forms import (LoteForm, RecepcionForm, SobranteForm, FaltanteForm, DespachoForm, LineaDespachoFormSet)
from .models import (PlanProduccion, Lote, Insumo, Sobrante, Faltante, DespachoCEDI, LineaDespacho,
                     SincronizacionOdoo, Proveedor, RecepcionInsumo)
from .odoo import sincronizar_pendientes
from .servicios import (ErrorOperacion, liberar_lote, bloquear_lote, registrar_lote, registrar_recepcion,
                        registrar_sobrante, registrar_movimiento, stock_insumos_bajo, vencer_lotes)


def responsable_requerido(vista):
    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if request.user.role != 'production' and not request.user.is_staff:
            messages.error(request, 'Esta sección es solo para el responsable de producción.')
            return redirect('lista_productos')
        return vista(request, *args, **kwargs)
    return envoltura


def _fecha(request, nombre='fecha', defecto=None):
    return parse_date(request.GET.get(nombre) or request.POST.get(nombre) or '') or defecto or timezone.localdate()


# ---------------------------------------------------------------- Panel

@responsable_requerido
def panel(request):
    hoy = timezone.localdate()
    ahora = timezone.now()
    with transaction.atomic():
        vencer_lotes(usuario=request.user)
    plan_hoy = PlanProduccion.objects.filter(fecha=hoy, estado='aprobado').prefetch_related('detalles__producto').first()
    contexto = {
        'hoy': hoy,
        'plan_hoy': plan_hoy,
        'planes_pendientes': PlanProduccion.objects.filter(estado='propuesto', fecha__gte=hoy).count(),
        'lotes_verificacion': Lote.objects.filter(estado='en_proceso').select_related('producto'),
        'lotes_por_vencer': [l for l in Lote.objects.filter(estado='liberado', vence_en__lte=ahora + timedelta(hours=6))
                             .select_related('producto') if l.disponible > 0],
        'insumos_bajos': stock_insumos_bajo(),
        'pedidos_por_confirmar': Venta.objects.filter(estado='pendiente').count(),
        'odoo_errores': SincronizacionOdoo.objects.filter(estado='error').count(),
        'diferencias': indicadores.conciliar_inventario(),
    }
    return render(request, 'planta/panel.html', contexto)


# ---------------------------------------------------------------- Plan diario

@responsable_requerido
def planes(request):
    fecha = _fecha(request, defecto=timezone.localdate() + timedelta(days=1))
    if request.method == 'POST' and request.POST.get('accion') == 'agente':
        plan = agente.proponer_plan(fecha, request.user)
        messages.success(request, f'El agente generó una propuesta para el {fecha:%d/%m/%Y}. Revísala antes de aprobar.')
        return redirect('planta_plan', plan.id)
    return render(request, 'planta/planes.html', {
        'fecha': fecha,
        'planes': PlanProduccion.objects.filter(fecha=fecha).prefetch_related('detalles'),
        'recientes': PlanProduccion.objects.exclude(fecha=fecha)[:10],
    })


@responsable_requerido
def plan_manual(request):
    fecha = _fecha(request, defecto=timezone.localdate() + timedelta(days=1))
    productos = list(Product.objects.filter(activo=True).order_by('name'))
    if request.method == 'POST':
        try:
            cantidades = {p: int(request.POST.get(f'p{p.id}') or 0) for p in productos}
            if any(c < 0 for c in cantidades.values()):
                raise ValueError
        except ValueError:
            messages.error(request, 'Las cantidades deben ser números enteros positivos.')
        else:
            inicio = datetime.fromisoformat(request.POST['inicio']) if request.POST.get('inicio') else None
            plan = agente.crear_plan_manual(fecha, request.user, cantidades, inicio=inicio,
                                            comentario=request.POST.get('comentario', ''))
            messages.success(request, 'Plan manual registrado. Ahora puedes aprobarlo.')
            return redirect('planta_plan', plan.id)
    datos = agente.fotografia_datos(fecha, productos)
    filas = [(p, datos['productos'][str(p.id)]) for p in productos]
    return render(request, 'planta/plan_manual.html', {'fecha': fecha, 'filas': filas, 'inicio': timezone.now().isoformat()})


@responsable_requerido
def plan(request, pk):
    plan = get_object_or_404(PlanProduccion.objects.prefetch_related('detalles__producto'), pk=pk)
    if request.method == 'POST':
        try:
            if request.POST.get('accion') == 'aprobar':
                ajustes = {}
                for d in plan.detalles.all():
                    cantidad = int(request.POST.get(f'cant_{d.id}', d.cantidad_recomendada))
                    ajustes[d.id] = (cantidad, request.POST.get(f'motivo_{d.id}', ''))
                agente.aprobar_plan(plan, request.user, ajustes)
                messages.success(request, 'Plan aprobado. Ya puedes registrar los lotes de producción.')
            elif request.POST.get('accion') == 'rechazar':
                agente.rechazar_plan(plan, request.user, request.POST.get('comentario', ''))
                messages.success(request, 'Propuesta rechazada y registrada.')
        except ValueError:
            messages.error(request, 'Las cantidades deben ser números enteros.')
        except ErrorOperacion as e:
            messages.error(request, str(e))
        return redirect('planta_plan', plan.id)
    return render(request, 'planta/plan.html', {'plan': plan, 'puede_aprobar': agente.puede_aprobar(request.user)})


# ---------------------------------------------------------------- Lotes

@responsable_requerido
def lotes(request):
    fecha = _fecha(request)
    form = LoteForm(request.POST or None, fecha=fecha)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            with transaction.atomic():
                lote = registrar_lote(d['producto'], d['cantidad_producida'], d['cantidad_aceptada'], request.user,
                                      tanda=d['tanda'], detalle_plan=d['detalle_plan'], observacion=d['observacion'])
            messages.success(request, f'Lote {lote.codigo} registrado y en verificación. Libéralo cuando esté listo para la venta.')
            return redirect(f'{request.path}?fecha={fecha}')
        except ErrorOperacion as e:
            messages.error(request, str(e))
    return render(request, 'planta/lotes.html', {
        'fecha': fecha, 'form': form,
        'lotes': Lote.objects.filter(fecha_evento__date=fecha).select_related('producto', 'receta'),
        'activos': Lote.objects.filter(estado='liberado').exclude(fecha_evento__date=fecha).select_related('producto')[:30],
    })


@require_POST
@responsable_requerido
def lote_accion(request, pk, accion):
    lote = get_object_or_404(Lote, pk=pk)
    try:
        with transaction.atomic():
            if accion == 'liberar':
                liberar_lote(lote, request.user)
                messages.success(request, f'Lote {lote.codigo} liberado: {lote.cantidad_aceptada} unidades disponibles para la venta.')
            elif accion == 'bloquear':
                bloquear_lote(lote, request.user, request.POST.get('motivo', '').strip())
                messages.success(request, f'Lote {lote.codigo} bloqueado.')
    except ErrorOperacion as e:
        messages.error(request, str(e))
    return redirect(request.POST.get('volver') or 'planta_lotes')


# ---------------------------------------------------------------- Insumos

@responsable_requerido
def insumos(request):
    form = RecepcionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            registrar_recepcion(d['insumo'], d['proveedor'], d['cantidad'], request.user,
                                lote_proveedor=d['lote_proveedor'], fecha_vencimiento=d['fecha_vencimiento'],
                                aceptado=d['aceptado'], observacion=d['observacion'])
        messages.success(request, f'Recepción de {d["insumo"].nombre} registrada.')
        return redirect('planta_insumos')
    return render(request, 'planta/insumos.html', {
        'form': form, 'insumos': Insumo.objects.select_related('proveedor_principal'),
        'hay_proveedores': Proveedor.objects.exists(),
        'compras': RecepcionInsumo.objects.select_related('insumo', 'proveedor', 'registrado_por')[:40],
    })


# ---------------------------------------------------------------- Cierre diario

@responsable_requerido
def cierre(request):
    fecha = _fecha(request)
    form_s = SobranteForm(request.POST if request.POST.get('accion') == 'sobrante' else None, prefix='s')
    form_f = FaltanteForm(request.POST if request.POST.get('accion') == 'faltante' else None, prefix='f')
    if request.method == 'POST':
        try:
            if request.POST.get('accion') == 'sobrante' and form_s.is_valid():
                d = form_s.cleaned_data
                with transaction.atomic():
                    registrar_sobrante(d['producto'], d['cantidad'], d['destino'], request.user, lote=d['lote'],
                                       motivo=d['motivo'], fecha=fecha)
                messages.success(request, 'Sobrante registrado con su destino.')
                return redirect(f'{request.path}?fecha={fecha}')
            if request.POST.get('accion') == 'faltante' and form_f.is_valid():
                f = form_f.save(commit=False)
                f.registrado_por = request.user
                f.save()
                messages.success(request, 'Demanda no atendida registrada.')
                return redirect(f'{request.path}?fecha={fecha}')
        except ErrorOperacion as e:
            messages.error(request, str(e))
    with transaction.atomic():
        vencer_lotes(usuario=request.user)
    vencidos = [l for l in Lote.objects.filter(estado='vencido').select_related('producto')
                if l.cantidad_aceptada - l.asignado - l.salidas > 0]
    return render(request, 'planta/cierre.html', {
        'fecha': fecha, 'form_s': form_s, 'form_f': form_f,
        'balance': indicadores.balance_material(fecha),
        'vencidos': [(l, l.cantidad_aceptada - l.asignado - l.salidas) for l in vencidos],
        'sobrantes': Sobrante.objects.filter(fecha=fecha).select_related('producto', 'lote'),
        'faltantes': Faltante.objects.filter(fecha_evento__date=fecha).select_related('producto'),
    })


# ---------------------------------------------------------------- Despachos CEDI

@responsable_requerido
def despachos(request):
    form = DespachoForm(request.POST or None)
    lineas = LineaDespachoFormSet(request.POST or None, prefix='l')
    if request.method == 'POST' and form.is_valid() and lineas.is_valid():
        items = [(f.cleaned_data['lote'], f.cleaned_data['cantidad']) for f in lineas
                 if f.cleaned_data.get('lote') and f.cleaned_data.get('cantidad')]
        try:
            if not items:
                raise ErrorOperacion('Agrega al menos un lote con su cantidad.')
            with transaction.atomic():
                despacho = form.save(commit=False)
                despacho.registrado_por = request.user
                despacho.estado = 'pendiente'
                despacho.save()
                for lote, cantidad in items:
                    lote = Lote.objects.select_for_update().get(pk=lote.pk)
                    if cantidad > lote.disponible:
                        raise ErrorOperacion(f'El lote {lote.codigo} solo tiene {lote.disponible} unidades disponibles.')
                    LineaDespacho.objects.create(despacho=despacho, lote=lote, cantidad=cantidad)
                    registrar_movimiento(lote.producto, 'despacho_cedi', -cantidad, request.user, lote=lote,
                                         motivo=f'Despacho {despacho.codigo}')
            messages.success(request, f'Despacho {despacho.codigo} confirmado y pendiente de transmisión al CEDI.')
            return redirect('planta_despachos')
        except ErrorOperacion as e:
            messages.error(request, str(e))
    return render(request, 'planta/despachos.html', {
        'form': form, 'lineas': lineas,
        'despachos': DespachoCEDI.objects.prefetch_related('lineas__lote__producto')[:30],
    })


# ---------------------------------------------------------------- Indicadores

@responsable_requerido
def indicadores_vista(request):
    hasta = _fecha(request, 'hasta')
    desde = _fecha(request, 'desde', hasta - timedelta(days=27))
    simulados = request.GET.get('simulados') == '1'
    productos = list(Product.objects.filter(activo=True).order_by('name'))
    evaluacion = pronostico.evaluar([p.id for p in productos], desde, hasta, incluir_simulados=simulados)
    por_producto = []
    for p in productos:
        fila = {'producto': p}
        for m in pronostico.MODELOS:
            fila[m] = evaluacion[m]['por_producto'].get(p.id)
        if any(fila[m] for m in pronostico.MODELOS):
            por_producto.append(fila)
    return render(request, 'planta/indicadores.html', {
        'desde': desde, 'hasta': hasta, 'simulados': simulados,
        'k': indicadores.calcular(desde, hasta, simulados),
        'e3': indicadores.comparar_planes(desde, hasta, simulados),
        'evaluacion': evaluacion, 'modelos': pronostico.MODELOS, 'por_producto': por_producto,
        'hay_simulados': Venta.objects.filter(es_simulado=True).exists(),
    })


@responsable_requerido
def exportar_powerbi(request):
    simulados = request.GET.get('simulados') == '1'
    respuesta = HttpResponse(zip_csv(simulados), content_type='application/zip')
    respuesta['Content-Disposition'] = f'attachment; filename="powerbi_planta_{timezone.localdate():%Y%m%d}.zip"'
    return respuesta


# ---------------------------------------------------------------- Odoo

@responsable_requerido
def odoo(request):
    if request.method == 'POST':
        enviados, errores = sincronizar_pendientes()
        if errores:
            messages.error(request, f'Enviados: {enviados}. Con error: {errores} (revisa el detalle).')
        else:
            messages.success(request, f'Enviados a Odoo: {enviados}.')
        return redirect('planta_odoo')
    return render(request, 'planta/odoo.html', {
        'sincronizaciones': SincronizacionOdoo.objects.select_related('venta').order_by('-actualizado_en')[:50],
    })
