"""Pruebas automáticas de reglas operativas y manejo de errores (secciones 5.5.3 y 5.5.7).

Ejecutar:  python manage.py test
"""
import json
import os
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, Client, override_settings
from django.utils import timezone

from tienda.models import User, Product, Categoria, Venta
from . import agente, pronostico
from .models import (Insumo, Proveedor, Receta, DetalleReceta, Lote, Faltante, MovimientoInventario,
                     TokenAPI, DespachoCEDI, LineaDespacho, SincronizacionOdoo, PlanProduccion)
from .odoo import sincronizar_pendientes
from .servicios import (crear_pedido, registrar_lote, liberar_lote, registrar_recepcion, confirmar_pedido, cancelar_pedido,
                        vencer_lotes, registrar_sobrante, ErrorOperacion)

MEDIA = tempfile.mkdtemp()
PRIVADO = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class Base(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)
        shutil.rmtree(PRIVADO, ignore_errors=True)

    def setUp(self):
        self.vendedor = User.objects.create_user('v', password='x', role='vendor')
        self.resp = User.objects.create_user('r', password='x', role='production')
        self.cliente = User.objects.create_user('c', password='x', role='client')
        cat = Categoria.objects.create(nombre='Panes')
        self.pan = Product.objects.create(vendor=self.vendedor, name='Pan', description='-', price=Decimal('0.20'),
                                          categoria=cat, lote_minimo=10, capacidad_diaria=100, vida_util_horas=24)
        self.harina = Insumo.objects.create(nombre='Harina', unidad='kg')
        prov = Proveedor.objects.create(nombre='Molino')
        receta = Receta.objects.create(producto=self.pan, rendimiento_tanda=10, vigente_desde=timezone.localdate() - timedelta(days=60))
        DetalleReceta.objects.create(receta=receta, insumo=self.harina, cantidad_por_tanda=Decimal('1.000'))
        registrar_recepcion(self.harina, prov, Decimal('5'), self.resp, lote_proveedor='M-1')

    def producir(self, unidades, aceptadas=None, **kw):
        lote = registrar_lote(self.pan, unidades, unidades if aceptadas is None else aceptadas, self.resp, **kw)
        liberar_lote(lote, self.resp)
        return lote

    def datos(self, **extra):
        return {'cliente_nombre': 'Ana', 'telefono': '099', 'direccion': 'Sucre', 'metodo_pago': 'Efectivo contra entrega',
                'fecha_promesa': timezone.now() + timedelta(hours=3), 'acepta_privacidad': True, **extra}


class InventarioYLotes(Base):
    def test_lote_descuenta_insumos_y_no_se_vende_hasta_liberarlo(self):
        lote = registrar_lote(self.pan, 20, 19, self.resp)
        self.assertEqual(self.harina.stock, Decimal('3.000'))
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 0)  # en verificación
        liberar_lote(lote, self.resp)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 19)
        self.assertTrue(lote.consumos.filter(recepcion_origen__lote_proveedor='M-1').exists())  # trazabilidad hacia atrás

    def test_falta_de_insumo_bloquea_el_lote(self):
        with self.assertRaises(ErrorOperacion):
            registrar_lote(self.pan, 60, 60, self.resp)  # requiere 6 kg, hay 5
        self.assertFalse(Lote.objects.exists())

    def test_pedido_calcula_total_en_servidor_asigna_lote_y_registra_kardex(self):
        lote = self.producir(20)
        venta, creado = crear_pedido({self.pan.id: 3}, self.datos(), usuario=self.cliente)
        self.assertEqual(venta.total, Decimal('0.60'))
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 17)
        self.assertEqual(lote.asignado, 3)
        self.assertTrue(MovimientoInventario.objects.filter(venta=venta, tipo='venta', cantidad=-3).exists())

    def test_sin_stock_no_crea_pedido_y_registra_faltante(self):
        self.producir(10)
        with self.assertRaises(ErrorOperacion):
            crear_pedido({self.pan.id: 15}, self.datos())
        self.assertEqual(Venta.objects.count(), 0)
        self.assertEqual(Faltante.objects.get().cantidad, 5)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 10)  # nunca negativo

    def test_cancelacion_devuelve_inventario(self):
        self.producir(10)
        venta, _ = crear_pedido({self.pan.id: 4}, self.datos())
        cancelar_pedido(venta, self.resp, 'Cliente desistió')
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 10)
        with self.assertRaises(ErrorOperacion):
            cancelar_pedido(venta, self.resp, 'otra vez')  # no se devuelve dos veces

    def test_confirmacion_parcial_devuelve_diferencia(self):
        self.producir(10)
        venta, _ = crear_pedido({self.pan.id: 4}, self.datos())
        d = venta.detalles.get()
        confirmar_pedido(venta, self.resp, {d.id: 3})
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 7)
        self.assertFalse(Venta.objects.get(pk=venta.pk).completo)
        self.assertTrue(SincronizacionOdoo.objects.filter(venta=venta).exists())

    def test_lote_vencido_sale_del_inventario_y_sobrante_no_descuenta_dos_veces(self):
        lote = self.producir(10)
        Lote.objects.filter(pk=lote.pk).update(vence_en=timezone.now() - timedelta(minutes=1))
        vencer_lotes()
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 0)
        lote.refresh_from_db()
        registrar_sobrante(self.pan, 10, 'donacion', self.resp, lote=lote)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 0)
        with self.assertRaises(ErrorOperacion):
            registrar_sobrante(self.pan, 1, 'descarte', self.resp, lote=lote)  # no se registra más de lo que había


class AgenteYPronostico(Base):
    def test_aprobacion_requiere_responsable_motivo_y_respeta_capacidad(self):
        plan = agente.crear_plan_manual(timezone.localdate() + timedelta(days=1), self.resp, {self.pan: 20})
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(plan, self.vendedor)  # sin permiso
        d = plan.detalles.get()
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(plan, self.resp, {d.id: (30, '')})  # cambio sin motivo
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(plan, self.resp, {d.id: (150, 'evento')})  # supera capacidad
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(plan, self.resp, {d.id: (5, 'poco')})  # menor al lote mínimo
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(plan, self.resp, {d.id: (80, 'evento')})  # insumos insuficientes (8 kg > 5 kg)
        agente.aprobar_plan(plan, self.resp, {d.id: (30, 'feria')})
        self.assertEqual(PlanProduccion.objects.get(pk=plan.pk).detalles.get().cantidad_aprobada, 30)
        otro = agente.crear_plan_manual(plan.fecha, self.resp, {self.pan: 10})
        with self.assertRaises(ErrorOperacion):
            agente.aprobar_plan(otro, self.resp)  # solo un plan aprobado por jornada

    def test_agente_propone_con_explicacion_y_queda_pendiente(self):
        plan = agente.proponer_plan(timezone.localdate() + timedelta(days=1), self.resp, [self.pan])
        self.assertEqual(plan.estado, 'propuesto')
        self.assertIn('sin histórico', plan.explicacion)
        self.assertIn(str(self.pan.id), plan.datos_consultados['productos'])

    def test_pronostico_no_usa_datos_futuros_y_mape_excluye_ceros(self):
        hoy = timezone.localdate()
        demanda = {(1, hoy - timedelta(weeks=1)): 10.0, (1, hoy): 999.0}
        dias = {hoy - timedelta(weeks=1), hoy}
        self.assertEqual(pronostico.pronosticar(1, hoy, demanda, dias, 'semana_anterior'), 10.0)
        m = pronostico._metricas([(1, 0.0, 2.0), (1, 10.0, 8.0)])
        self.assertEqual(m['cobertura_mape'], '1 de 2')
        self.assertEqual(m['mape'], 20.0)
        self.assertEqual(m['wape'], 40.0)


@override_settings(MEDIA_ROOT=MEDIA)
class API(Base):
    def setUp(self):
        super().setUp()
        self.token = TokenAPI.objects.create(nombre='prueba', usuario=self.resp).token
        self.c = Client()

    def post(self, url, cuerpo, **h):
        return self.c.post(url, json.dumps(cuerpo), content_type='application/json',
                           HTTP_AUTHORIZATION=f'Token {self.token}', **h)

    def test_sin_token_rechaza(self):
        self.assertEqual(self.c.get('/api/v1/productos/').status_code, 401)

    def test_pedido_idempotente(self):
        self.producir(10)
        cuerpo = {'cliente_nombre': 'Ana', 'lineas': [{'producto_id': self.pan.id, 'cantidad': 2}]}
        r1 = self.post('/api/v1/pedidos/', cuerpo, HTTP_IDEMPOTENCY_KEY='abc')
        r2 = self.post('/api/v1/pedidos/', cuerpo, HTTP_IDEMPOTENCY_KEY='abc')
        self.assertEqual(r1.status_code, 201)
        self.assertTrue(r2.json()['duplicado'])
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 8)  # no descuenta dos veces

    def test_recepcion_cedi_no_se_duplica(self):
        lote = self.producir(10)
        d = DespachoCEDI.objects.create(estado='pendiente')
        LineaDespacho.objects.create(despacho=d, lote=lote, cantidad=5)
        url = f'/api/v1/cedi/despachos/{d.codigo}/'
        self.assertEqual(self.c.get(url, HTTP_AUTHORIZATION=f'Token {self.token}').json()['lineas'][0]['cantidad'], 5)
        self.assertEqual(self.post(url + 'recepcion/', {'id_recepcion': 'R1', 'estado': 'aceptado'}).status_code, 201)
        self.assertTrue(self.post(url + 'recepcion/', {'id_recepcion': 'R1', 'estado': 'aceptado'}).json()['duplicado'])
        self.assertEqual(self.post(url + 'recepcion/', {'id_recepcion': 'R2', 'estado': 'aceptado'}).status_code, 409)


class FalsoOdoo:
    def __init__(self):
        self.ordenes = {}

    def enviar_pedido(self, sinc):
        return self.ordenes.setdefault(sinc.clave, len(self.ordenes) + 1)


class Integraciones(Base):
    def test_odoo_reintento_no_duplica(self):
        self.producir(10)
        venta, _ = crear_pedido({self.pan.id: 2}, self.datos())
        confirmar_pedido(venta, self.resp)
        odoo = FalsoOdoo()
        self.assertEqual(sincronizar_pendientes(odoo), (1, 0))
        SincronizacionOdoo.objects.update(estado='error')  # simula una respuesta perdida
        sincronizar_pendientes(odoo)
        self.assertEqual(len(odoo.ordenes), 1)

    def test_odoo_sin_configurar_queda_visible_como_error(self):
        self.producir(10)
        venta, _ = crear_pedido({self.pan.id: 1}, self.datos())
        confirmar_pedido(venta, self.resp)
        self.assertEqual(sincronizar_pendientes(), (0, 1))
        self.assertIn('ODOO_URL', SincronizacionOdoo.objects.get().ultimo_error)

    def test_otif(self):
        self.producir(10)
        venta, _ = crear_pedido({self.pan.id: 1}, self.datos())
        confirmar_pedido(venta, self.resp)
        Venta.objects.filter(pk=venta.pk).update(estado='entregado', entregado_en=timezone.now())
        self.assertTrue(Venta.objects.get(pk=venta.pk).otif)
        Venta.objects.filter(pk=venta.pk).update(entregado_en=timezone.now() + timedelta(hours=5))
        self.assertFalse(Venta.objects.get(pk=venta.pk).otif)


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=PRIVADO)
class Vistas(Base):
    def test_registro_publico_solo_crea_clientes(self):
        c = Client()
        c.post('/registro/', {'username': 'nuevo', 'first_name': 'N', 'password1': 'ClaveSegura#2026',
                              'password2': 'ClaveSegura#2026', 'acepta_privacidad': 'on', 'role': 'production'})
        self.assertEqual(User.objects.get(username='nuevo').role, 'client')

    def test_planta_solo_para_responsable(self):
        c = Client()
        c.force_login(self.vendedor)
        self.assertEqual(c.get('/planta/').status_code, 302)
        c.force_login(self.resp)
        self.assertEqual(c.get('/planta/').status_code, 200)

    def test_carrito_se_vacia_solo_si_el_pedido_se_registra(self):
        self.producir(10)
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()
        datos = {'nombre': 'Ana', 'telefono': '099', 'direccion': 'Sucre', 'modalidad': 'entrega', 'fecha_entrega': manana,
                 'franja': '09-11', 'metodo_pago': 'Efectivo contra entrega', 'acepta_privacidad': 'on'}
        limpiar = "localStorage.removeItem('carrito_upec')"
        c = Client()
        r = c.post('/procesar-pedido/', {**datos, 'carrito': json.dumps([{'id': self.pan.id, 'cantidad': 50}])}, follow=True)
        self.assertNotIn(limpiar, r.content.decode())  # sin stock: el carrito se conserva
        r = c.post('/procesar-pedido/', {**datos, 'carrito': json.dumps([{'id': self.pan.id, 'cantidad': 2}])}, follow=True)
        self.assertIn(limpiar, r.content.decode())

    def test_qr_nunca_apunta_a_localhost(self):
        from django.test import RequestFactory
        from tienda.qr import base_publica
        for host in ('127.0.0.1:8000', 'localhost:8000'):
            self.assertNotIn('127.0.0.1', base_publica(RequestFactory().get('/', HTTP_HOST=host)).replace('127.0.0.1:', 'x'))
        self.assertEqual(base_publica(RequestFactory().get('/', HTTP_HOST='192.168.1.5:8000')), 'http://192.168.1.5:8000')
        r = Client().get(f'/qr/producto/{self.pan.id}.png')
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'image/png'))

    def test_qr_publico_no_muestra_cantidades(self):
        lote = self.producir(10)
        html = Client().get(f'/trazabilidad/lote/{lote.codigo}/').content.decode()
        self.assertIn(lote.codigo, html)
        self.assertNotIn('Disponible', html)


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=PRIVADO)
class Pagos(Base):
    def setUp(self):
        super().setUp()
        from tienda.models import CuentaBancaria
        self.cuenta = CuentaBancaria.objects.create(banco='Banco de prueba', tipo='ahorros', numero='0000000000',
                                                    titular='Planta UPEC')
        self.producir(20)

    def pedir(self, cliente, metodo, **extra):
        from django.core.files.uploadedfile import SimpleUploadedFile
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()
        datos = {'nombre': 'Ana', 'telefono': '099', 'direccion': 'Sucre', 'modalidad': 'entrega', 'fecha_entrega': manana,
                 'franja': '09-11', 'metodo_pago': metodo, 'acepta_privacidad': 'on', 'cuenta_pago': self.cuenta.id,
                 'carrito': json.dumps([{'id': self.pan.id, 'cantidad': 1}]), **extra}
        cliente.post('/procesar-pedido/', datos)
        return Venta.objects.order_by('-id').first()

    def test_efectivo_queda_contra_entrega(self):
        v = self.pedir(Client(), 'Efectivo contra entrega')
        self.assertEqual(v.estado_pago, 'contra_entrega')
        self.assertIsNone(v.cuenta_pago)

    def test_transferencia_con_comprobante_privado(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        c = Client()
        c.force_login(self.cliente)
        v = self.pedir(c, 'Transferencia Bancaria', referencia_pago='REF-1',
                       comprobante=SimpleUploadedFile('pago.png', b'PNG prueba', content_type='image/png'))
        self.assertEqual(v.estado_pago, 'por_verificar')
        self.assertEqual(v.cuenta_pago, self.cuenta)
        self.assertTrue(v.comprobante_pago.path.startswith(os.path.abspath(PRIVADO)))  # nunca dentro de /media/
        url = f'/gestion/pagos/{v.id}/comprobante/'
        self.assertEqual(c.get(url).status_code, 200)  # el dueño lo ve
        otro = Client()
        otro.force_login(User.objects.create_user('otro', password='x', role='client'))
        self.assertEqual(otro.get(url).status_code, 404)  # otro cliente no
        self.assertEqual(Client().get(url).status_code, 302)  # sin sesión pide login

    def test_verificar_y_rechazar(self):
        from tienda import pagos
        v = self.pedir(Client(), 'Pago por QR Deuna / Pichincha')
        self.assertEqual(v.estado_pago, 'pendiente')
        with self.assertRaises(ErrorOperacion):
            pagos.verificar_pago(v, self.resp)  # sin comprobante exige nota
        with self.assertRaises(ErrorOperacion):
            pagos.rechazar_pago(v, self.resp, '')  # rechazo exige motivo
        pagos.rechazar_pago(v, self.resp, 'No llegó el dinero')
        self.assertEqual(Venta.objects.get(pk=v.pk).estado_pago, 'rechazado')
        pagos.adjuntar_comprobante(Venta.objects.get(pk=v.pk), referencia='REF-2')  # el cliente reenvía
        v.refresh_from_db()
        self.assertEqual(v.estado_pago, 'por_verificar')
        pagos.verificar_pago(v, self.resp)
        self.assertEqual(Venta.objects.get(pk=v.pk).estado_pago, 'verificado')

    def test_comprobante_invalido_no_crea_pedido(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        antes = Venta.objects.count()
        self.pedir(Client(), 'Transferencia Bancaria', comprobante=SimpleUploadedFile('virus.exe', b'MZ'))
        self.assertEqual(Venta.objects.count(), antes)

    def test_pantalla_pagos_por_rol(self):
        c = Client()
        c.force_login(self.cliente)
        self.assertEqual(c.get('/gestion/pagos/').status_code, 302)
        c.force_login(self.vendedor)
        self.assertEqual(c.get('/gestion/pagos/').status_code, 200)
        self.assertEqual(c.get('/gestion/cuentas/').status_code, 302)  # el vendedor no administra cuentas
        c.force_login(self.resp)
        self.assertEqual(c.get('/gestion/cuentas/').status_code, 200)


class CadenaSuministro(Base):
    def test_pcc_fuera_de_limite_impide_liberar(self):
        from .models import PuntoCritico, RegistroPCC
        punto = PuntoCritico.objects.create(nombre='Horneado', etapa='horneado', variable='temperatura', unidad='°C',
                                            limite_min=92)
        lote = registrar_lote(self.pan, 10, 10, self.resp)
        RegistroPCC.objects.create(lote=lote, punto=punto, valor=85, cumple=punto.cumple(85), accion_tomada='Re-horneado')
        with self.assertRaises(ErrorOperacion):
            liberar_lote(lote, self.resp)
        RegistroPCC.objects.create(lote=lote, punto=punto, valor=95, cumple=punto.cumple(95))  # nueva medición conforme
        liberar_lote(lote, self.resp)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 10)

    def test_modelo_inventario_sugiere_compra_bajo_punto_de_reorden(self):
        from . import cadena
        self.harina.stock_minimo = Decimal('10')
        self.harina.save()
        fila = next(f for f in cadena.modelo_inventario_insumos() if f['insumo'] == self.harina)
        self.assertTrue(fila['reponer'])  # 5 kg < punto de reorden (mínimo 10 kg)
        self.assertGreater(fila['punto_reorden'], 0)

    def test_pantallas_de_la_cadena(self):
        c = Client()
        c.force_login(self.resp)
        for url in ['/abastecimiento/proveedores/', '/planta/insumos/', '/produccion/pcc/', '/produccion/capacidad/',
                    '/produccion/bodega/', '/inventarios/stock/', '/inventarios/modelo/', '/inventarios/demanda/',
                    '/distribucion/rutas/', '/clientes/', '/talento-humano/', '/red-distribucion/']:
            self.assertEqual(c.get(url).status_code, 200, url)
        c.force_login(self.vendedor)
        self.assertEqual(c.get('/red-distribucion/').status_code, 302)

    def test_solo_el_administrador_crea_personal(self):
        c = Client()
        c.force_login(self.resp)
        datos = {'accion': 'crear', 'username': 'nuevo', 'first_name': 'N', 'role': 'delivery',
                 'password1': 'ClaveSegura#2026', 'password2': 'ClaveSegura#2026'}
        c.post('/talento-humano/', datos)
        self.assertFalse(User.objects.filter(username='nuevo').exists())
        admin = User.objects.create_superuser('jefe', 'j@x.ec', 'x')
        c.force_login(admin)
        c.post('/talento-humano/', datos)
        self.assertEqual(User.objects.get(username='nuevo').role, 'delivery')


class Chatbot(TestCase):
    """Aislamiento de datos, contrato HTTP y confirmación de ambos agentes guiados."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carpeta = tempfile.mkdtemp()
        cls.ajustes = override_settings(MEDIA_ROOT=cls.carpeta)
        cls.ajustes.enable()

    @classmethod
    def tearDownClass(cls):
        cls.ajustes.disable()
        shutil.rmtree(cls.carpeta, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        from django.core.management import call_command
        from io import StringIO
        call_command('crear_roles', stdout=StringIO())
        from django.contrib.auth.models import Group
        from tienda.views import GRUPO_POR_ROL
        self.usuarios = {}
        for rol in ('client', 'vendor', 'delivery', 'production'):
            u = User.objects.create_user(rol, role=rol, telefono='0999999999', direccion='Calle de prueba')
            u.groups.add(Group.objects.get(name=GRUPO_POR_ROL[rol]))
            self.usuarios[rol] = u
        self.otro = User.objects.create_user('otro_cliente')
        self.pan = Product.objects.create(vendor=self.usuarios['vendor'], name='Pan de agua',
                                          description='Pan artesanal', price=Decimal('0.25'), stock=0)
        self.lote = registrar_lote(self.pan, 20, 20, self.usuarios['production'])
        liberar_lote(self.lote, self.usuarios['production'])
        self.c = Client()

    def entrar(self, rol):
        self.c.force_login(self.usuarios[rol])

    def decir(self, texto, cliente=None):
        r = (cliente or self.c).post('/chatbot/mensaje/', json.dumps({'mensaje': texto}), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(set(r.json()), {'respuesta', 'sugerencias', 'enlaces'})
        return r.json()

    def preparar_pedido(self):
        self.entrar('client')
        for texto in ('Registrar un pedido', 'Pan de agua', '3', 'Retiro', 'Mañana 09-11', 'Sí'):
            resultado = self.decir(texto)
        self.assertIn('¿Confirmas?', resultado['respuesta'])
        return resultado

    def preparar_cierre(self, destino='Donación'):
        self.entrar('production')
        for texto in ('Cierre diario', self.lote.codigo, '4', destino, 'Cierre de jornada'):
            resultado = self.decir(texto)
        self.assertIn('¿Confirmas?', resultado['respuesta'])

    def crear_venta(self, usuario=None, **extra):
        return crear_pedido({self.pan.pk: 1}, {
            'cliente_nombre': 'DATOS_PRIVADOS', 'telefono': '0987654321', 'direccion': 'DIRECCION_PRIVADA',
            'metodo_pago': 'Efectivo contra entrega', 'acepta_privacidad': True,
            'fecha_promesa': timezone.now() + timedelta(days=1), **extra,
        }, usuario=usuario or self.otro)[0]

    def test_intenciones_y_normalizacion(self):
        from .chatbot import detectar_intencion, normalizar
        self.assertEqual(normalizar('  PRODUCCIÓN Mañana  '), 'produccion manana')
        casos = {
            '¿Cuánto hay de pan de agua?': 'stock', '¿Cómo va mi pedido?': 'pedido', 'pedido 15': 'pedido',
            'Lotes que vencen hoy o mañana': 'vencimientos', '¿Qué lotes caducan mañana?': 'vencimientos',
            'Trazabilidad L20261125-P1-01': 'trazabilidad', 'Estado del lote L20261125-P1-01': 'lote',
            'Plan de producción de hoy': 'plan', '¿Qué propone el agente?': 'plan', 'Indicadores OTIF WAPE': 'indicadores',
            'Precio del pan de agua': 'precio', 'Horarios de entrega': 'horarios', '¿Qué puedes hacer?': 'ayuda',
            'Registrar un pedido': 'registrar', 'Cierre diario': 'cierre', 'xyz incomprensible': 'respaldo',
        }
        for texto, intencion in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(detectar_intencion(texto), intencion)

    def test_anonimo_solo_catalogo_y_trazabilidad_publica(self):
        self.assertNotIn('20', self.decir('Cuánto hay de pan de agua')['respuesta'])
        self.assertIn('$0.25', self.decir('Precio pan de agua')['respuesta'])
        r = self.decir('Trazabilidad ' + self.lote.codigo)
        self.assertIn('Pan de agua', r['respuesta'])
        self.assertNotIn('cantidad', r['respuesta'].lower())
        self.assertEqual(r['enlaces'][0]['url'], f'/trazabilidad/lote/{self.lote.codigo}/')
        for texto in ('pedido 1', 'Cierre diario', 'Indicadores', 'Plan de producción', 'Lotes que vencen hoy', 'Registrar un pedido'):
            self.assertIn('permiso', self.decir(texto)['respuesta'])

    def test_roles_limitan_planta(self):
        for rol in ('client', 'vendor', 'delivery'):
            self.entrar(rol)
            for texto in ('Indicadores', 'Plan de producción', 'Lotes que vencen hoy', 'Cierre diario'):
                with self.subTest(rol=rol, texto=texto):
                    self.assertIn('permiso', self.decir(texto)['respuesta'])
        self.entrar('production')
        self.assertIn('WAPE', self.decir('Indicadores')['respuesta'])
        self.assertNotIn('permiso', self.decir('Plan de producción')['respuesta'])

    def test_grupo_produccion_y_permiso_sin_campo_role(self):
        from django.contrib.auth.models import Group
        u = self.usuarios['client']
        u.groups.add(Group.objects.get(name='Responsables de producción'))
        self.c.force_login(u)
        self.assertIn('WAPE', self.decir('Indicadores')['respuesta'])

    def test_permiso_view_venta_no_amplia_repartidor(self):
        v = self.crear_venta()
        self.entrar('delivery')
        r = self.decir(f'pedido {v.pk}')['respuesta']
        self.assertIn('No hay pedidos visibles', r)
        self.assertNotIn('DATOS_PRIVADOS', r)

    def test_cliente_solo_sus_pedidos(self):
        ajena = self.crear_venta()
        propia = self.crear_venta(self.usuarios['client'])
        self.entrar('client')
        self.assertIn('No hay pedidos visibles', self.decir(f'pedido {ajena.pk}')['respuesta'])
        self.assertIn(f'#TUL-{propia.pk}', self.decir('¿Cómo va mi pedido?')['respuesta'])
        self.assertNotIn(f'#TUL-{ajena.pk}', self.decir('Mis pedidos')['respuesta'])

    def test_repartidor_solo_asignadas_y_vendedor_solo_sus_ventas(self):
        propia = self.crear_venta(repartidor=self.usuarios['delivery'])
        ajena = self.crear_venta()
        self.entrar('delivery')
        self.assertIn(f'#TUL-{propia.pk}', self.decir('Mis entregas')['respuesta'])
        self.assertIn('No hay pedidos visibles', self.decir(f'pedido {ajena.pk}')['respuesta'])
        self.entrar('vendor')
        self.assertIn(f'#TUL-{ajena.pk}', self.decir(f'pedido {ajena.pk}')['respuesta'])
        otro_vendedor = User.objects.create_user('otro_vendedor', role='vendor')
        Product.objects.filter(pk=self.pan.pk).update(vendor=otro_vendedor)
        self.assertIn('No hay pedidos visibles', self.decir(f'pedido {ajena.pk}')['respuesta'])

    def test_flujo_pedido_no_escribe_sin_confirmar(self):
        from .models import Sobrante
        self.preparar_pedido()
        self.decir('tal vez')
        self.decir('sí por favor')
        self.assertEqual(Venta.objects.count(), 0)
        self.assertEqual(Sobrante.objects.count(), 0)
        self.assertEqual(MovimientoInventario.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 20)
        self.decir('No')
        self.assertEqual(Venta.objects.count(), 0)

    def test_pedido_confirmado_total_y_no_duplicado(self):
        self.preparar_pedido()
        e = self.c.session['chatbot_conversacion'].copy()
        self.assertIn('registrado', self.decir('Sí')['respuesta'])
        v = Venta.objects.get()
        self.assertEqual(v.total, Decimal('0.75'))
        self.assertEqual(v.cliente, self.usuarios['client'])
        self.assertTrue(v.acepta_privacidad)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 17)
        # Simula un reenvío del mismo paso final ya guardado por otro request.
        session = self.c.session
        session['chatbot_conversacion'] = e
        session.save()
        self.decir('Sí')
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 17)

    def test_cambio_precio_requiere_nueva_confirmacion(self):
        self.preparar_pedido()
        Product.objects.filter(pk=self.pan.pk).update(price=Decimal('0.30'))
        self.assertIn('precio cambió', self.decir('Sí')['respuesta'])
        self.assertFalse(Venta.objects.exists())
        self.decir('Sí')
        self.assertEqual(Venta.objects.get().total, Decimal('0.90'))

    def test_sin_stock_no_crea_pedido_ni_stock_negativo(self):
        self.preparar_pedido()
        # Otra operación consumió el disponible durante la conversación.
        from django.db import transaction
        with transaction.atomic():
            from .servicios import registrar_movimiento
            registrar_movimiento(self.pan, 'ajuste', -20, motivo='Prueba de concurrencia')
        self.assertIn('stock', self.decir('Sí')['respuesta'])
        self.assertFalse(Venta.objects.exists())
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 0)

    def test_perfil_incompleto_y_validacion_horario(self):
        u = self.usuarios['client']
        u.telefono = ''; u.direccion = ''; u.save()
        self.entrar('client')
        for texto in ('Registrar un pedido', 'Pan de agua', '2', 'Entrega', 'Mañana 09-11'):
            self.decir(texto)
        self.assertEqual(self.c.session['chatbot_conversacion']['paso'], 'telefono')
        self.decir('0999999999')
        self.assertEqual(self.c.session['chatbot_conversacion']['paso'], 'direccion')
        self.decir('Calle prueba')
        self.assertEqual(self.c.session['chatbot_conversacion']['paso'], 'privacidad')
        self.decir('Sí')
        self.assertFalse(Venta.objects.exists())
        self.decir('Sí')
        self.assertEqual(Venta.objects.get().direccion, 'Calle prueba')

    def test_cantidades_invalidas_y_horario_pasado(self):
        self.entrar('client')
        self.decir('Registrar un pedido'); self.decir('Pan de agua')
        for numero in ('0', '-1', '1.5', '999999999999999999'):
            self.assertIn('entera', self.decir(numero)['respuesta'])
        self.decir('1'); self.decir('Retiro')
        self.assertIn('pasó', self.decir('2020-01-01 09-11')['respuesta'])
        self.assertFalse(Venta.objects.exists())

    def test_cierre_no_escribe_sin_confirmar(self):
        from .models import Sobrante
        self.preparar_cierre()
        self.decir('quizá')
        self.assertFalse(Sobrante.objects.exists())
        self.assertEqual(MovimientoInventario.objects.count(), 1)
        self.decir('No')
        self.assertFalse(Sobrante.objects.exists())

    def test_cierre_confirmado_y_reenvio(self):
        from .models import Sobrante
        self.preparar_cierre()
        e = self.c.session['chatbot_conversacion'].copy()
        self.assertIn('registrado', self.decir('Sí')['respuesta'])
        self.assertEqual(Sobrante.objects.get().cantidad, 4)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 16)
        session = self.c.session; session['chatbot_conversacion'] = e; session.save()
        self.decir('Sí')
        self.assertEqual(Sobrante.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 16)

    def test_cierre_revalida_saldo_y_no_guarda_parcialmente(self):
        from .models import Sobrante
        self.preparar_cierre()
        e = self.c.session['chatbot_conversacion']; e['cantidad'] = 21
        session = self.c.session; session['chatbot_conversacion'] = e; session.save()
        self.assertIn('supera', self.decir('Sí')['respuesta'])
        self.assertFalse(Sobrante.objects.exists())
        self.assertEqual(Product.objects.get(pk=self.pan.pk).stock, 20)

    def test_lote_vencido_no_se_vende_posteriormente(self):
        from .models import Sobrante
        self.preparar_cierre('Venta posterior')
        Lote.objects.filter(pk=self.lote.pk).update(vence_en=timezone.now() - timedelta(hours=1))
        self.assertIn('vencido', self.decir('Sí')['respuesta'])
        self.assertFalse(Sobrante.objects.exists())

    def test_revalida_rol_al_confirmar(self):
        self.preparar_pedido()
        User.objects.filter(pk=self.usuarios['client'].pk).update(role='delivery')
        self.usuarios['client'].groups.clear()
        self.assertIn('permiso', self.decir('Sí')['respuesta'])
        self.assertFalse(Venta.objects.exists())

    def test_consultas_no_modifican_lotes_ni_planes(self):
        self.entrar('production')
        Lote.objects.filter(pk=self.lote.pk).update(vence_en=timezone.now() - timedelta(hours=1))
        antes = MovimientoInventario.objects.count()
        for texto in ('Lotes que vencen hoy', 'Plan de producción de hoy', '¿Qué propone el agente?', 'Indicadores', self.lote.codigo):
            self.decir(texto)
        self.assertEqual(MovimientoInventario.objects.count(), antes)
        self.assertFalse(PlanProduccion.objects.exists())
        self.assertEqual(Lote.objects.get(pk=self.lote.pk).estado, 'liberado')

    def test_post_json_longitud_y_csrf(self):
        self.assertEqual(self.c.get('/chatbot/mensaje/').status_code, 405)
        for contenido in ('{', '[]', '{}', '{"mensaje": 12}', '{"mensaje": ""}', json.dumps({'mensaje': 'x' * 501})):
            r = self.c.post('/chatbot/mensaje/', contenido, content_type='application/json')
            self.assertEqual(r.status_code, 400)
            self.assertIn('respuesta', r.json())
        seguro = Client(enforce_csrf_checks=True)
        self.assertEqual(seguro.post('/chatbot/mensaje/', {'mensaje': 'Ayuda'}, content_type='application/json').status_code, 403)
        pagina = seguro.get('/')
        self.assertContains(pagina, 'gb-chat-toggle')
        self.assertContains(pagina, 'enviarMensajeChatbot')
        self.assertContains(pagina, 'chatbot:respuesta')
        token = seguro.cookies['csrftoken'].value
        r = seguro.post('/chatbot/mensaje/', {'mensaje': 'Ayuda'}, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200)

    def test_voz_comandos_de_navegacion_segun_rol(self):
        from django.urls import reverse
        for rol in ('client', 'vendor', 'delivery', 'production'):
            self.entrar(rol)
            html = self.c.get('/').content.decode()
            self.assertIn('data-voz-comando="ir a la tienda"', html)
            self.assertEqual('data-voz-comando="mis pedidos"' in html, rol == 'client')
            for comando, ruta in (('panel de planta', 'planta_panel'), ('lotes', 'planta_lotes'),
                                  ('indicadores', 'planta_indicadores'), ('cierre diario', 'planta_cierre')):
                self.assertEqual(f'data-voz-comando="{comando}"' in html, rol == 'production')
                if rol == 'production':
                    self.assertIn(f'data-voz-comando="{comando}" data-voz-url="{reverse(ruta)}"', html)

    def test_voz_visitante_no_recibe_comandos_privados(self):
        html = self.c.get('/').content.decode()
        for comando in ('mis pedidos', 'panel de planta', 'lotes', 'indicadores', 'cierre diario'):
            self.assertNotIn(f'data-voz-comando="{comando}"', html)
        self.assertIn('aria-label="Activar micrófono (Alt+V)"', html)
        self.assertIn('/static/tienda/voz.js', html)
        from django.contrib.staticfiles import finders
        self.assertIsNotNone(finders.find('tienda/voz.js'))

    def test_voz_staff_recibe_rutas_que_permiten_las_vistas(self):
        u = self.usuarios['client']
        u.is_staff = True; u.save(update_fields=['is_staff'])
        self.c.force_login(u)
        html = self.c.get('/').content.decode()
        self.assertIn('data-voz-comando="panel de planta"', html)
        self.assertIn('data-voz-comando="mis pedidos"', html)
