import os
import uuid
from io import BytesIO
from pathlib import Path

import qrcode
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.files import File
from django.core.files.storage import FileSystemStorage
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse


ALCANCES = (('regional', 'Regional'), ('nacional', 'Nacional'), ('internacional', 'Internacional'))
TIPOS_CLIENTE = (('final', 'Consumidor final'), ('minorista', 'Minorista'), ('mayorista', 'Mayorista'))


class Zona(models.Model):
    """Zona de reparto para agrupar clientes (sección 5.3.4)."""
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    alcance = models.CharField(max_length=15, choices=ALCANCES, default='regional',
                               help_text='Nivel de la red de distribución')

    class Meta:
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class User(AbstractUser):
    ROLE_CHOICES = (
        ('client', 'Cliente'),
        ('vendor', 'Vendedor'),
        ('delivery', 'Repartidor'),
        ('production', 'Responsable de producción'),
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='client')
    telefono = models.CharField(max_length=50, blank=True)
    direccion = models.CharField(max_length=250, blank=True)
    referencia_acceso = models.CharField(max_length=250, blank=True, help_text='Indicaciones para llegar (separado de las coordenadas)')
    zona = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    tipo_cliente = models.CharField(max_length=10, choices=TIPOS_CLIENTE, default='final')


class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True, null=True)
    orden = models.PositiveIntegerField(default=0, help_text='Posición en la tienda')

    class Meta:
        ordering = ['orden', 'nombre']

    def __str__(self):
        return self.nombre


class Product(models.Model):
    UNIDAD_CHOICES = (('unidad', 'Unidad'), ('paquete', 'Paquete'), ('kg', 'Kilogramo'))

    vendor = models.ForeignKey(User, on_delete=models.CASCADE, limit_choices_to={'role': 'vendor'})
    name = models.CharField(max_length=150, verbose_name="Nombre del producto")
    description = models.TextField(verbose_name="Descripción")
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Precio")
    stock = models.PositiveIntegerField(default=0, verbose_name="Disponible para venta",
                                        help_text='Se actualiza solo con movimientos de inventario (kardex)')
    unidad = models.CharField(max_length=10, choices=UNIDAD_CHOICES, default='unidad')
    peso_unitario_kg = models.DecimalField(max_digits=8, decimal_places=3, default=0,
                                           verbose_name='Peso por unidad (kg)', help_text='Para expresar el desperdicio en kilogramos')
    vida_util_horas = models.PositiveIntegerField(default=24, verbose_name='Vida útil comercial (horas)',
                                                  help_text='Criterio validado por el responsable para este producto')
    criterio_vida_util = models.CharField(max_length=250, blank=True, verbose_name='Fundamento de la vida útil')
    requiere_frio = models.BooleanField(default=False, verbose_name='Requiere cadena de frío')
    lote_minimo = models.PositiveIntegerField(default=1, verbose_name='Lote mínimo de producción (unidades)')
    capacidad_diaria = models.PositiveIntegerField(null=True, blank=True, verbose_name='Capacidad máxima diaria (unidades)')
    activo = models.BooleanField(default=True, help_text='Los productos no se borran: se desactivan para conservar el historial')
    image = models.ImageField(upload_to='products/', verbose_name="Foto del producto", blank=True)
    credito_imagen = models.CharField(max_length=300, blank=True, verbose_name='Crédito de la foto',
                                      help_text='Autor, licencia y fuente si la foto no es propia')
    latitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="Latitud", null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, verbose_name="Longitud", null=True, blank=True)
    qr_code = models.ImageField(upload_to='qrs/', blank=True, null=True)
    qr_data = models.CharField(max_length=300, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, null=True, blank=True, related_name='productos')

    def url_trazabilidad(self):
        from .qr import base_publica
        return base_publica() + reverse('trazabilidad_producto', args=[self.pk])

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # El QR solo contiene el enlace público; no expone stock ni datos sensibles (sección 5.3.4)
        contenido = self.url_trazabilidad()
        if self.qr_data != contenido or not self.qr_code:
            if self.qr_code:
                self.qr_code.delete(save=False)
            buffer = BytesIO()
            qrcode.make(contenido).save(buffer, format='PNG')
            self.qr_code.save(f'qr_producto_{self.pk}.png', File(buffer), save=False)
            self.qr_data = contenido
            super().save(update_fields=['qr_code', 'qr_data'])

    def __str__(self):
        return self.name


class AlmacenamientoPrivado(FileSystemStorage):
    """Carpeta fuera de /media/ (settings.PRIVATE_MEDIA_ROOT): no tiene URL pública."""

    @property
    def base_location(self):
        return settings.PRIVATE_MEDIA_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError('Los archivos privados se sirven solo mediante una vista con control de acceso.')


def almacenamiento_privado():
    return AlmacenamientoPrivado()


def ruta_comprobante(instancia, nombre):
    return f'comprobantes/{instancia.fecha:%Y/%m}/{uuid.uuid4().hex}{Path(nombre).suffix.lower()}'


class CuentaBancaria(models.Model):
    """Cuenta o QR donde los clientes pagan por transferencia o Deuna."""
    TIPOS = (('ahorros', 'Ahorros'), ('corriente', 'Corriente'), ('qr', 'Solo QR (Deuna u otro)'))
    banco = models.CharField(max_length=100, help_text='Ej.: Banco Pichincha')
    tipo = models.CharField(max_length=10, choices=TIPOS, default='ahorros')
    numero = models.CharField(max_length=30, blank=True, verbose_name='Número de cuenta')
    titular = models.CharField(max_length=150)
    identificacion = models.CharField(max_length=13, blank=True, verbose_name='Cédula o RUC del titular')
    correo = models.EmailField(blank=True, verbose_name='Correo para comprobantes')
    qr_imagen = models.ImageField(upload_to='pagos/', blank=True, verbose_name='Imagen del QR (Deuna u otro)',
                                  help_text='Descárgala desde la app de tu banco y súbela aquí')
    instrucciones = models.CharField(max_length=250, blank=True)
    activa = models.BooleanField(default=True)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['orden', 'banco']
        verbose_name = 'Cuenta bancaria / QR'
        verbose_name_plural = 'Cuentas bancarias / QR'

    def __str__(self):
        return f'{self.banco} {self.get_tipo_display()} {self.numero}'.strip()


class Venta(models.Model):
    """Pedido de un cliente (Pedido en el modelo de la sección 5.5.4)."""
    ESTADO_CHOICES = (
        ('pendiente', 'Recibido'),
        ('confirmado', 'Confirmado'),
        ('en_camino', 'En camino'),
        ('entregado', 'Entregado'),
        ('cancelado', 'Cancelado'),
    )
    CANAL_CHOICES = (
        ('web', 'Tienda en línea'),
        ('telefono', 'Teléfono'),
        ('mostrador', 'Mostrador'),
        ('api', 'API / sistema externo'),
    )
    MODALIDAD_CHOICES = (('entrega', 'Entrega a domicilio'), ('retiro', 'Retiro en planta'))

    cliente = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='compras')
    repartidor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='entregas',
                                   limit_choices_to={'role': 'delivery'})
    registrado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='pedidos_registrados',
                                       help_text='Usuario que capturó el pedido (teléfono/mostrador)')
    estado = models.CharField(max_length=20, choices=ESTADO_CHOICES, default='pendiente')
    canal = models.CharField(max_length=20, choices=CANAL_CHOICES, default='web')
    modalidad = models.CharField(max_length=20, choices=MODALIDAD_CHOICES, default='entrega')
    cliente_nombre = models.CharField(max_length=150)
    telefono = models.CharField(max_length=50)
    direccion = models.CharField(max_length=250, blank=True)
    referencia_acceso = models.CharField(max_length=250, blank=True)
    zona = models.ForeignKey(Zona, on_delete=models.SET_NULL, null=True, blank=True)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    tipo_cliente = models.CharField(max_length=10, choices=TIPOS_CLIENTE, default='final')
    metodo_pago = models.CharField(max_length=100)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    fecha_promesa = models.DateTimeField(null=True, blank=True, verbose_name='Promesa de entrega/retiro')
    acepta_privacidad = models.BooleanField(default=False)
    observaciones = models.TextField(blank=True)
    motivo_cancelacion = models.CharField(max_length=250, blank=True)
    clave_idempotencia = models.CharField(max_length=100, unique=True, null=True, blank=True)
    es_simulado = models.BooleanField(default=False, help_text='Dato de demostración; no usar como resultado')
    ESTADO_PAGO_CHOICES = (
        ('contra_entrega', 'Efectivo contra entrega'),
        ('pendiente', 'Pendiente de comprobante'),
        ('por_verificar', 'Por verificar'),
        ('verificado', 'Verificado'),
        ('rechazado', 'Rechazado'),
    )
    estado_pago = models.CharField(max_length=15, choices=ESTADO_PAGO_CHOICES, default='pendiente')
    referencia_pago = models.CharField(max_length=60, blank=True, verbose_name='N.º de comprobante o referencia')
    comprobante_pago = models.FileField(upload_to=ruta_comprobante, storage=almacenamiento_privado, blank=True,
                                        validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp', 'pdf'])])
    cuenta_pago = models.ForeignKey(CuentaBancaria, on_delete=models.SET_NULL, null=True, blank=True,
                                    verbose_name='Cuenta a la que pagó')
    pago_verificado_por = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    pago_verificado_en = models.DateTimeField(null=True, blank=True)
    nota_pago = models.CharField(max_length=250, blank=True)
    fecha = models.DateTimeField(auto_now_add=True, verbose_name='Recibido en')
    confirmado_en = models.DateTimeField(null=True, blank=True)
    salida_en = models.DateTimeField(null=True, blank=True)
    entregado_en = models.DateTimeField(null=True, blank=True)
    cancelado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Pedido'
        verbose_name_plural = 'Pedidos'

    def __str__(self):
        return f"Pedido #TUL-{self.id} - {self.cliente_nombre} (${self.total})"

    @property
    def completo(self):
        return all(d.cantidad_confirmada in (None, d.cantidad) for d in self.detalles.all())

    @property
    def a_tiempo(self):
        if not (self.entregado_en and self.fecha_promesa):
            return None
        return self.entregado_en <= self.fecha_promesa

    @property
    def otif(self):
        return bool(self.estado == 'entregado' and self.a_tiempo and self.completo
                    and not self.incidencias.exists())

    @property
    def lead_time_min(self):
        if self.entregado_en and self.confirmado_en:
            return round((self.entregado_en - self.confirmado_en).total_seconds() / 60)
        return None


class DetalleVenta(models.Model):
    """Línea de pedido: cantidad solicitada y cantidad confirmada."""
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    cantidad = models.PositiveIntegerField(verbose_name='Cantidad solicitada')
    cantidad_confirmada = models.PositiveIntegerField(null=True, blank=True)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = 'Línea de pedido'
        verbose_name_plural = 'Líneas de pedido'

    def __str__(self):
        return f"Detalle {self.id} - Pedido #{self.venta.id}"
