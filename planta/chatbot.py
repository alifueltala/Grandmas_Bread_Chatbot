"""Asistente local por reglas. Las consultas no escriben en la base de datos.

El estado es JSON de sesión, ligado al usuario. Solo un «sí» en el paso final
invoca servicios operativos; nunca se interpretan instrucciones como código.
"""
import json
import re
import unicodedata
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Sum
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from tienda.models import Product, Venta
from . import indicadores, pronostico, servicios
from .models import Lote, PlanProduccion, Sobrante

CLAVE = 'chatbot_conversacion'
GRUPOS = {
    'client': ('Clientes', 'tienda.view_product'),
    'vendor': ('Vendedores', 'tienda.view_venta'),
    'delivery': ('Repartidores', 'tienda.view_venta'),
    'production': ('Responsables de producción', 'planta.view_lote'),
}
CODIGO_LOTE = r'\bl\d{8}-p\d+-\d+\b'


def normalizar(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', texto.lower())
                   if unicodedata.category(c) != 'Mn').strip()


def detectar_intencion(texto):
    t = normalizar(texto)
    # Los flujos y consultas específicas preceden a las palabras generales.
    reglas = [
        ('cierre', r'\b(cierre|cerrar jornada|cerrar el dia)\b'),
        ('registrar', r'\b(registrar|crear|hacer|realizar|nuevo|comprar|quiero pedir)\b.*\b(pedido|comprar|pan)\b|^comprar\b|^quiero pedir\b'),
        ('ayuda', r'\b(ayuda|hola|puedes hacer|opciones|buenos dias|buenas tardes)\b'),
        ('trazabilidad', r'\b(trazabilidad|trazar|origen|qr|rastrear lote)\b'),
        ('vencimientos', r'\b(vence|vencen|vencimiento|vencimientos|caduca|caducan|caducidad)\b'),
        ('plan', r'\b(plan|produccion|agente|propuesta|proponer)\b'),
        ('indicadores', r'\b(indicador|indicadores|otif|faltante|faltantes|sobrantes|wape|pronostico)\b'),
        ('pedido', r'\b(pedido|pedidos|entregas|mi entrega|mis entregas)\b'),
        ('horarios', r'\b(horario|horarios|promesa|franja|franjas|cuando entregan|hora de entrega|a que hora)\b'),
        ('precio', r'\b(precio|precios|cuesta|cuestan|vale|valor|costo)\b'),
        ('stock', r'\b(stock|inventario|disponible|disponibles|disponibilidad|cuanto hay|cuantos hay|quedan|tienen|hay pan)\b'),
        ('lote', r'\b(lote|lotes)\b|' + CODIGO_LOTE),
    ]
    return next((i for i, patron in reglas if re.search(patron, t)), 'respaldo')


def respuesta(texto, sugerencias=None, enlaces=None):
    return {'respuesta': texto, 'sugerencias': sugerencias or [], 'enlaces': enlaces or []}


def enlace(texto, nombre, *args):
    return {'texto': texto, 'url': reverse(nombre, args=args)}


def tiene_rol(usuario, rol):
    if not usuario.is_authenticated or not usuario.is_active:
        return False
    if usuario.is_superuser:
        return True
    grupo, permiso = GRUPOS[rol]
    # Compatibilidad con las cuentas existentes y con los grupos de crear_roles.
    return usuario.role == rol or (usuario.groups.filter(name=grupo).exists() and usuario.has_perm(permiso))


def denegado():
    return respuesta('Tu cuenta no tiene permiso para esa consulta. Puedo ayudarte con el catálogo, precios y trazabilidad pública.',
                     ['Ayuda', 'Horarios de entrega'])


def productos_coincidentes(texto):
    t = normalizar(texto)
    productos = list(Product.objects.filter(activo=True).order_by('name'))
    exactos = [p for p in productos if normalizar(p.name) == t or str(p.pk) == t]
    if exactos:
        return exactos
    completos = [p for p in productos if normalizar(p.name) in t]
    if completos:
        largo = max(len(p.name) for p in completos)
        return [p for p in completos if len(p.name) == largo]
    ruido = set('cuanto cuantos hay de del el la los las un una precio stock disponibilidad disponible cuesta vale pan producto quiero tienen quedan'.split())
    palabras = set(re.findall(r'\w+', t)) - ruido
    return [p for p in productos if palabras and palabras <= set(re.findall(r'\w+', normalizar(p.name)))]


def elegir_producto(texto):
    candidatos = productos_coincidentes(texto)
    if len(candidatos) == 1:
        return candidatos[0], None
    opciones = candidatos or list(Product.objects.filter(activo=True).order_by('name')[:8])
    return None, respuesta('Indica el nombre completo o el número del producto:\n' +
                           '\n'.join(f'{p.pk}: {p.name}' for p in opciones), [p.name for p in opciones[:5]])


def fecha_texto(valor):
    return timezone.localtime(valor).strftime('%d/%m/%Y %H:%M') if valor else 'Sin registrar'


def consulta(request, texto, intencion):
    u = request.user
    hoy = timezone.localdate()
    if intencion in ('stock', 'precio'):
        p, duda = elegir_producto(texto)
        if duda:
            return duda
        dato = f'{p.name}: ${p.price:.2f} por {p.get_unidad_display().lower()}.'
        if intencion == 'stock':
            # El visitante recibe únicamente información del catálogo, como el QR.
            dato += (f' Disponible registrado: {p.stock} {p.unidad}(s); se verifica al confirmar el pedido.'
                     if u.is_authenticated else ' Inicia sesión para consultar disponibilidad.')
        return respuesta(dato, ['Registrar un pedido', 'Horarios de entrega'],
                         [enlace('Ver producto', 'trazabilidad_producto', p.pk)])
    if intencion == 'horarios':
        from tienda.views import FRANJAS
        return respuesta('Entrega a domicilio o retiro en planta. Franjas: ' +
                         ', '.join(f'{f[0]} ({f[1]})' for f in FRANJAS) +
                         '. La promesa corresponde al final de la franja elegida. Debe faltar más de 30 minutos.',
                         ['Registrar un pedido'])
    if intencion == 'pedido':
        if not u.is_authenticated:
            return denegado()
        pedidos = Venta.objects.all()
        # Nunca se consulta primero un pedido ajeno para revelar si existe.
        if u.is_superuser:
            pass
        elif tiene_rol(u, 'delivery'):
            pedidos = pedidos.filter(repartidor=u, modalidad='entrega')
        elif tiene_rol(u, 'vendor'):
            pedidos = pedidos.filter(detalles__producto__vendor=u).distinct()
        else:
            pedidos = pedidos.filter(cliente=u)
        numero = re.search(r'\b(?:pedido\s*(?:#?tul-)?\s*#?\s*|tul-)(\d+)\b', normalizar(texto))
        if numero:
            pedidos = pedidos.filter(pk=int(numero[1]))
        filas = list(pedidos.order_by('-fecha')[:5])
        if not filas:
            return respuesta('No hay pedidos visibles para tu cuenta con esa referencia. Revisa el número o consulta tus pedidos.')
        return respuesta('\n'.join(f'Pedido #TUL-{v.pk}: {v.get_estado_display()}. '
                                    f'{v.get_modalidad_display()}. Promesa: {fecha_texto(v.fecha_promesa)}.' for v in filas))
    if intencion in ('trazabilidad', 'lote'):
        codigo = re.search(CODIGO_LOTE, normalizar(texto))
        if not codigo:
            return respuesta('Escribe el código completo del lote, por ejemplo: trazabilidad L20261125-P1-01.')
        lote = Lote.objects.select_related('producto').filter(codigo__iexact=codigo[0]).first()
        if not lote:
            return respuesta('No se encontró ese código de lote. Comprueba el código del QR.')
        return respuesta(f'Lote {lote.codigo}\nProducto: {lote.producto.name}\n'
                         f'Fecha de producción: {fecha_texto(lote.fecha_evento)}\n'
                         f'Estado: {lote.get_estado_display()}\nLiberación: {fecha_texto(lote.liberado_en)}\n'
                         f'Vencimiento: {fecha_texto(lote.vence_en)}',
                         enlaces=[enlace('Trazabilidad pública', 'trazabilidad_lote', lote.codigo)])
    if intencion in ('vencimientos', 'plan', 'indicadores'):
        if not tiene_rol(u, 'production'):
            return denegado()
        if intencion == 'vencimientos':
            dias = [hoy + timedelta(days=1)] if 'manana' in normalizar(texto) else [hoy]
            if 'hoy' in normalizar(texto) and 'manana' in normalizar(texto):
                dias = [hoy, hoy + timedelta(days=1)]
            lotes = Lote.objects.filter(vence_en__date__in=dias).select_related('producto').order_by('vence_en')
            return respuesta('\n'.join(f'{l.codigo}: {l.producto.name}, vence {fecha_texto(l.vence_en)}, '
                                       f'{l.get_estado_display()}.' for l in lotes[:30]) or 'No hay lotes que venzan en la jornada consultada.',
                             enlaces=[enlace('Ver lotes', 'planta_lotes')])
        if intencion == 'plan':
            planes = PlanProduccion.objects.filter(fecha=hoy).prefetch_related('detalles__producto')
            if 'agente' in normalizar(texto) or 'propone' in normalizar(texto):
                planes = planes.filter(origen='agente')
            textos = []
            for p in planes[:3]:
                textos.append(f'Plan {p.pk}, {p.get_origen_display()}, {p.get_estado_display()}:\n' +
                              '\n'.join(f'{d.producto.name}: recomienda {d.cantidad_recomendada}, '
                                        f'aprobado {d.cantidad_aprobada if d.cantidad_aprobada is not None else "pendiente"}.'
                                        for d in p.detalles.all()) + '\n' + p.explicacion)
            return respuesta('\n\n'.join(textos) or 'Todavía no hay una propuesta registrada para hoy. Puedes solicitarla en Plan de producción; quedará pendiente de aprobación.',
                             enlaces=[enlace('Plan de producción', 'planta_planes')])
        desde = hoy - timedelta(days=29)
        k = indicadores.calcular(desde, hoy)
        evaluacion = pronostico.evaluar(list(Product.objects.filter(activo=True).values_list('pk', flat=True)),
                                        desde, hoy, incluir_simulados=False)
        def porcentaje(v):
            return f'{v} %' if v is not None else 'sin datos suficientes'
        errores = '; '.join(f'{pronostico.MODELOS[m]}: {porcentaje(v["wape"])}' for m, v in evaluacion.items())
        return respuesta(f'Últimos 30 días ({desde:%d/%m}–{hoy:%d/%m}), sin datos simulados.\n'
                         f'OTIF: {porcentaje(k["otif_pct"])}\nFaltantes: {k["faltante_unidades"]} unidades\n'
                         f'Sobrantes registrados: {k["sobrante_unidades"]} unidades\nWAPE: {errores}',
                         enlaces=[enlace('Indicadores', 'planta_indicadores')])
    if intencion == 'ayuda':
        sugerencias = ['Precio de un producto', 'Horarios de entrega', 'Registrar un pedido', '¿Cómo va mi pedido?']
        if tiene_rol(u, 'production'):
            sugerencias = ['Plan de producción de hoy', '¿Qué propone el agente?', 'Indicadores', 'Cierre diario']
        return respuesta('Puedo consultar catálogo, precios, disponibilidad, tus pedidos y trazabilidad por código. '
                         'También guío pedidos paso a paso y, con permiso de producción, el cierre diario, lotes, planes e indicadores. '
                         'Escribe «cancelar» para abandonar un flujo.', sugerencias)
    return respuesta('No entendí la consulta. Prueba con el nombre del producto o un código de pedido/lote.',
                     ['¿Qué puedes hacer?', '¿Cuánto hay de pan de agua?', 'Pedido 15', 'Horarios de entrega'])


def guardar(request, estado):
    request.session[CLAVE] = estado


def iniciar(request, flujo):
    rol = 'client' if flujo == 'registrar' else 'production'
    if not tiene_rol(request.user, rol):
        return denegado()
    estado = {'usuario': request.user.pk, 'flujo': flujo, 'paso': 'producto' if flujo == 'registrar' else 'lote',
              'token': uuid.uuid4().hex, 'fecha': timezone.localdate().isoformat()}
    if flujo == 'registrar':
        guardar(request, estado)
        return respuesta('Vamos a registrar un pedido para tu cuenta. ¿Qué producto deseas?',
                         list(Product.objects.filter(activo=True).values_list('name', flat=True)[:5]))
    balance = indicadores.balance_material(timezone.localdate())
    texto = 'Balance de hoy (incluye datos simulados si existen):\n' + '\n'.join(
        f'{f["producto"].name}: inicial {f["inicial"]}, producción {f["produccion"]}, '
        f'ventas {f["ventas"]}, sobrantes salidos {f["sobrantes"]}, final {f["final"]}; '
        f'{"conciliado" if f["cuadra"] else "revisar kardex"}.' for f in balance)
    lotes = [l for l in Lote.objects.filter(estado__in=['liberado', 'vencido']).select_related('producto')
             if l.cantidad_aceptada - l.asignado - l.salidas > 0]
    if not lotes:
        return respuesta(texto + '\nNo hay lotes con sobrantes por clasificar. Para saldo sin lote, utiliza Cierre diario.',
                         enlaces=[enlace('Cierre diario', 'planta_cierre')])
    guardar(request, estado)
    return respuesta(texto + '\n¿Qué lote deseas clasificar? Luego indicarás cantidad y destino.',
                     [l.codigo for l in lotes[:5]])


def continuar(request, texto, e):
    t = normalizar(texto)
    rol = 'client' if e['flujo'] == 'registrar' else 'production'
    if e.get('usuario') != request.user.pk or not tiene_rol(request.user, rol):
        request.session.pop(CLAVE, None)
        return denegado()
    if e['fecha'] != timezone.localdate().isoformat():
        request.session.pop(CLAVE, None)
        return respuesta('La jornada cambió. Inicia de nuevo el flujo para revisar los datos actuales.')
    if t in ('cancelar', 'salir', 'no'):
        request.session.pop(CLAVE, None)
        return respuesta('Operación cancelada. No se guardó ningún cambio.', ['Ayuda'])
    if e['flujo'] == 'registrar':
        return paso_pedido(request, texto, t, e)
    return paso_cierre(request, texto, t, e)


def avanzar(request, e, paso, texto, sugerencias=None, enlaces=None):
    e['paso'] = paso
    guardar(request, e)
    return respuesta(texto, sugerencias, enlaces)


def datos_checkout(request, e):
    from tienda.views import _datos_pedido
    u = request.user
    post = {**e['contacto'], 'modalidad': e['modalidad'], 'fecha_entrega': e['dia'], 'franja': e['franja'],
            'acepta_privacidad': 'on', 'metodo_pago': 'Efectivo contra entrega', 'tipo_cliente': u.tipo_cliente,
            'zona': str(u.zona_id) if u.zona_id else '', 'referencia': u.referencia_acceso}
    return _datos_pedido(post)


def paso_pedido(request, texto, t, e):
    from tienda.views import FRANJAS
    paso = e['paso']
    if paso == 'producto':
        p, duda = elegir_producto(texto)
        if duda:
            return duda
        e.update(producto=p.pk, precio=str(p.price))
        return avanzar(request, e, 'cantidad', f'{p.name}, ${p.price:.2f}. ¿Cuántas unidades deseas?')
    if paso == 'cantidad':
        if not re.fullmatch(r'\d{1,6}', t) or not 0 < int(t) <= 99999:
            return respuesta('Indica una cantidad entera entre 1 y 99999.')
        e['cantidad'] = int(t)
        return avanzar(request, e, 'modalidad', '¿Entrega a domicilio o retiro en planta?', ['Entrega', 'Retiro'])
    if paso == 'modalidad':
        modalidad = 'retiro' if t in ('retiro', 'retirar', 'retiro en planta') else 'entrega' if t in ('entrega', 'domicilio', 'entrega a domicilio') else None
        if not modalidad:
            return respuesta('Elige Entrega o Retiro.', ['Entrega', 'Retiro'])
        e['modalidad'] = modalidad
        return avanzar(request, e, 'horario', 'Indica el día (hoy, mañana o AAAA-MM-DD) y la franja, por ejemplo «mañana 09-11».\n' +
                       ', '.join(f[0] for f in FRANJAS), ['Mañana 09-11', 'Mañana 14-16'])
    if paso == 'horario':
        fecha = re.search(r'\b\d{4}-\d{2}-\d{2}\b', t)
        dia = fecha[0] if fecha else (timezone.localdate() + timedelta(days=1 if 'manana' in t else 0)).isoformat() if re.search(r'\b(hoy|manana)\b', t) else None
        franja = next((f[0] for f in FRANJAS if re.search(r'(?<!\d)' + f[0] + r'(?!\d)', t)), None)
        if not dia or not franja:
            return respuesta('Escribe el día y una franja válida, por ejemplo «mañana 09-11».')
        e.update(dia=dia, franja=franja)
        u = request.user
        e['contacto'] = {'nombre': u.get_full_name().strip() or u.username, 'telefono': u.telefono, 'direccion': u.direccion}
        return pedir_contacto(request, e)
    if paso in ('telefono', 'direccion'):
        limite = 50 if paso == 'telefono' else 250
        if not texto.strip() or len(texto.strip()) > limite:
            return respuesta(f'Indica un dato de hasta {limite} caracteres.')
        e['contacto'][paso] = texto.strip()
        return pedir_contacto(request, e)
    if paso == 'privacidad':
        if t not in ('si', 'acepto'):
            return respuesta('¿Aceptas el tratamiento de datos para este pedido? Responde sí o no.', ['Sí', 'No'])
        return resumen_pedido(request, e)
    if paso == 'confirmar':
        if t != 'si':
            return respuesta('Para guardar el pedido responde únicamente sí o no.', ['Sí', 'No'])
        p = Product.objects.filter(pk=e['producto'], activo=True).first()
        if not p:
            request.session.pop(CLAVE, None)
            return respuesta('El producto ya no está disponible. Inicia otro pedido.')
        if str(p.price) != e['precio']:
            e['precio'] = str(p.price)
            return resumen_pedido(request, e, 'El precio cambió; revisa el nuevo total. ')
        datos, error = datos_checkout(request, e)
        if error:
            return avanzar(request, e, 'horario', error + ' Indica un nuevo día y franja.')
        try:
            # Una clave por operación evita duplicar pedidos por reenvío.
            with transaction.atomic():
                p = Product.objects.select_for_update().get(pk=p.pk)
                if str(p.price) != e['precio']:
                    e['precio'] = str(p.price)
                    return resumen_pedido(request, e, 'El precio cambió; revisa el nuevo total. ')
                v, creado = servicios.crear_pedido({p.pk: e['cantidad']}, datos, usuario=request.user,
                                                  clave_idempotencia='chat-' + e['token'])
        except servicios.ErrorOperacion as exc:
            request.session.pop(CLAVE, None)
            return respuesta(str(exc), ['Registrar un pedido'])
        request.session.pop(CLAVE, None)
        return respuesta(f'Pedido #TUL-{v.pk} {"registrado" if creado else "ya registrado"}. Total: ${v.total:.2f}. '
                         f'Promesa: {fecha_texto(v.fecha_promesa)}. Pago en efectivo contra entrega/retiro.',
                         enlaces=[enlace('Mis pedidos', 'mis_pedidos')])
    return respuesta('Escribe cancelar para reiniciar el pedido.')


def pedir_contacto(request, e):
    for campo in ('telefono', 'direccion'):
        if campo == 'direccion' and e['modalidad'] == 'retiro':
            continue
        if not e['contacto'][campo]:
            return avanzar(request, e, campo, f'Indica tu {"teléfono" if campo == "telefono" else "dirección de entrega"}. Se usará solo en este pedido.')
    datos, error = datos_checkout(request, e)
    if error:
        return avanzar(request, e, 'horario', error + ' Indica de nuevo el día y la franja.')
    return avanzar(request, e, 'privacidad', 'El pedido utilizará los datos de contacto de tu cuenta y los que acabas de indicar. '
                   'Pago: efectivo contra entrega o retiro. ¿Aceptas el tratamiento de datos personales para este pedido? Sí/no.',
                   ['Sí', 'No'], [enlace('Política de privacidad', 'privacidad')])


def resumen_pedido(request, e, prefijo=''):
    p = Product.objects.get(pk=e['producto'])
    return avanzar(request, e, 'confirmar', prefijo + f'{e["cantidad"]} × {p.name}, total ${p.price * e["cantidad"]:.2f}. '
                   f'Modalidad: {e["modalidad"]}. Día: {e["dia"]}, franja {e["franja"]}. '
                   f'Nombre: {e["contacto"]["nombre"]}. Teléfono: {e["contacto"]["telefono"]}. '
                   f'Dirección: {e["contacto"]["direccion"] if e["modalidad"] == "entrega" else "retiro en planta"}. '
                   'Pago en efectivo. ¿Confirmas? Sí/no.', ['Sí', 'No'])


def paso_cierre(request, texto, t, e):
    paso = e['paso']
    if paso == 'lote':
        lote = Lote.objects.select_related('producto').filter(codigo__iexact=texto.strip(), estado__in=['liberado', 'vencido']).first()
        if not lote:
            return respuesta('Indica un código válido de lote liberado o vencido.')
        restante = lote.cantidad_aceptada - lote.asignado - lote.salidas
        if restante <= 0:
            return respuesta('Ese lote no tiene sobrantes por clasificar. Elige otro lote.')
        e['lote'] = lote.pk
        return avanzar(request, e, 'cantidad', f'{lote.codigo}, {lote.producto.name}: {restante} unidades sin vender. ¿Cuántas clasificarás?')
    if paso == 'cantidad':
        if not re.fullmatch(r'\d{1,6}', t) or not 0 < int(t) <= 99999:
            return respuesta('Indica una cantidad entera positiva de hasta 99999.')
        e['cantidad'] = int(t)
        return avanzar(request, e, 'destino', '¿Qué destino tendrán los sobrantes?', [n for _, n in Sobrante.DESTINOS])
    if paso == 'destino':
        destinos = {'venta posterior': 'venta_posterior', 'donacion': 'donacion', 'reproceso': 'reproceso', 'descarte': 'descarte'}
        destino = next((v for k, v in destinos.items() if t == v or t.startswith(k)), None)
        if not destino:
            return respuesta('Elige venta posterior, donación, reproceso o descarte.')
        e['destino'] = destino
        return avanzar(request, e, 'motivo', 'Indica el motivo del destino (máximo 150 caracteres).')
    if paso == 'motivo':
        if not texto.strip() or len(texto.strip()) > 150:
            return respuesta('Indica un motivo entre 1 y 150 caracteres.')
        e['motivo'] = texto.strip()
        l = Lote.objects.get(pk=e['lote'])
        return avanzar(request, e, 'confirmar', f'Lote {l.codigo}: {e["cantidad"]} unidades a '
                       f'{dict(Sobrante.DESTINOS)[e["destino"]]}. Motivo: {e["motivo"]}. ¿Confirmas? Sí/no.', ['Sí', 'No'])
    if paso == 'confirmar':
        if t != 'si':
            return respuesta('Responde únicamente sí o no para confirmar el registro.', ['Sí', 'No'])
        try:
            with transaction.atomic():
                # Orden de bloqueo: producto y luego lote; se revalida al escribir.
                lote = Lote.objects.get(pk=e['lote'])
                producto = Product.objects.select_for_update().get(pk=lote.producto_id)
                lote = Lote.objects.select_for_update().get(pk=lote.pk)
                motivo = f'{e["motivo"]} [chat:{e["token"]}]'
                if not Sobrante.objects.filter(motivo=motivo, registrado_por=request.user).exists():
                    if lote.estado not in ('liberado', 'vencido'):
                        raise servicios.ErrorOperacion('El estado del lote cambió; revisa el cierre diario.')
                    if e['destino'] == 'venta_posterior' and (lote.vencido or lote.estado != 'liberado'):
                        raise servicios.ErrorOperacion('Un lote vencido no puede destinarse a venta posterior.')
                    restante = lote.cantidad_aceptada - lote.asignado - lote.salidas
                    # Venta posterior no es una salida: evitar clasificarla dos veces hoy.
                    clasificado = lote.sobrantes.filter(fecha=timezone.localdate(), destino='venta_posterior').aggregate(
                        total=Sum('cantidad'))['total'] or 0
                    if e['cantidad'] > restante - clasificado:
                        raise servicios.ErrorOperacion('La cantidad supera el saldo pendiente de clasificar del lote.')
                    if lote.estado == 'liberado' and lote.vencido:
                        servicios.vencer_lotes(usuario=request.user)
                        lote.refresh_from_db()
                    servicios.registrar_sobrante(producto, e['cantidad'], e['destino'], request.user,
                                                 lote=lote, motivo=motivo, es_simulado=lote.es_simulado)
        except servicios.ErrorOperacion as exc:
            request.session.pop(CLAVE, None)
            return respuesta(str(exc), ['Cierre diario'])
        request.session.pop(CLAVE, None)
        return respuesta('Sobrante registrado y balance actualizado.', ['Cierre diario'], [enlace('Ver cierre', 'planta_cierre')])
    return respuesta('Escribe cancelar para reiniciar el cierre.')


def responder(request, texto):
    estado = request.session.get(CLAVE)
    if estado:
        return continuar(request, texto, estado)
    if normalizar(texto) in ('cancelar', 'salir', 'no'):
        return respuesta('No hay ninguna operación pendiente.', ['Ayuda'])
    intencion = detectar_intencion(texto)
    if intencion in ('registrar', 'cierre'):
        return iniciar(request, intencion)
    return consulta(request, texto, intencion)


@require_POST
@csrf_protect
def mensaje(request):
    """Contrato JSON único; CSRF se mantiene también para visitantes."""
    if request.content_type != 'application/json':
        return JsonResponse(respuesta('Envía el mensaje como JSON.'), status=400)
    try:
        if len(request.body) > 4096:
            return JsonResponse(respuesta('El mensaje debe tener hasta 500 caracteres.'), status=400)
        datos = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse(respuesta('JSON no válido.'), status=400)
    texto = datos.get('mensaje') if isinstance(datos, dict) else None
    if not isinstance(texto, str) or not texto.strip() or len(texto) > 500:
        return JsonResponse(respuesta('Escribe un mensaje de 1 a 500 caracteres.'), status=400)
    return JsonResponse(responder(request, texto.strip()))
