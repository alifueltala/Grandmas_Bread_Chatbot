"""Genera un histórico SIMULADO para demostrar el flujo completo (pronóstico, agente, indicadores, Power BI).

IMPORTANTE: todo lo creado queda marcado con es_simulado=True. Sirve para probar el sistema y
las fórmulas; NO son datos de la planta ni resultados del proyecto (ver "Nota de alcance" del
Capítulo 5). Los indicadores excluyen estos datos salvo que se marque "Incluir datos simulados".

Uso:
    python manage.py generar_datos_demo                 # 8 semanas hasta ayer
    python manage.py generar_datos_demo --semanas 4
    python manage.py generar_datos_demo --borrar        # elimina todos los datos simulados
"""
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from tienda.models import Product, User, Venta, Zona
from planta import agente
from planta.models import (Insumo, Proveedor, Lote, MovimientoInventario, MovimientoInsumo, AsignacionLote, Sobrante,
                           Faltante, Incidencia, PlanProduccion, Pronostico, RecepcionInsumo,
                           SincronizacionOdoo, Receta)
from planta.servicios import (crear_pedido, confirmar_pedido, registrar_lote, liberar_lote, registrar_sobrante,
                              registrar_recepcion, registrar_incidencia, vencer_lotes, ErrorOperacion)

# Demanda base diaria de ejemplo (unidades) y factor por día de la semana (lunes=0). Domingo sin operación.
DEMANDA_BASE = {
    'Pan de agua': 260, 'Pan enrollado': 150, 'Baguette artesanal': 25, 'Pan de ajo': 45,
    'Pan de yema': 110, 'Pan de leche (paquete x6)': 22, 'Cachos': 90, 'Rollo de canela': 35, 'Pan de chocolate': 60,
    'Pan integral': 70, 'Pan multigrano': 40, 'Pan de avena': 45,
    'Croissant': 50, 'Torta de chocolate (porción)': 14, 'Tres leches (porción)': 16, 'Torta de naranja (porción)': 10,
    'Brownie': 25, 'Pie de manzana (porción)': 8,
    'Galletas de avena (paquete)': 18, 'Galletas con chispas de chocolate (paquete)': 20, 'Alfajores (paquete x4)': 12,
    'Bizcochos de Cayambe (paquete)': 15,
    'Empanada de queso': 60, 'Pan de yuca': 70, 'Sánduche de jamón y queso': 25,
    # productos frescos (se abastecen por compra; el lote es la recepción)
    'Carne Molida de Res Magra 500g': 18, 'Chorizos Artesanales de Cerdo 500g': 10, 'Costillas de Cerdo Frescas 500g': 8,
    'Pechuga de Pollo Entera al Vacío 500g': 20, 'Pollo entero fresco': 12, 'Muslos de pollo 1 kg': 14,
    'Lomo fino de res 500g': 6, 'Chuleta de cerdo 500g': 9,
    'Filete de Trucha Fresca Local 400g': 10, 'Tilapia roja entera': 8, 'Camarón pelado 500g': 7,
    'Filete de corvina 500g': 5, 'Calamar en anillos 500g': 4,
    'Leche Entera Pasteurizada 1L': 45, 'Leche deslactosada 1L': 15, 'Yogurt Natural con Probióticos 1L': 12,
    'Queso Fresco Amasado 500g': 18, 'Queso mozzarella 500g': 6, 'Crema de Leche Fresca Natural 250ml': 6,
    'Mantequilla Artesanal con Sal 200g': 8,
    'Huevos de gallina (cubeta x30)': 15, 'Huevos de campo (docena)': 10, 'Huevos de codorniz (x24)': 5,
    'Mayonesa artesanal 250g': 4,
    'Papa superchola (kg)': 40, 'Aguacate': 35, 'Mora de Castilla 500g': 10, 'Frutillas 500g': 9, 'Banano (kg)': 25,
    'Zanahoria (kg)': 15, 'Brócoli': 10, 'Naranjas (kg)': 18, 'Tomates Frescos Orgánicos': 20,
    'Lechuga Romana Crujiente': 12, 'Espinacas Tiernas de la Huerta': 6, 'Calabacín Zucchini Verde': 6,
    'Champiñones Blancos Enteros': 5,
}
FACTOR_DIA = {0: 1.0, 1: 0.95, 2: 1.0, 3: 1.1, 4: 1.25, 5: 0.7}
FRANJAS_FIN = [9, 11, 13, 16, 18]
NOMBRES = ['Ana', 'Luis', 'María', 'Jorge', 'Carmen', 'Pedro', 'Lucía', 'Diego', 'Rosa', 'Andrés', 'Elena', 'Marco']
CALLES = ['Bolívar', 'Sucre', 'Olmedo', 'Veintimilla', 'Rocafuerte', 'Junín', 'Ayacucho', 'Pichincha']


def rendimiento(producto):
    """Unidades por tanda; los productos comprados (sin receta) se reciben por unidad."""
    receta = Receta.vigente(producto)
    return receta.rendimiento_tanda if receta else 1


def en(dia, hora, minuto=0):
    return timezone.make_aware(datetime.combine(dia, time(hora, minuto)))


class Command(BaseCommand):
    help = 'Genera (o borra) datos SIMULADOS de demostración claramente marcados'

    def add_arguments(self, parser):
        parser.add_argument('--semanas', type=int, default=8)
        parser.add_argument('--semilla', type=int, default=2026)
        parser.add_argument('--borrar', action='store_true', help='Elimina todos los datos simulados')

    def handle(self, *args, **o):
        if o['borrar']:
            self.borrar()
            return
        if Venta.objects.filter(es_simulado=True).exists():
            raise CommandError('Ya existen datos simulados. Ejecuta primero: python manage.py generar_datos_demo --borrar')
        productos = list(Product.objects.filter(name__in=DEMANDA_BASE, activo=True))
        if not any(Receta.vigente(p) for p in productos):
            raise CommandError('Primero carga el catálogo: python manage.py cargar_catalogo_panaderia')
        self.responsable = User.objects.filter(role='production').first()
        self.repartidor = User.objects.filter(role='delivery').first()
        self.vendedor = User.objects.filter(role='vendor').first()
        if not (self.responsable and self.repartidor):
            raise CommandError('Se necesita al menos un usuario responsable de producción y un repartidor.')
        random.seed(o['semilla'])
        self.zonas = list(Zona.objects.all())
        hoy = timezone.localdate()
        inicio = hoy - timedelta(weeks=o['semanas'])
        dia, n = inicio, 0
        while dia < hoy:
            if dia.weekday() in FACTOR_DIA:
                with transaction.atomic():
                    self.simular_dia(dia, productos, semana=(dia - inicio).days // 7)
                n += 1
                if n % 7 == 0:
                    self.stdout.write(f'  ... {dia:%d/%m/%Y}')
            dia += timedelta(days=1)
        SincronizacionOdoo.objects.filter(venta__es_simulado=True).delete()
        self.stdout.write(self.style.SUCCESS(
            f'Listo: {n} jornadas simuladas, {Venta.objects.filter(es_simulado=True).count()} pedidos, '
            f'{Lote.objects.filter(es_simulado=True).count()} lotes.'))
        self.stdout.write(self.style.WARNING('Recuerda: son DATOS SIMULADOS. No los presentes como resultados de la planta.'))

    # ------------------------------------------------------------------ una jornada
    def simular_dia(self, dia, productos, semana):
        if dia.weekday() == 0 or not MovimientoInsumo.objects.filter(es_simulado=True).exists():
            self.reponer_insumos(dia)
        try:
            with transaction.atomic():  # si falla, se deshace la propuesta incompleta
                plan = self.planificar(dia, productos, semana)
        except ErrorOperacion:  # p. ej. insumos insuficientes: se reponen y se vuelve a planificar
            self.reponer_insumos(dia)
            plan = self.planificar(dia, productos, semana)

        # Producción de madrugada según el plan aprobado
        for d in plan.detalles.select_related('producto'):
            if d.cantidad_aprobada:
                defectos = int(d.cantidad_aprobada * random.uniform(0, 0.03))
                try:
                    lote = registrar_lote(d.producto, d.cantidad_aprobada, d.cantidad_aprobada - defectos, self.responsable,
                                          detalle_plan=d, fecha_evento=en(dia, 5, random.randint(0, 40)), es_simulado=True)
                    liberar_lote(lote, self.responsable, ahora=en(dia, 6, random.randint(0, 50)))
                except ErrorOperacion:
                    self.reponer_insumos(dia)

        # Demanda del día en pedidos ordenados por hora
        pedidos = []
        for p in productos:
            demanda = max(0, round(DEMANDA_BASE[p.name] * FACTOR_DIA[dia.weekday()] * random.gauss(1, 0.15)))
            while demanda > 0:
                tam = min(demanda, random.randint(1, 3 if p.price >= 1 else 12))
                pedidos.append((en(dia, random.randint(7, 16), random.randint(0, 59)), p, tam))
                demanda -= tam
        pedidos.sort(key=lambda x: x[0])
        for momento, p, cantidad in pedidos:
            self.simular_pedido(dia, momento, p, cantidad)

        # Cierre: lo que vence antes de la próxima jornada tiene un destino
        cierre = en(dia, 19)
        vencer_lotes(cierre + timedelta(hours=11))  # lo que vence antes de la próxima jornada sale del inventario
        for lote in Lote.objects.filter(estado='vencido', es_simulado=True):
            restante = lote.cantidad_aceptada - lote.asignado - lote.salidas
            if restante > 0:
                destino = random.choices(['donacion', 'descarte', 'reproceso'], [50, 35, 15])[0]
                registrar_sobrante(lote.producto, restante, destino, self.responsable, lote=lote, fecha=dia,
                                   motivo='Cierre de jornada', es_simulado=True, fecha_evento=cierre)

    def planificar(self, dia, productos, semana):
        inicio = en(dia - timedelta(days=1), 16, random.randint(0, 30))
        if semana == 0:  # sin histórico: el responsable planifica con su experiencia
            cantidades = {p: agente._redondear(DEMANDA_BASE[p.name] * FACTOR_DIA[dia.weekday()],
                                               rendimiento(p), p.lote_minimo) for p in productos}
            plan = agente.crear_plan_manual(dia, self.responsable, cantidades, inicio=inicio, es_simulado=True)
            self._tiempos(plan, inicio, random.randint(20, 40))
            return agente.aprobar_plan(plan, self.responsable, ahora=plan.plan_listo_en + timedelta(minutes=2))

        propuesta = agente.proponer_plan(dia, self.responsable, productos, es_simulado=True)
        self._tiempos(propuesta, inicio, 1)
        if semana % 2 == 1:
            # Semana del agente: el responsable revisa y ajusta poco
            ajustes = {}
            for d in propuesta.detalles.select_related('producto'):
                if random.random() < 0.15 and d.cantidad_recomendada:
                    rend = rendimiento(d.producto)
                    nueva = max(d.producto.lote_minimo, d.cantidad_recomendada + random.choice([-1, 1]) * rend)
                    ajustes[d.id] = (min(nueva, d.producto.capacidad_diaria or nueva), 'Ajuste por experiencia del responsable')
            return agente.aprobar_plan(propuesta, self.responsable, ajustes,
                                       ahora=propuesta.plan_listo_en + timedelta(minutes=random.randint(3, 9)))
        # Semana del responsable: plan manual con la misma información (evaluación paralela E3)
        cantidades = {}
        for d in propuesta.detalles.select_related('producto'):
            base = DEMANDA_BASE[d.producto.name] * FACTOR_DIA[dia.weekday()] * random.uniform(1.0, 1.2)
            cantidades[d.producto] = agente._redondear(base - d.stock_utilizable, rendimiento(d.producto),
                                                       d.producto.lote_minimo)
        manual = agente.crear_plan_manual(dia, self.responsable, cantidades, inicio=inicio, es_simulado=True)
        self._tiempos(manual, inicio, random.randint(18, 40))
        agente.rechazar_plan(propuesta, self.responsable, 'Evaluación paralela (E3): se ejecutó el plan del responsable',
                             ahora=manual.plan_listo_en)
        return agente.aprobar_plan(manual, self.responsable, ahora=manual.plan_listo_en + timedelta(minutes=2))

    @staticmethod
    def _tiempos(plan, inicio, minutos):
        PlanProduccion.objects.filter(pk=plan.pk).update(inicio_planificacion=inicio,
                                                         plan_listo_en=inicio + timedelta(minutes=minutos))
        plan.refresh_from_db()

    def simular_pedido(self, dia, momento, producto, cantidad):
        canal = random.choices(['web', 'telefono', 'mostrador'], [65, 30, 5])[0]
        modalidad = 'retiro' if canal == 'mostrador' else random.choices(['entrega', 'retiro'], [60, 40])[0]
        fin = next((h for h in FRANJAS_FIN if h >= momento.hour + 2), 18)
        datos = {
            'cliente_nombre': f'{random.choice(NOMBRES)} (simulado)', 'telefono': f'09{random.randint(10000000, 99999999)}',
            'direccion': f'{random.choice(CALLES)} y {random.choice(CALLES)}' if modalidad == 'entrega' else '',
            'zona': random.choice(self.zonas) if self.zonas and modalidad == 'entrega' else None,
            'metodo_pago': random.choice(['Efectivo contra entrega', 'Transferencia Bancaria', 'Pago por QR Deuna / Pichincha']),
            'modalidad': modalidad, 'fecha_promesa': en(dia, fin), 'acepta_privacidad': True,
            'tipo_cliente': random.choices(['final', 'minorista', 'mayorista'], [75, 18, 7])[0],
        }
        try:
            venta, _ = crear_pedido({producto.id: cantidad}, datos, canal=canal, es_simulado=True, fecha_evento=momento,
                                    registrado_por=self.vendedor if canal != 'web' else None)
        except ErrorOperacion:
            return  # el faltante ya quedó registrado
        confirmado = momento + timedelta(minutes=random.randint(3, 25))
        confirmar_pedido(venta, self.responsable, ahora=confirmado)
        if modalidad == 'entrega':
            salida = confirmado + timedelta(minutes=random.randint(10, 70))
            entregado = salida + timedelta(minutes=random.randint(8, 45))
            Venta.objects.filter(pk=venta.pk).update(estado='entregado', repartidor=self.repartidor, salida_en=salida,
                                                     entregado_en=entregado, estado_pago='verificado')
        else:
            entregado = confirmado + timedelta(minutes=random.randint(20, 200))
            Venta.objects.filter(pk=venta.pk).update(estado='entregado', entregado_en=entregado, estado_pago='verificado')
        if random.random() < 0.02:
            registrar_incidencia(venta, random.choice(['reclamo', 'error_registro']), 'Incidencia simulada', self.responsable)

    def reponer_insumos(self, dia):
        # Compra semanal que completa hasta un nivel objetivo (8 veces el stock mínimo)
        for insumo in Insumo.objects.select_related('proveedor_principal'):
            proveedor = insumo.proveedor_principal or Proveedor.objects.first()
            cantidad = (insumo.stock_minimo or Decimal('10')) * 8 - insumo.stock
            if cantidad > 0:
                registrar_recepcion(insumo, proveedor, cantidad.quantize(Decimal('1')), self.responsable,
                                    lote_proveedor=f'SIM-{dia:%Y%m%d}', fecha_evento=en(dia, 4), es_simulado=True)

    # ------------------------------------------------------------------ borrar
    @transaction.atomic
    def borrar(self):
        ventas = Venta.objects.filter(es_simulado=True)
        Incidencia.objects.filter(venta__in=ventas).delete()
        AsignacionLote.objects.filter(detalle__venta__in=ventas).delete()
        AsignacionLote.objects.filter(lote__es_simulado=True).delete()
        MovimientoInventario.objects.filter(es_simulado=True).delete()
        Sobrante.objects.filter(es_simulado=True).delete()
        Faltante.objects.filter(es_simulado=True).delete()
        MovimientoInsumo.objects.filter(es_simulado=True).delete()
        Lote.objects.filter(es_simulado=True).delete()
        SincronizacionOdoo.objects.filter(venta__in=ventas).delete()
        n = ventas.count()
        ventas.delete()
        Pronostico.objects.filter(detalle_plan__plan__es_simulado=True).delete()
        PlanProduccion.objects.filter(es_simulado=True).delete()
        RecepcionInsumo.objects.filter(es_simulado=True).delete()
        for p in Product.objects.all():  # el disponible vuelve a ser la suma del kardex real
            p.stock = max(p.movimientos.aggregate(t=Sum('cantidad'))['t'] or 0, 0)
            Product.objects.filter(pk=p.pk).update(stock=p.stock)
        self.stdout.write(self.style.SUCCESS(f'Datos simulados eliminados ({n} pedidos).'))
