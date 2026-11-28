import csv
import json
from datetime import datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.db.models import Sum
from django.http import HttpResponse, FileResponse, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from planta.models import Lote
from planta.servicios import (crear_pedido, confirmar_pedido, cancelar_pedido, registrar_incidencia, ErrorOperacion)
from django.urls import reverse

from . import pagos, qr
from .forms import RegistroForm, ProductoForm, CuentaBancariaForm
from .models import Product, Categoria, Venta, DetalleVenta, Zona, CuentaBancaria, TIPOS_CLIENTE

METODOS_PAGO = [
    'Efectivo contra entrega',
    'Transferencia Bancaria',
    'Pago por QR Deuna / Pichincha',
]

# Franjas de entrega/retiro: (código, texto, hora de fin = promesa)
FRANJAS = [
    ('07-09', '07:00 – 09:00', 9),
    ('09-11', '09:00 – 11:00', 11),
    ('11-13', '11:00 – 13:00', 13),
    ('14-16', '14:00 – 16:00', 16),
    ('16-18', '16:00 – 18:00', 18),
]

GRUPO_POR_ROL = {'client': 'Clientes', 'vendor': 'Vendedores', 'delivery': 'Repartidores',
                 'production': 'Responsables de producción'}
INICIO_POR_ROL = {'client': 'mis_pedidos', 'vendor': 'vendedor_productos', 'delivery': 'repartidor_entregas',
                  'production': 'planta_panel'}


def rol_requerido(*roles):
    """Solo deja entrar a usuarios con alguno de esos roles (o administradores)."""
    def decorador(vista):
        @wraps(vista)
        @login_required
        def envoltura(request, *args, **kwargs):
            if request.user.role not in roles and not request.user.is_staff:
                messages.error(request, 'Tu cuenta no tiene acceso a esa sección.')
                return redirect('lista_productos')
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


def _leer_cantidades(texto_json=None, post=None, productos=None):
    """Del carrito JSON [{"id", "cantidad"}] o de campos p<ID> del formulario telefónico."""
    cantidades = {}
    if texto_json is not None:
        for item in json.loads(texto_json or '[]'):
            pid, cant = int(item['id']), int(item['cantidad'])
            if cant <= 0:
                raise ValueError
            cantidades[pid] = cantidades.get(pid, 0) + cant
    else:
        for p in productos:
            cant = int(post.get(f'p{p.id}') or 0)
            if cant < 0:
                raise ValueError
            if cant:
                cantidades[p.id] = cant
    return cantidades


def _datos_pedido(post):
    """Valida los datos de envío y la promesa. Devuelve (datos, error)."""
    datos = {
        'cliente_nombre': post.get('nombre', '').strip(),
        'telefono': post.get('telefono', '').strip(),
        'direccion': post.get('direccion', '').strip(),
        'referencia_acceso': post.get('referencia', '').strip(),
        'metodo_pago': post.get('metodo_pago', ''),
        'modalidad': post.get('modalidad', 'entrega'),
        'observaciones': post.get('observaciones', '').strip(),
        'acepta_privacidad': post.get('acepta_privacidad') == 'on',
    }
    if not (datos['cliente_nombre'] and datos['telefono']):
        return None, 'Completa tu nombre y teléfono.'
    if datos['modalidad'] not in ('entrega', 'retiro'):
        return None, 'Modalidad no válida.'
    if datos['modalidad'] == 'entrega' and not datos['direccion']:
        return None, 'Indica la dirección de entrega.'
    if datos['metodo_pago'] not in METODOS_PAGO:
        return None, 'Método de pago no válido.'
    if not datos['acepta_privacidad']:
        return None, 'Debes aceptar el tratamiento de datos personales para registrar el pedido.'
    zona_id = post.get('zona')
    datos['zona'] = Zona.objects.filter(pk=zona_id).first() if zona_id else None
    datos['tipo_cliente'] = post.get('tipo_cliente') if post.get('tipo_cliente') in dict(TIPOS_CLIENTE) else 'final'
    datos['estado_pago'] = pagos.estado_inicial(datos['metodo_pago'])
    cuenta_id = post.get('cuenta_pago')
    if cuenta_id and pagos.requiere_comprobante(datos['metodo_pago']):
        datos['cuenta_pago'] = CuentaBancaria.objects.filter(pk=cuenta_id, activa=True).first()

    fecha = parse_date(post.get('fecha_entrega', ''))
    franja = next((f for f in FRANJAS if f[0] == post.get('franja')), None)
    if not (fecha and franja):
        return None, 'Elige el día y el horario de entrega o retiro.'
    promesa = timezone.make_aware(datetime.combine(fecha, time(franja[2])))
    if promesa <= timezone.now() + timedelta(minutes=30):
        return None, 'El horario elegido ya pasó o está demasiado cerca. Elige otro.'
    datos['fecha_promesa'] = promesa
    return datos, None


def _contexto_checkout():
    hoy = timezone.localdate()
    return {'metodos_pago': METODOS_PAGO, 'franjas': FRANJAS, 'zonas': Zona.objects.all(),
            'cuentas': CuentaBancaria.objects.filter(activa=True), 'metodos_comprobante': list(pagos.METODOS_CON_COMPROBANTE),
            'hoy': hoy.isoformat(), 'max_fecha': (hoy + timedelta(days=14)).isoformat()}


# ---------- Tienda ----------

ACTIVOS = ['pendiente', 'confirmado', 'en_camino']


def _resumen_gestion(usuario):
    """Conteos para las pestañas de gestión que se muestran en la tienda al personal."""
    if not usuario.is_authenticated:
        return None
    hoy = timezone.localdate()
    if usuario.role == 'delivery':
        entregas = Venta.objects.filter(modalidad='entrega')
        return {'tipo': 'repartidor',
                'disponibles': entregas.filter(estado='confirmado', repartidor__isnull=True).count(),
                'en_camino': entregas.filter(estado='en_camino', repartidor=usuario).count()}
    if not (usuario.is_staff or usuario.role in ('vendor', 'production')):
        return None
    pedidos = Venta.objects.filter(es_simulado=False)
    return {
        'tipo': 'personal',
        'por_entregar': Venta.objects.filter(estado__in=ACTIVOS).count(),
        'por_confirmar': Venta.objects.filter(estado='pendiente').count(),
        'en_camino': Venta.objects.filter(estado='en_camino').count(),
        'hoy': Venta.objects.filter(estado__in=ACTIVOS, fecha_promesa__date=hoy).count(),
        'por_verificar': pedidos.filter(estado_pago='por_verificar').exclude(estado='cancelado').count(),
        'sin_comprobante': pedidos.filter(estado_pago='pendiente').exclude(estado='cancelado').count(),
    }


def lista_productos(request):
    categoria_id = request.GET.get('categoria')
    query = request.GET.get('q')
    productos = Product.objects.filter(activo=True).select_related('categoria').order_by(
        'categoria__orden', 'categoria__nombre', 'name')
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    if query:
        productos = productos.filter(name__icontains=query)
    catalogo = {str(p.id): {'nombre': p.name, 'precio': str(p.price), 'stock': p.stock}
                for p in Product.objects.filter(activo=True)}
    return render(request, 'tienda/index.html', {
        'categorias': Categoria.objects.filter(productos__activo=True).distinct(),
        'productos': productos,
        'catalogo': catalogo,
        'gestion': _resumen_gestion(request.user),
        **_contexto_checkout(),
    })


def procesar_pedido(request):
    if request.method != 'POST':
        return redirect('lista_productos')
    datos, error = _datos_pedido(request.POST)
    if error:
        messages.error(request, error)
        return redirect('lista_productos')
    try:
        cantidades = _leer_cantidades(request.POST.get('carrito', '[]'))
    except (ValueError, TypeError, KeyError):
        messages.error(request, 'El carrito no es válido.')
        return redirect('lista_productos')
    # en la tienda el tipo lo define la cuenta del cliente (lo asigna el personal), no el formulario
    datos['tipo_cliente'] = request.user.tipo_cliente if request.user.is_authenticated else 'final'
    archivo = request.FILES.get('comprobante')
    referencia = request.POST.get('referencia_pago', '')
    try:
        pagos.validar_comprobante(archivo)
        venta, _ = crear_pedido(cantidades, datos, usuario=request.user, canal='web')
        if pagos.requiere_comprobante(venta.metodo_pago) and (archivo or referencia.strip()):
            pagos.adjuntar_comprobante(venta, archivo, referencia)
    except ErrorOperacion as e:
        messages.error(request, str(e))
        return redirect('lista_productos')
    messages.success(request, f'¡Pedido #TUL-{venta.id} recibido! Total: ${venta.total:.2f}. '
                              f'Promesa: {timezone.localtime(venta.fecha_promesa):%d/%m %H:%M}. Te confirmaremos pronto.',
                     extra_tags='pedido_ok')
    return redirect('mis_pedidos' if request.user.is_authenticated and request.user.role == 'client' else 'lista_productos')


def privacidad(request):
    return render(request, 'tienda/privacidad.html')


def creditos(request):
    productos = Product.objects.exclude(credito_imagen='').order_by('name')
    return render(request, 'tienda/creditos.html', {'productos': productos})


def qr_producto(request, pk):
    """QR del producto generado al momento con una dirección que el celular pueda abrir."""
    producto = get_object_or_404(Product, pk=pk)
    destino = qr.base_publica(request) + reverse('trazabilidad_producto', args=[producto.pk])
    return HttpResponse(qr.png(destino), content_type='image/png')


def qr_lote(request, codigo):
    lote = get_object_or_404(Lote, codigo=codigo)
    destino = qr.base_publica(request) + reverse('trazabilidad_lote', args=[lote.codigo])
    return HttpResponse(qr.png(destino), content_type='image/png')


def trazabilidad_producto(request, pk):
    producto = get_object_or_404(Product, pk=pk)
    lotes = producto.lotes.filter(estado__in=['liberado', 'vencido']).order_by('-fecha_evento')[:10]
    return render(request, 'tienda/trazabilidad_producto.html', {'producto': producto, 'lotes': lotes})


def trazabilidad_lote(request, codigo):
    """Consulta pública del QR: solo producto, lote e información autorizada (sin cantidades ni clientes)."""
    lote = get_object_or_404(Lote.objects.select_related('producto', 'receta'), codigo=codigo)
    insumos = lote.consumos.select_related('insumo', 'recepcion_origen__proveedor')
    controles = lote.registros_pcc.select_related('punto').order_by('fecha_evento')
    return render(request, 'tienda/trazabilidad_lote.html', {'lote': lote, 'insumos': insumos, 'controles': controles})


# ---------- Reportes (administración) ----------

@staff_member_required
def panel_reportes(request):
    metodo = request.GET.get('metodo')
    ventas = Venta.objects.prefetch_related('detalles__producto').order_by('-fecha')
    if request.GET.get('simulados') != '1':
        ventas = ventas.filter(es_simulado=False)
    if metodo:
        ventas = ventas.filter(metodo_pago=metodo)
    total_recaudado = ventas.exclude(estado='cancelado').aggregate(Sum('total'))['total__sum'] or 0
    validas = ventas.exclude(estado='cancelado')
    por_tipo = [(n, validas.filter(tipo_cliente=c).count(), validas.filter(tipo_cliente=c).aggregate(t=Sum('total'))['t'] or 0)
                for c, n in TIPOS_CLIENTE]
    por_producto = (DetalleVenta.objects.filter(venta__in=validas, producto__isnull=False)
                    .values('producto__name', 'producto__categoria__nombre')
                    .annotate(unidades=Sum('cantidad'), monto=Sum('subtotal')).order_by('-monto')[:10])
    return render(request, 'tienda/reportes.html', {
        'por_tipo': por_tipo, 'por_producto': por_producto,
        'ventas_tabla': ventas[:300],
        'ventas': ventas,
        'total_recaudado': total_recaudado,
        'total_ventas_count': ventas.count(),
        'metodo_seleccionado': metodo,
        'metodos_pago': METODOS_PAGO,
    })


@staff_member_required
def exportar_ventas_excel(request):
    """Reporte operativo con datos personales: solo para personal autorizado."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="Reporte_Ventas_Tulcan.csv"'
    response.write('﻿')
    writer = csv.writer(response)
    writer.writerow(['ID Pedido', 'Cliente', 'Teléfono', 'Dirección (Tulcán)', 'Productos', 'Canal', 'Modalidad',
                     'Método de Pago', 'Total ($)', 'Estado', 'Recibido', 'Promesa', 'Entregado', 'OTIF',
                     'Lead time (min)'])
    for venta in Venta.objects.prefetch_related('detalles__producto', 'incidencias').order_by('-fecha'):
        def f(dt):
            return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M') if dt else ''
        writer.writerow([
            f'#TUL-{venta.id}', venta.cliente_nombre, venta.telefono, venta.direccion,
            ', '.join(f"{d.cantidad} x {d.producto.name if d.producto else '(eliminado)'}" for d in venta.detalles.all()),
            venta.get_canal_display(), venta.get_modalidad_display(), venta.metodo_pago, f'{venta.total:.2f}',
            venta.get_estado_display(), f(venta.fecha), f(venta.fecha_promesa), f(venta.entregado_en),
            'Sí' if venta.otif else ('No' if venta.estado == 'entregado' else ''),
            venta.lead_time_min if venta.lead_time_min is not None else '',
        ])
    return response


# ---------- Cuentas ----------

def registro(request):
    """Registro público solo para clientes; los demás roles los crea el administrador."""
    if request.user.is_authenticated:
        return redirect('despues_login')
    form = RegistroForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        usuario = form.save()
        grupo = Group.objects.filter(name=GRUPO_POR_ROL['client']).first()
        if grupo:
            usuario.groups.add(grupo)
        login(request, usuario, backend='tienda.backends.UsuarioOCorreoBackend')
        messages.success(request, f'¡Bienvenido, {usuario.first_name or usuario.username}!')
        return redirect('despues_login')
    return render(request, 'tienda/registro.html', {'form': form})


@login_required
def despues_login(request):
    """Lleva a cada usuario a la pestaña de su perfil."""
    if request.user.role in INICIO_POR_ROL and request.user.role != 'client':
        return redirect(INICIO_POR_ROL[request.user.role])
    if request.user.is_staff:
        return redirect('panel_reportes')
    return redirect(INICIO_POR_ROL.get(request.user.role, 'lista_productos'))


# ---------- Cliente ----------

@rol_requerido('client')
def mis_pedidos(request):
    pedidos = (request.user.compras.select_related('repartidor')
               .prefetch_related('detalles__producto', 'detalles__asignaciones__lote').order_by('-fecha'))
    return render(request, 'tienda/mis_pedidos.html', {
        'pedidos': pedidos, 'cuentas': CuentaBancaria.objects.filter(activa=True),
        'metodos_comprobante': pagos.METODOS_CON_COMPROBANTE})


@require_POST
@rol_requerido('client')
def cliente_reclamo(request, pk):
    venta = get_object_or_404(Venta, pk=pk, cliente=request.user)
    try:
        registrar_incidencia(venta, 'reclamo', request.POST.get('descripcion', ''), request.user)
        messages.success(request, 'Recibimos tu reclamo. Te contactaremos.')
    except ErrorOperacion as e:
        messages.error(request, str(e))
    return redirect('mis_pedidos')


# ---------- Vendedor ----------

@rol_requerido('vendor')
def vendedor_productos(request):
    productos = Product.objects.filter(vendor=request.user).select_related('categoria').order_by('-activo', 'name')
    return render(request, 'tienda/vendedor_productos.html', {'productos': productos})


@rol_requerido('vendor')
def vendedor_producto_form(request, pk=None):
    producto = get_object_or_404(Product, pk=pk, vendor=request.user) if pk else None
    form = ProductoForm(request.POST or None, request.FILES or None, instance=producto)
    if request.method == 'POST' and form.is_valid():
        producto = form.save(commit=False)
        producto.vendor = request.user
        producto.save()
        messages.success(request, f'Producto "{producto.name}" guardado. El inventario se carga liberando lotes de producción.')
        return redirect('vendedor_productos')
    return render(request, 'tienda/vendedor_producto_form.html', {'form': form, 'producto': producto})


@require_POST
@rol_requerido('vendor')
def vendedor_producto_eliminar(request, pk):
    """No se borra: se desactiva para conservar ventas, lotes y análisis (sección 5.5.4)."""
    producto = get_object_or_404(Product, pk=pk, vendor=request.user)
    producto.activo = not producto.activo
    producto.save(update_fields=['activo'])
    estado = 'activado' if producto.activo else 'desactivado (ya no aparece en la tienda; su historial se conserva)'
    messages.success(request, f'Producto "{producto.name}" {estado}.')
    return redirect('vendedor_productos')


@rol_requerido('vendor')
def vendedor_ventas(request):
    detalles = (DetalleVenta.objects.filter(producto__vendor=request.user).exclude(venta__estado='cancelado')
                .select_related('venta', 'producto').order_by('-venta__fecha'))
    total = detalles.aggregate(Sum('subtotal'))['subtotal__sum'] or 0
    return render(request, 'tienda/vendedor_ventas.html', {'detalles': detalles, 'total': total})


# ---------- Gestión de pedidos (vendedor, responsable, administración) ----------

@rol_requerido('vendor', 'production')
def gestion_pedidos(request):
    estado = request.GET.get('estado', 'por_entregar')
    pedidos = Venta.objects.prefetch_related('detalles__producto').select_related('zona', 'repartidor')
    if estado == 'por_entregar':
        pedidos = pedidos.filter(estado__in=ACTIVOS)
    elif estado == 'hoy':
        pedidos = pedidos.filter(estado__in=ACTIVOS, fecha_promesa__date=timezone.localdate())
    elif estado:
        pedidos = pedidos.filter(estado=estado)
    pedidos = pedidos.order_by('fecha_promesa', 'fecha')[:200]
    estados = [('por_entregar', 'Por entregar', Venta.objects.filter(estado__in=ACTIVOS).count()),
               ('hoy', 'Para hoy', Venta.objects.filter(estado__in=ACTIVOS, fecha_promesa__date=timezone.localdate()).count())]
    estados += [(e, nombre, Venta.objects.filter(estado=e).count()) for e, nombre in Venta.ESTADO_CHOICES]
    return render(request, 'tienda/gestion_pedidos.html', {'pedidos': pedidos, 'estado': estado, 'estados': estados})


@rol_requerido('vendor', 'production')
def gestion_pedido(request, pk):
    venta = get_object_or_404(Venta.objects.prefetch_related('detalles__producto', 'detalles__asignaciones__lote',
                                                             'incidencias'), pk=pk)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        try:
            if accion == 'confirmar':
                cantidades = {d.id: int(request.POST.get(f'conf_{d.id}', d.cantidad)) for d in venta.detalles.all()}
                confirmar_pedido(venta, request.user, cantidades)
                messages.success(request, f'Pedido #TUL-{venta.id} confirmado.')
            elif accion == 'cancelar':
                cancelar_pedido(venta, request.user, request.POST.get('motivo', '').strip())
                messages.success(request, f'Pedido #TUL-{venta.id} cancelado; el inventario fue devuelto.')
            elif accion == 'retirado':
                if venta.modalidad != 'retiro' or venta.estado != 'confirmado':
                    raise ErrorOperacion('Solo un pedido confirmado para retiro puede marcarse como retirado.')
                venta.estado, venta.entregado_en = 'entregado', timezone.now()
                venta.save(update_fields=['estado', 'entregado_en'])
                messages.success(request, f'Pedido #TUL-{venta.id} retirado por el cliente.')
            elif accion == 'incidencia':
                producto = Product.objects.filter(pk=request.POST.get('producto') or None).first()
                registrar_incidencia(venta, request.POST.get('tipo', 'reclamo'), request.POST.get('descripcion', ''),
                                     request.user, producto=producto, cantidad=int(request.POST.get('cantidad') or 0),
                                     destino=request.POST.get('destino', ''))
                messages.success(request, 'Incidencia registrada.')
        except ValueError:
            messages.error(request, 'Las cantidades deben ser números enteros.')
        except ErrorOperacion as e:
            messages.error(request, str(e))
        return redirect('gestion_pedido', venta.id)
    from planta.models import Incidencia
    return render(request, 'tienda/gestion_pedido.html', {
        'venta': venta, 'tipos_incidencia': Incidencia.TIPOS, 'destinos': Incidencia.DESTINOS[1:]})


@rol_requerido('vendor', 'production')
def pedido_telefonico(request):
    """Registro de pedidos por teléfono o mostrador con el mismo flujo que la tienda (experimento E2)."""
    productos = list(Product.objects.filter(activo=True).order_by('name'))
    if request.method == 'POST':
        inicio = request.POST.get('inicio_captura')
        datos, error = _datos_pedido(request.POST)
        canal = request.POST.get('canal', 'telefono')
        if canal not in ('telefono', 'mostrador'):
            error = 'Canal no válido.'
        if not error:
            try:
                cantidades = _leer_cantidades(post=request.POST, productos=productos)
                if inicio:
                    segundos = (timezone.now() - datetime.fromisoformat(inicio)).total_seconds()
                    datos['observaciones'] = (datos['observaciones'] + f' [captura: {round(segundos)} s]').strip()
                venta, _ = crear_pedido(cantidades, datos, canal=canal, registrado_por=request.user)
                messages.success(request, f'Pedido #TUL-{venta.id} registrado por {venta.get_canal_display().lower()}.')
                return redirect('gestion_pedido', venta.id)
            except ValueError:
                error = 'Las cantidades deben ser números enteros positivos.'
            except ErrorOperacion as e:
                error = str(e)
        messages.error(request, error)
    return render(request, 'tienda/pedido_telefonico.html', {
        'productos': productos, 'tipos_cliente': TIPOS_CLIENTE, 'inicio': timezone.now().isoformat(), 'post': request.POST, **_contexto_checkout()})


# ---------- Repartidor ----------

@rol_requerido('delivery')
def repartidor_entregas(request):
    ventas = Venta.objects.filter(modalidad='entrega').prefetch_related('detalles__producto').select_related('zona')
    return render(request, 'tienda/repartidor_entregas.html', {
        'disponibles': ventas.filter(estado='confirmado', repartidor__isnull=True).order_by('fecha_promesa', 'zona__nombre'),
        'en_camino': ventas.filter(estado='en_camino', repartidor=request.user).order_by('fecha_promesa'),
        'entregados': ventas.filter(estado='entregado', repartidor=request.user).order_by('-entregado_en')[:20],
    })


@require_POST
@rol_requerido('delivery')
def repartidor_tomar(request, pk):
    # El filtro evita que dos repartidores tomen el mismo pedido
    tomado = Venta.objects.filter(pk=pk, estado='confirmado', modalidad='entrega', repartidor__isnull=True).update(
        repartidor=request.user, estado='en_camino', salida_en=timezone.now())
    if tomado:
        messages.success(request, f'Tomaste el pedido #TUL-{pk}. ¡Buen viaje!')
    else:
        messages.error(request, f'El pedido #TUL-{pk} ya no está disponible.')
    return redirect('repartidor_entregas')


@require_POST
@rol_requerido('delivery')
def repartidor_entregar(request, pk):
    venta = get_object_or_404(Venta, pk=pk, repartidor=request.user, estado='en_camino')
    venta.estado = 'entregado'
    venta.entregado_en = timezone.now()
    venta.save(update_fields=['estado', 'entregado_en'])
    a_tiempo = 'a tiempo ✔' if venta.a_tiempo else 'fuera del horario prometido'
    messages.success(request, f'Pedido #TUL-{pk} entregado ({a_tiempo}).')
    return redirect('repartidor_entregas')


@require_POST
@rol_requerido('delivery')
def repartidor_incidencia(request, pk):
    venta = get_object_or_404(Venta, pk=pk, repartidor=request.user)
    try:
        registrar_incidencia(venta, request.POST.get('tipo', 'no_recibido'), request.POST.get('descripcion', ''),
                             request.user)
        messages.success(request, f'Incidencia del pedido #TUL-{pk} registrada.')
    except ErrorOperacion as e:
        messages.error(request, str(e))
    return redirect('repartidor_entregas')


# ---------- Pagos y cuentas bancarias ----------

def _puede_gestionar_cuentas(usuario):
    return usuario.is_staff or usuario.role == 'production'


@rol_requerido('vendor', 'production')
def gestion_pagos(request):
    if request.method == 'POST':
        venta = get_object_or_404(Venta, pk=request.POST.get('venta'))
        accion = request.POST.get('accion')
        try:
            if accion == 'verificar':
                pagos.verificar_pago(venta, request.user, request.POST.get('nota', ''))
                messages.success(request, f'Pago del pedido #TUL-{venta.id} verificado.')
            elif accion == 'rechazar':
                pagos.rechazar_pago(venta, request.user, request.POST.get('nota', ''))
                messages.success(request, f'Pago del pedido #TUL-{venta.id} rechazado; el cliente verá el motivo.')
            elif accion == 'efectivo':
                pagos.registrar_cobro_efectivo(venta, request.user)
                messages.success(request, f'Cobro en efectivo del pedido #TUL-{venta.id} registrado.')
        except ErrorOperacion as e:
            messages.error(request, str(e))
        return redirect(request.get_full_path())

    estado = request.GET.get('estado', 'por_verificar')
    simulados = request.GET.get('simulados') == '1'
    base = Venta.objects.exclude(estado='cancelado')
    if not simulados:
        base = base.filter(es_simulado=False)
    estados = [(c, n, base.filter(estado_pago=c).count()) for c, n in Venta.ESTADO_PAGO_CHOICES]
    pedidos = base.filter(estado_pago=estado) if estado else base
    pedidos = pedidos.select_related('cuenta_pago', 'pago_verificado_por').order_by('-fecha')[:200]
    por_cobrar = base.filter(estado_pago__in=['pendiente', 'por_verificar', 'rechazado', 'contra_entrega']
                             ).aggregate(t=Sum('total'))['t'] or 0
    return render(request, 'tienda/gestion_pagos.html', {
        'pedidos': pedidos, 'estado': estado, 'estados': estados, 'simulados': simulados, 'por_cobrar': por_cobrar,
        'cuentas': CuentaBancaria.objects.all(), 'puede_cuentas': _puede_gestionar_cuentas(request.user)})


@login_required
def comprobante_pago(request, pk):
    """Sirve el comprobante solo al personal autorizado o al cliente dueño del pedido."""
    venta = get_object_or_404(Venta, pk=pk)
    personal = request.user.is_staff or request.user.role in ('vendor', 'production')
    if not (personal or (venta.cliente_id and venta.cliente_id == request.user.id)) or not venta.comprobante_pago:
        raise Http404
    return FileResponse(venta.comprobante_pago.open('rb'), filename=f'comprobante_TUL-{venta.id}{venta.comprobante_pago.name[-5:]}')


@login_required
def cuentas_bancarias(request, pk=None):
    if not _puede_gestionar_cuentas(request.user):
        messages.error(request, 'Solo el administrador o el responsable pueden gestionar las cuentas.')
        return redirect('gestion_pagos')
    cuenta = get_object_or_404(CuentaBancaria, pk=pk) if pk else None
    if request.method == 'POST' and request.POST.get('accion') == 'activar' and cuenta:
        cuenta.activa = not cuenta.activa
        cuenta.save(update_fields=['activa'])
        messages.success(request, f'Cuenta {"activada" if cuenta.activa else "desactivada"}.')
        return redirect('cuentas_bancarias')
    form = CuentaBancariaForm(request.POST or None, request.FILES or None, instance=cuenta)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Cuenta guardada. Ya aparece a los clientes que pagan por transferencia o QR.')
        return redirect('cuentas_bancarias')
    return render(request, 'tienda/cuentas_bancarias.html', {
        'form': form, 'cuenta': cuenta, 'cuentas': CuentaBancaria.objects.all()})


@require_POST
@rol_requerido('client')
def cliente_comprobante(request, pk):
    venta = get_object_or_404(Venta, pk=pk, cliente=request.user)
    cuenta = CuentaBancaria.objects.filter(pk=request.POST.get('cuenta_pago') or None, activa=True).first()
    try:
        pagos.adjuntar_comprobante(venta, request.FILES.get('comprobante'), request.POST.get('referencia_pago', ''), cuenta)
        messages.success(request, f'Recibimos tu comprobante del pedido #TUL-{venta.id}. Lo verificaremos pronto.')
    except ErrorOperacion as e:
        messages.error(request, str(e))
    return redirect('mis_pedidos')
