"""Modelo de datos de la planta (Capítulo 5, sección 5.5.4).

Reglas generales:
- Cada registro guarda fecha del evento, fecha de creación y usuario de origen.
- Las cantidades tienen unidad definida; unidades, kilogramos y dinero no se mezclan.
- Las correcciones se hacen con movimientos compensatorios, no borrando registros.
"""
import secrets
from datetime import timedelta
from io import BytesIO

import qrcode
from django.conf import settings
from django.core.files import File
from django.db import models
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

USUARIO = settings.AUTH_USER_MODEL


class Registro(models.Model):
    """Campos de auditoría comunes."""
    fecha_evento = models.DateTimeField(default=timezone.now)
    creado_en = models.DateTimeField(auto_now_add=True)
    registrado_por = models.ForeignKey(USUARIO, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    es_simulado = models.BooleanField(default=False, help_text='Dato de demostración; no usar como resultado')

    class Meta:
        abstract = True


# ---------------------------------------------------------------- Abastecimiento

class Proveedor(models.Model):
    nombre = models.CharField(max_length=150, unique=True)
    ruc = models.CharField(max_length=13, blank=True)
    contacto = models.CharField(max_length=150, blank=True)
    telefono = models.CharField(max_length=50, blank=True)
    correo = models.EmailField(blank=True)
    ciudad = models.CharField(max_length=100, blank=True)
    dias_entrega = models.PositiveIntegerField(default=2, help_text='Tiempo de entrega (lead time) en días')
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'Proveedores'

    def __str__(self):
        return self.nombre


class Insumo(models.Model):
    UNIDADES = (('kg', 'Kilogramo'), ('l', 'Litro'), ('unidad', 'Unidad'))
    nombre = models.CharField(max_length=150, unique=True)
    unidad = models.CharField(max_length=10, choices=UNIDADES, default='kg')
    stock_minimo = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    proveedor_principal = models.ForeignKey(Proveedor, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['nombre']

    def __str__(self):
        return f'{self.nombre} ({self.unidad})'

    @property
    def stock(self):
        return self.movimientos.aggregate(t=Sum('cantidad'))['t'] or 0


class RecepcionInsumo(Registro):
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='recepciones')
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=10, decimal_places=3)
    lote_proveedor = models.CharField(max_length=60, blank=True)
    fecha_vencimiento = models.DateField(null=True, blank=True)
    aceptado = models.BooleanField(default=True)
    observacion = models.CharField(max_length=250, blank=True)

    class Meta:
        verbose_name = 'Recepción de insumo'
        verbose_name_plural = 'Recepciones de insumos'

    def __str__(self):
        return f'{self.insumo.nombre} {self.cantidad} {self.insumo.unidad} ({self.fecha_evento:%d/%m/%Y})'


class MovimientoInsumo(Registro):
    TIPOS = (('recepcion', 'Recepción'), ('consumo', 'Consumo en lote'), ('ajuste', 'Ajuste'))
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='movimientos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    cantidad = models.DecimalField(max_digits=10, decimal_places=3, help_text='Positivo entra, negativo sale')
    motivo = models.CharField(max_length=250, blank=True)
    recepcion = models.ForeignKey(RecepcionInsumo, on_delete=models.PROTECT, null=True, blank=True)
    lote = models.ForeignKey('Lote', on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        verbose_name = 'Movimiento de insumo'
        verbose_name_plural = 'Kardex de insumos'


# ---------------------------------------------------------------- Recetas

class Receta(models.Model):
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT, related_name='recetas')
    version = models.PositiveIntegerField(default=1)
    vigente_desde = models.DateField(default=timezone.localdate)
    rendimiento_tanda = models.PositiveIntegerField(help_text='Unidades que produce una tanda')
    activa = models.BooleanField(default=True)
    notas = models.TextField(blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(USUARIO, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        unique_together = ('producto', 'version')
        ordering = ['producto__name', '-version']

    def __str__(self):
        return f'{self.producto.name} v{self.version}'

    @classmethod
    def vigente(cls, producto, fecha=None):
        fecha = fecha or timezone.localdate()
        return (cls.objects.filter(producto=producto, activa=True, vigente_desde__lte=fecha)
                .order_by('-vigente_desde', '-version').first())


class DetalleReceta(models.Model):
    receta = models.ForeignKey(Receta, on_delete=models.CASCADE, related_name='detalles')
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT)
    cantidad_por_tanda = models.DecimalField(max_digits=10, decimal_places=3)

    def __str__(self):
        return f'{self.insumo.nombre}: {self.cantidad_por_tanda} {self.insumo.unidad}'


# ---------------------------------------------------------------- Planificación

class PlanProduccion(models.Model):
    ESTADOS = (('propuesto', 'Pendiente de aprobación'), ('aprobado', 'Aprobado'), ('rechazado', 'Rechazado'))
    ORIGENES = (('manual', 'Responsable (manual)'), ('agente', 'Agente de planificación'))

    fecha = models.DateField(help_text='Jornada que se planifica')
    origen = models.CharField(max_length=10, choices=ORIGENES)
    estado = models.CharField(max_length=10, choices=ESTADOS, default='propuesto')
    creado_por = models.ForeignKey(USUARIO, on_delete=models.SET_NULL, null=True, related_name='+')
    inicio_planificacion = models.DateTimeField(default=timezone.now)
    plan_listo_en = models.DateTimeField(null=True, blank=True)
    aprobado_por = models.ForeignKey(USUARIO, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    aprobado_en = models.DateTimeField(null=True, blank=True)
    version_modelo = models.CharField(max_length=60, blank=True)
    datos_consultados = models.JSONField(default=dict, blank=True)
    explicacion = models.TextField(blank=True)
    comentario = models.TextField(blank=True)
    es_simulado = models.BooleanField(default=False)

    class Meta:
        ordering = ['-fecha', '-inicio_planificacion']
        verbose_name = 'Plan de producción'
        verbose_name_plural = 'Planes de producción'

    def __str__(self):
        return f'Plan {self.fecha:%d/%m/%Y} ({self.get_origen_display()}) - {self.get_estado_display()}'

    @property
    def minutos_planificacion(self):
        fin = self.aprobado_en or self.plan_listo_en
        if fin:
            return round((fin - self.inicio_planificacion).total_seconds() / 60, 1)
        return None


class DetallePlan(models.Model):
    plan = models.ForeignKey(PlanProduccion, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT)
    demanda_pronosticada = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    pedidos_firmes = models.PositiveIntegerField(default=0)
    stock_utilizable = models.PositiveIntegerField(default=0)
    cantidad_recomendada = models.PositiveIntegerField(default=0, help_text='Cantidad original del plan')
    cantidad_aprobada = models.PositiveIntegerField(null=True, blank=True)
    motivo_ajuste = models.CharField(max_length=250, blank=True)

    class Meta:
        unique_together = ('plan', 'producto')

    @property
    def cantidad_producida(self):
        return self.lotes.filter(estado__in=['liberado', 'vencido']).aggregate(t=Sum('cantidad_aceptada'))['t'] or 0


class Pronostico(models.Model):
    """Pronóstico guardado tal como se calculó (no se sobrescribe al conocer la venta)."""
    producto = models.ForeignKey('tienda.Product', on_delete=models.CASCADE)
    fecha_objetivo = models.DateField()
    modelo = models.CharField(max_length=40)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    datos_hasta = models.DateField(help_text='Último día de datos usado')
    calculado_en = models.DateTimeField(auto_now_add=True)
    detalle_plan = models.ForeignKey(DetallePlan, on_delete=models.SET_NULL, null=True, blank=True)


# ---------------------------------------------------------------- Producción y lotes

class Lote(Registro):
    ESTADOS = (('en_proceso', 'En proceso / verificación'), ('liberado', 'Liberado para venta'),
               ('bloqueado', 'Bloqueado'), ('vencido', 'Vencido'))

    codigo = models.CharField(max_length=40, unique=True, editable=False)
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT, related_name='lotes')
    receta = models.ForeignKey(Receta, on_delete=models.PROTECT, null=True, blank=True)
    detalle_plan = models.ForeignKey(DetallePlan, on_delete=models.SET_NULL, null=True, blank=True, related_name='lotes')
    tanda = models.PositiveIntegerField(default=1)
    cantidad_producida = models.PositiveIntegerField()
    cantidad_aceptada = models.PositiveIntegerField(help_text='Unidades que pasan la verificación')
    estado = models.CharField(max_length=12, choices=ESTADOS, default='en_proceso')
    liberado_en = models.DateTimeField(null=True, blank=True)
    vence_en = models.DateTimeField(null=True, blank=True)
    observacion = models.CharField(max_length=250, blank=True)
    qr_code = models.ImageField(upload_to='qrs/lotes/', blank=True, null=True)

    class Meta:
        ordering = ['-fecha_evento']

    def __str__(self):
        return self.codigo

    def save(self, *args, **kwargs):
        if not self.codigo:
            prefijo = f'L{timezone.localtime(self.fecha_evento):%Y%m%d}-P{self.producto_id}'
            n = Lote.objects.filter(codigo__startswith=prefijo).count() + 1
            self.codigo = f'{prefijo}-{n:02d}'
        if not self.vence_en:
            self.vence_en = self.fecha_evento + timedelta(hours=self.producto.vida_util_horas)
        super().save(*args, **kwargs)
        if not self.qr_code:
            buffer = BytesIO()
            qrcode.make(self.url_publica()).save(buffer, format='PNG')
            self.qr_code.save(f'qr_{self.codigo}.png', File(buffer), save=False)
            super().save(update_fields=['qr_code'])

    def url_publica(self):
        from tienda.qr import base_publica
        return base_publica() + reverse('trazabilidad_lote', args=[self.codigo])

    @property
    def asignado(self):
        return self.asignaciones.aggregate(t=Sum('cantidad'))['t'] or 0

    @property
    def salidas(self):
        sobrantes = self.sobrantes.exclude(destino='venta_posterior').aggregate(t=Sum('cantidad'))['t'] or 0
        despachos = self.lineas_despacho.filter(despacho__estado__in=DespachoCEDI.ESTADOS_CONFIRMADOS).aggregate(
            t=Sum('cantidad'))['t'] or 0
        return sobrantes + despachos

    @property
    def disponible(self):
        if self.estado != 'liberado':
            return 0
        return max(self.cantidad_aceptada - self.asignado - self.salidas, 0)

    @property
    def vencido(self):
        return bool(self.vence_en and self.vence_en <= timezone.now())


class ConsumoLote(models.Model):
    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, related_name='consumos')
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=10, decimal_places=3)
    recepcion_origen = models.ForeignKey(RecepcionInsumo, on_delete=models.SET_NULL, null=True, blank=True,
                                         help_text='Lote del proveedor usado (trazabilidad hacia atrás)')


# ---------------------------------------------------------------- Inventario de producto terminado

class MovimientoInventario(Registro):
    """Kardex de producto terminado: el stock disponible es la suma de estos movimientos."""
    TIPOS = (
        ('inicial', 'Saldo inicial'),
        ('produccion', 'Lote liberado'),
        ('venta', 'Reserva por pedido'),
        ('cancelacion', 'Pedido cancelado'),
        ('devolucion', 'Devolución con reingreso'),
        ('sobrante', 'Salida de sobrante'),
        ('bloqueo', 'Lote bloqueado'),
        ('vencimiento', 'Lote vencido sin vender'),
        ('despacho_cedi', 'Despacho a CEDI'),
        ('ajuste', 'Ajuste con motivo'),
    )
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT, related_name='movimientos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    cantidad = models.IntegerField(help_text='Positivo entra, negativo sale')
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, blank=True)
    venta = models.ForeignKey('tienda.Venta', on_delete=models.PROTECT, null=True, blank=True)
    motivo = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ['-fecha_evento']
        verbose_name = 'Movimiento de inventario'
        verbose_name_plural = 'Kardex de productos'


class AsignacionLote(models.Model):
    """Qué lote abastece cada línea de pedido (un lote puede abastecer varios pedidos)."""
    detalle = models.ForeignKey('tienda.DetalleVenta', on_delete=models.CASCADE, related_name='asignaciones')
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name='asignaciones')
    cantidad = models.PositiveIntegerField()


# ---------------------------------------------------------------- Cierre y servicio posterior

class Sobrante(Registro):
    DESTINOS = (
        ('venta_posterior', 'Venta posterior (sigue disponible)'),
        ('donacion', 'Donación'),
        ('reproceso', 'Reproceso autorizado'),
        ('descarte', 'Descarte'),
    )
    fecha = models.DateField(default=timezone.localdate, help_text='Jornada de cierre')
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT)
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, blank=True, related_name='sobrantes')
    cantidad = models.PositiveIntegerField()
    destino = models.CharField(max_length=20, choices=DESTINOS)
    motivo = models.CharField(max_length=250, blank=True)

    @property
    def peso_kg(self):
        return self.cantidad * self.producto.peso_unitario_kg


class Faltante(Registro):
    """Demanda no atendida (demanda censurada, sección 5.3.2)."""
    MOTIVOS = (('agotado', 'Producto agotado'), ('cancelado', 'Cancelado por la planta'), ('otro', 'Otro'))
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT)
    cantidad = models.PositiveIntegerField()
    canal = models.CharField(max_length=20, default='web')
    motivo = models.CharField(max_length=20, choices=MOTIVOS, default='agotado')
    observacion = models.CharField(max_length=250, blank=True)


class Incidencia(Registro):
    TIPOS = (('reclamo', 'Reclamo'), ('devolucion', 'Devolución'), ('entrega_parcial', 'Entrega parcial'),
             ('no_recibido', 'No recibido'), ('error_registro', 'Error de registro'))
    DESTINOS = (('', '—'), ('reingreso', 'Reingreso a inventario'), ('descarte', 'Descarte'), ('donacion', 'Donación'))
    venta = models.ForeignKey('tienda.Venta', on_delete=models.CASCADE, related_name='incidencias')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    producto = models.ForeignKey('tienda.Product', on_delete=models.PROTECT, null=True, blank=True)
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, blank=True)
    cantidad = models.PositiveIntegerField(default=0)
    destino = models.CharField(max_length=20, choices=DESTINOS, blank=True)
    descripcion = models.TextField()
    resuelta = models.BooleanField(default=False)


# ---------------------------------------------------------------- Despacho al CEDI

class DespachoCEDI(Registro):
    ESTADOS = (('borrador', 'Borrador'), ('pendiente', 'Pendiente de transmisión'), ('transmitido', 'Transmitido'),
               ('recibido', 'Recibido por CEDI'), ('discrepancia', 'Recibido con discrepancia'))
    ESTADOS_CONFIRMADOS = ('pendiente', 'transmitido', 'recibido', 'discrepancia')
    VERSION_CONTRATO = '1.0'

    codigo = models.CharField(max_length=30, unique=True, editable=False)
    planta = models.CharField(max_length=100, default='Planta de panificación UPEC')
    destino = models.CharField(max_length=150, default='CEDI')
    estado = models.CharField(max_length=15, choices=ESTADOS, default='borrador')
    condiciones_conservacion = models.CharField(max_length=250, blank=True)
    id_recepcion_cedi = models.CharField(max_length=100, unique=True, null=True, blank=True)
    respuesta_cedi = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = 'Despacho a CEDI'
        verbose_name_plural = 'Despachos a CEDI'

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = f'DES-{timezone.localtime(self.fecha_evento):%Y%m%d%H%M%S}-{secrets.token_hex(2).upper()}'
        super().save(*args, **kwargs)

    def __str__(self):
        return self.codigo

    def contrato(self):
        """Mensaje del contrato común planta → CEDI (sección 5.5.4)."""
        return {
            'version': self.VERSION_CONTRATO,
            'id_despacho': self.codigo,
            'planta': self.planta,
            'destino': self.destino,
            'fecha': self.fecha_evento.isoformat(),
            'condiciones_conservacion': self.condiciones_conservacion or None,
            'lineas': [{
                'producto': l.lote.producto.name,
                'producto_id': l.lote.producto_id,
                'lote': l.lote.codigo,
                'cantidad': l.cantidad,
                'unidad': l.lote.producto.unidad,
                'vence_en': l.lote.vence_en.isoformat() if l.lote.vence_en else None,
            } for l in self.lineas.select_related('lote__producto')],
        }


class LineaDespacho(models.Model):
    despacho = models.ForeignKey(DespachoCEDI, on_delete=models.CASCADE, related_name='lineas')
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name='lineas_despacho')
    cantidad = models.PositiveIntegerField()


# ---------------------------------------------------------------- Puntos críticos de control (PCC)

class PuntoCritico(models.Model):
    """Punto crítico de control del proceso (enfoque HACCP), p. ej. temperatura de horneado."""
    ETAPAS = (('recepcion', 'Recepción de insumos'), ('fermentacion', 'Fermentación'), ('horneado', 'Horneado'),
              ('enfriamiento', 'Enfriamiento'), ('empaque', 'Empaque'), ('almacenamiento', 'Almacenamiento'))
    nombre = models.CharField(max_length=120)
    etapa = models.CharField(max_length=15, choices=ETAPAS)
    producto = models.ForeignKey('tienda.Product', on_delete=models.CASCADE, null=True, blank=True,
                                 help_text='Vacío = aplica a todos los productos')
    variable = models.CharField(max_length=60, help_text='Ej.: temperatura interna, tiempo')
    unidad = models.CharField(max_length=15)
    limite_min = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    limite_max = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    accion_correctiva = models.CharField(max_length=250, blank=True, help_text='Qué hacer si se sale del límite')
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['etapa', 'nombre']
        verbose_name = 'Punto crítico de control'
        verbose_name_plural = 'Puntos críticos de control'

    def __str__(self):
        return f'{self.nombre} ({self.get_etapa_display()})'

    def cumple(self, valor):
        return ((self.limite_min is None or valor >= self.limite_min) and
                (self.limite_max is None or valor <= self.limite_max))


class RegistroPCC(Registro):
    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, related_name='registros_pcc')
    punto = models.ForeignKey(PuntoCritico, on_delete=models.PROTECT, related_name='registros')
    valor = models.DecimalField(max_digits=8, decimal_places=2)
    cumple = models.BooleanField()
    accion_tomada = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ['-fecha_evento']
        verbose_name = 'Registro de PCC'
        verbose_name_plural = 'Registros de PCC'


# ---------------------------------------------------------------- Integraciones

class TokenAPI(models.Model):
    nombre = models.CharField(max_length=100, help_text='Sistema o dispositivo que usa el token')
    token = models.CharField(max_length=64, unique=True, default=secrets.token_hex, editable=False)
    usuario = models.ForeignKey(USUARIO, on_delete=models.CASCADE)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Token de API'
        verbose_name_plural = 'Tokens de API'

    def __str__(self):
        return self.nombre


class SincronizacionOdoo(models.Model):
    ESTADOS = (('pendiente', 'Pendiente'), ('enviado', 'Enviado'), ('error', 'Error'))
    venta = models.ForeignKey('tienda.Venta', on_delete=models.CASCADE, related_name='sincronizaciones')
    clave = models.CharField(max_length=100, unique=True, help_text='Clave de idempotencia (client_order_ref en Odoo)')
    estado = models.CharField(max_length=10, choices=ESTADOS, default='pendiente')
    intentos = models.PositiveIntegerField(default=0)
    odoo_id = models.IntegerField(null=True, blank=True)
    ultimo_error = models.TextField(blank=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Sincronización con Odoo'
        verbose_name_plural = 'Sincronizaciones con Odoo'
