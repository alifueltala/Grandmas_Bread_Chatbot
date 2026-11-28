from django import forms
from django.utils import timezone

from tienda.models import Product
from .models import RecepcionInsumo, Sobrante, Faltante, Lote, DetallePlan, DespachoCEDI, Insumo, Proveedor


class EstiloMixin:
    """Aplica las clases de Bootstrap a todos los campos."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            w = campo.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs['class'] = 'form-check-input'
            elif isinstance(w, forms.Select):
                w.attrs['class'] = 'form-select'
            else:
                w.attrs['class'] = 'form-control'


class LoteForm(EstiloMixin, forms.Form):
    producto = forms.ModelChoiceField(Product.objects.filter(activo=True).order_by('name'))
    detalle_plan = forms.ModelChoiceField(DetallePlan.objects.none(), required=False, label='Línea del plan aprobado',
                                          help_text='Opcional: vincula el lote con el plan del día')
    tanda = forms.IntegerField(min_value=1, initial=1)
    cantidad_producida = forms.IntegerField(min_value=1, label='Unidades producidas')
    cantidad_aceptada = forms.IntegerField(min_value=0, label='Unidades aceptadas en verificación')
    observacion = forms.CharField(required=False, max_length=250, label='Observación')

    def __init__(self, *args, fecha=None, **kwargs):
        super().__init__(*args, **kwargs)
        fecha = fecha or timezone.localdate()
        self.fields['detalle_plan'].queryset = (DetallePlan.objects.filter(plan__fecha=fecha, plan__estado='aprobado')
                                                .select_related('producto', 'plan'))
        self.fields['detalle_plan'].label_from_instance = (
            lambda d: f'{d.producto.name} — aprobado {d.cantidad_aprobada}, producido {d.cantidad_producida}')

    def clean(self):
        datos = super().clean()
        dp = datos.get('detalle_plan')
        if dp and datos.get('producto') and dp.producto != datos['producto']:
            self.add_error('detalle_plan', 'La línea del plan corresponde a otro producto.')
        if (datos.get('cantidad_aceptada') or 0) > (datos.get('cantidad_producida') or 0):
            self.add_error('cantidad_aceptada', 'No puede superar las unidades producidas.')
        return datos


class RecepcionForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = RecepcionInsumo
        fields = ('insumo', 'proveedor', 'cantidad', 'lote_proveedor', 'fecha_vencimiento', 'aceptado', 'observacion')
        widgets = {'fecha_vencimiento': forms.DateInput(attrs={'type': 'date'})}

    def clean_cantidad(self):
        c = self.cleaned_data['cantidad']
        if c <= 0:
            raise forms.ValidationError('Debe ser mayor que cero.')
        return c


class SobranteForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = Sobrante
        fields = ('producto', 'lote', 'cantidad', 'destino', 'motivo')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Product.objects.filter(activo=True).order_by('name')
        self.fields['lote'].queryset = Lote.objects.filter(estado__in=['liberado', 'vencido']).order_by('-fecha_evento')
        self.fields['cantidad'].min_value = 1

    def clean(self):
        datos = super().clean()
        if datos.get('lote') and datos.get('producto') and datos['lote'].producto != datos['producto']:
            self.add_error('lote', 'El lote corresponde a otro producto.')
        return datos


class FaltanteForm(EstiloMixin, forms.ModelForm):
    canal = forms.ChoiceField(choices=(('mostrador', 'Mostrador'), ('telefono', 'Teléfono'), ('web', 'Web')))

    class Meta:
        model = Faltante
        fields = ('producto', 'cantidad', 'canal', 'motivo', 'observacion')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Product.objects.filter(activo=True).order_by('name')


class DespachoForm(EstiloMixin, forms.ModelForm):
    class Meta:
        model = DespachoCEDI
        fields = ('destino', 'condiciones_conservacion')


class LineaDespachoForm(EstiloMixin, forms.Form):
    lote = forms.ModelChoiceField(Lote.objects.none(), required=False)
    cantidad = forms.IntegerField(min_value=1, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['lote'].queryset = Lote.objects.filter(estado='liberado').select_related('producto').order_by('-fecha_evento')
        self.fields['lote'].label_from_instance = lambda l: f'{l.codigo} — {l.producto.name} (disp. {l.disponible})'


LineaDespachoFormSet = forms.formset_factory(LineaDespachoForm, extra=4)
