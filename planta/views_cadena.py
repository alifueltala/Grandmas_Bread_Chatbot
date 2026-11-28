"""Pantallas de los módulos de la cadena de suministro (abastecimiento, producción, inventarios,
distribución, clientes, talento humano y red de distribución)."""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Sum, Count, Max
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone

from tienda.models import User, Venta, TIPOS_CLIENTE
from . import cadena
from .forms import EstiloMixin
from .models import Proveedor, RecepcionInsumo, PuntoCritico, RegistroPCC, Lote
from .views import responsable_requerido, _fecha

GRUPO_POR_ROL = {'client': 'Clientes', 'vendor': 'Vendedores', 'delivery': 'Repartidores',
                 'production': 'Responsables de producción'}


# ---------------------------------------------------------------- Formularios

class ProveedorForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = Proveedor
        fields = ('nombre', 'ruc', 'contacto', 'telefono', 'correo', 'ciudad', 'dias_entrega', 'activo')


class PuntoCriticoForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = PuntoCritico
        fields = ('nombre', 'etapa', 'producto', 'variable', 'unidad', 'limite_min', 'limite_max', 'accion_correctiva')

    def clean(self):
        d = super().clean()
        if d.get('limite_min') is None and d.get('limite_max') is None:
            raise forms.ValidationError('Define al menos un límite (mínimo o máximo).')
        if d.get('limite_min') is not None and d.get('limite_max') is not None and d['limite_min'] > d['limite_max']:
            raise forms.ValidationError('El límite mínimo no puede ser mayor que el máximo.')
        return d


class RegistroPCCForm(EstiloMixin, forms.Form):
    lote = forms.ModelChoiceField(Lote.objects.none())
    punto = forms.ModelChoiceField(PuntoCritico.objects.filter(activo=True), label='Punto crítico')
    valor = forms.DecimalField(max_digits=8, decimal_places=2, label='Valor medido')
    accion_tomada = forms.CharField(required=False, max_length=250, label='Acción tomada (obligatoria si no cumple)')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        desde = timezone.now() - timedelta(days=3)
        self.fields['lote'].queryset = (Lote.objects.filter(fecha_evento__gte=desde)
                                        .exclude(estado='bloqueado').select_related('producto'))
        self.fields['lote'].label_from_instance = lambda l: f'{l.codigo} — {l.producto.name} ({l.get_estado_display()})'

    def clean(self):
        d = super().clean()
        punto, lote, valor = d.get('punto'), d.get('lote'), d.get('valor')
        if punto and lote and punto.producto_id and punto.producto_id != lote.producto_id:
            self.add_error('punto', 'Este punto crítico corresponde a otro producto.')
        if punto and valor is not None and not punto.cumple(valor) and not d.get('accion_tomada', '').strip():
            self.add_error('accion_tomada', f'El valor está fuera del límite: indica la acción correctiva '
                                            f'({punto.accion_correctiva or "p. ej. reprocesar o bloquear el lote"}).')
        return d


class PersonalForm(EstiloMixin, UserCreationForm):
    role = forms.ChoiceField(choices=User.ROLE_CHOICES, label='Rol')
    first_name = forms.CharField(max_length=150, label='Nombre completo')

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'first_name', 'email', 'telefono', 'role')


# ---------------------------------------------------------------- Abastecimiento

@responsable_requerido
def proveedores(request, pk=None):
    proveedor = get_object_or_404(Proveedor, pk=pk) if pk else None
    form = ProveedorForm(request.POST or None, instance=proveedor)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Proveedor guardado.')
        return redirect('cadena_proveedores')
    lista = (Proveedor.objects.annotate(compras=Count('recepcioninsumo'), ultima=Max('recepcioninsumo__fecha_evento'))
             .prefetch_related('insumo_set').order_by('-activo', 'nombre'))
    return render(request, 'planta/cadena/proveedores.html', {'form': form, 'proveedor': proveedor, 'lista': lista})


# ---------------------------------------------------------------- Producción

@responsable_requerido
def pcc(request):
    form_p = PuntoCriticoForm(request.POST if request.POST.get('accion') == 'punto' else None, prefix='p')
    form_r = RegistroPCCForm(request.POST if request.POST.get('accion') == 'registro' else None, prefix='r')
    if request.method == 'POST':
        if request.POST.get('accion') == 'punto' and form_p.is_valid():
            form_p.save()
            messages.success(request, 'Punto crítico de control creado.')
            return redirect('cadena_pcc')
        if request.POST.get('accion') == 'registro' and form_r.is_valid():
            d = form_r.cleaned_data
            r = RegistroPCC.objects.create(lote=d['lote'], punto=d['punto'], valor=d['valor'],
                                           cumple=d['punto'].cumple(d['valor']), accion_tomada=d['accion_tomada'],
                                           registrado_por=request.user)
            if r.cumple:
                messages.success(request, f'Medición registrada: dentro del límite ({d["lote"].codigo}).')
            else:
                messages.error(request, f'Medición FUERA de límite en {d["lote"].codigo}. El lote no podrá liberarse '
                                        'hasta registrar una nueva medición conforme.')
            return redirect('cadena_pcc')
    puntos = []
    for p in PuntoCritico.objects.select_related('producto'):
        regs = p.registros.all()
        total = regs.count()
        puntos.append({'punto': p, 'total': total,
                       'cumplimiento': round(100 * regs.filter(cumple=True).count() / total, 1) if total else None})
    return render(request, 'planta/cadena/pcc.html', {
        'form_p': form_p, 'form_r': form_r, 'puntos': puntos,
        'registros': RegistroPCC.objects.select_related('lote__producto', 'punto', 'registrado_por')[:40]})


@responsable_requerido
def capacidad(request):
    fecha = _fecha(request)
    filas = cadena.capacidad(fecha)
    return render(request, 'planta/cadena/capacidad.html', {'fecha': fecha, 'filas': filas})


@responsable_requerido
def bodega(request):
    return render(request, 'planta/cadena/bodega.html', {
        'lotes': cadena.bodega(), 'insumos': cadena.modelo_inventario_insumos()})


# ---------------------------------------------------------------- Inventarios

@responsable_requerido
def stock(request):
    return render(request, 'planta/cadena/stock.html', {'filas': cadena.stock_productos()})


@responsable_requerido
def modelo_inventario(request):
    return render(request, 'planta/cadena/modelo_inventario.html', {
        'filas': cadena.modelo_inventario_insumos(), 'z': cadena.Z_SERVICIO, 'dias': cadena.DIAS_HISTORIA})


@responsable_requerido
def demanda(request):
    hoy = timezone.localdate()
    simulados = request.GET.get('simulados') == '1'
    fechas, filas = cadena.demanda_proxima(7)
    return render(request, 'planta/cadena/demanda.html', {
        'fechas': fechas, 'filas': filas, 'simulados': simulados,
        'por_tipo': cadena.demanda_por_tipo_cliente(hoy - timedelta(days=27), hoy, simulados)})


# ---------------------------------------------------------------- Distribución y transporte

@responsable_requerido
def rutas(request):
    fecha = _fecha(request)
    return render(request, 'planta/cadena/rutas.html', {'fecha': fecha, 'rutas': cadena.rutas(fecha)})


# ---------------------------------------------------------------- Clientes

@responsable_requerido
def clientes(request):
    tipo = request.GET.get('tipo', '')
    lista = User.objects.filter(role='client').select_related('zona').annotate(
        pedidos=Count('compras'), comprado=Sum('compras__total'), ultima=Max('compras__fecha')).order_by('-comprado')
    if tipo:
        lista = lista.filter(tipo_cliente=tipo)
    if request.method == 'POST':
        cliente = get_object_or_404(User, pk=request.POST.get('cliente'), role='client')
        nuevo = request.POST.get('tipo_cliente')
        if nuevo in dict(TIPOS_CLIENTE):
            cliente.tipo_cliente = nuevo
            cliente.save(update_fields=['tipo_cliente'])
            messages.success(request, f'{cliente.username} ahora es {cliente.get_tipo_cliente_display().lower()}.')
        return redirect(request.get_full_path())
    conteo = [(c, n, User.objects.filter(role='client', tipo_cliente=c).count()) for c, n in TIPOS_CLIENTE]
    return render(request, 'planta/cadena/clientes.html', {
        'lista': lista[:200], 'tipo': tipo, 'conteo': conteo, 'tipos': TIPOS_CLIENTE})


# ---------------------------------------------------------------- Talento humano

@responsable_requerido
def talento(request):
    puede_editar = request.user.is_staff and request.user.is_superuser
    form = PersonalForm(request.POST if request.POST.get('accion') == 'crear' else None)
    if request.method == 'POST':
        if not puede_editar:
            messages.error(request, 'Solo el administrador puede crear o modificar personal.')
            return redirect('cadena_talento')
        if request.POST.get('accion') == 'crear' and form.is_valid():
            with transaction.atomic():
                u = form.save(commit=False)
                u.role = form.cleaned_data['role']
                u.is_staff = u.role == 'production'
                u.save()
                grupo = Group.objects.filter(name=GRUPO_POR_ROL.get(u.role)).first()
                if grupo:
                    u.groups.add(grupo)
            messages.success(request, f'Usuario {u.username} creado como {u.get_role_display().lower()}.')
            return redirect('cadena_talento')
        if request.POST.get('accion') == 'activar':
            u = get_object_or_404(User, pk=request.POST.get('usuario'))
            if u == request.user:
                messages.error(request, 'No puedes desactivar tu propia cuenta.')
            else:
                u.is_active = not u.is_active
                u.save(update_fields=['is_active'])
                messages.success(request, f'{u.username} {"activado" if u.is_active else "desactivado"}.')
            return redirect('cadena_talento')
    roles = []
    for codigo, nombre in User.ROLE_CHOICES:
        if codigo == 'client':
            continue
        roles.append({'nombre': nombre, 'usuarios': User.objects.filter(role=codigo).order_by('username')})
    roles.append({'nombre': 'Administradores', 'usuarios': User.objects.filter(is_superuser=True).order_by('username')})
    return render(request, 'planta/cadena/talento.html', {
        'roles': roles, 'form': form, 'puede_editar': puede_editar,
        'clientes': User.objects.filter(role='client').count()})


# ---------------------------------------------------------------- Red de distribución

@responsable_requerido
def red(request):
    simulados = request.GET.get('simulados') == '1'
    return render(request, 'planta/cadena/red.html', {'red': cadena.red_distribucion(simulados), 'simulados': simulados})
