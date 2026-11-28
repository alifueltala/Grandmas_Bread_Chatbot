from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User, Product, CuentaBancaria


class RegistroForm(UserCreationForm):
    """Registro público: siempre crea clientes. Vendedores, repartidores y responsables los crea el administrador."""
    first_name = forms.CharField(max_length=150, label='Nombre completo')
    acepta_privacidad = forms.BooleanField(label='Acepto el tratamiento de mis datos personales según la política de privacidad')

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'first_name', 'email', 'telefono')
        labels = {'username': 'Usuario', 'email': 'Correo (opcional)', 'telefono': 'Teléfono (opcional)'}

    def save(self, commit=True):
        usuario = super().save(commit=False)
        usuario.role = 'client'
        if commit:
            usuario.save()
        return usuario


class ProductoForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ('name', 'categoria', 'description', 'price', 'unidad', 'peso_unitario_kg', 'vida_util_horas',
                  'criterio_vida_util', 'requiere_frio', 'lote_minimo', 'capacidad_diaria', 'image', 'credito_imagen')
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}


class CuentaBancariaForm(forms.ModelForm):
    class Meta:
        model = CuentaBancaria
        fields = ('banco', 'tipo', 'numero', 'titular', 'identificacion', 'correo', 'qr_imagen', 'instrucciones',
                  'activa', 'orden')

    def clean(self):
        datos = super().clean()
        if datos.get('tipo') != 'qr' and not datos.get('numero'):
            self.add_error('numero', 'Indica el número de cuenta (o elige el tipo "Solo QR").')
        if datos.get('tipo') == 'qr' and not (datos.get('qr_imagen') or (self.instance and self.instance.qr_imagen)):
            self.add_error('qr_imagen', 'Sube la imagen del QR.')
        return datos
