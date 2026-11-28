# Chatbot local de Grandma's Bread

Motor determinista en español: no utiliza modelos de lenguaje, APIs externas ni conexión a internet. El widget no añade dependencias externas. El sitio conserva sus recursos visuales anteriores.

## Ejecutar y probar

Desde la carpeta que contiene manage.py, con el entorno virtual del proyecto activado:

```console
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py crear_roles
python manage.py test
python manage.py runserver
```

Abrir http://127.0.0.1:8000 y pulsar «Chat · ¿Te ayudo?» abajo a la derecha. No se añadieron ni modificaron migraciones. La comprobación se realizó con Django 5.2.19. El ZIP original contiene 30 pruebas; se añadieron 20 del chatbot y 3 de integración de voz, para un total de 53. Las advertencias W042 sobre claves automáticas ya correspondían a los modelos del proyecto.

Usar las cuentas existentes. Para crear un cliente, utilizar el registro público. Para personal, usar los roles y grupos correspondientes desde administración. «crear_roles» crea grupos y permisos; no crea usuarios ni los asigna automáticamente a grupos.

## Archivos

| Archivo | Cambio |
| --- | --- |
| planta/chatbot.py | Nuevo: intenciones, consultas, permisos, flujos de sesión y vista JSON |
| tienda/templates/tienda/_chatbot.html | Nuevo: widget flotante con HTML/CSS/JS autónomos |
| tienda/templates/tienda/base.html | Incluye el parcial del widget |
| tienda/urls.py | Registra POST /chatbot/mensaje/ |
| planta/tests.py | Añade 20 pruebas del chatbot y 3 de voz sin alterar las anteriores |
| docs/CHATBOT.md | Esta guía |

## Permisos y alcance

| Perfil | Consultas |
| --- | --- |
| Visitante | Catálogo, precios, horarios y trazabilidad pública sin cantidades ni clientes |
| Cliente | Lo anterior, disponibilidad y sus propios pedidos; pedido guiado para su cuenta |
| Vendedor | Catálogo y pedidos que contienen sus productos; no recibe datos personales por el chat |
| Repartidor | Catálogo y estado de entregas asignadas a su cuenta |
| Producción | Catálogo, lotes, vencimientos, planes, indicadores y cierre guiado; en pedidos solo los propios |
| Superusuario | Todas las consultas y flujos |

Se respeta el campo role usado por las vistas actuales y se reconocen los grupos de crear_roles junto con su permiso correspondiente. El permiso genérico view_venta por sí solo no permite consultar pedidos ajenos. La pertenencia a varios grupos acumula capacidades, pero el filtro de repartidor y vendedor se aplica antes que el de cliente. Ser staff sin rol de producción no concede automáticamente acceso a la planta en el chatbot.

Los planes mostrados son los ya registrados para hoy, incluidas las propuestas y explicaciones del agente existente. Consultarlos no genera ni aprueba planes. Si aún no existe una propuesta, el enlace lleva a la pantalla de planificación. OTIF, faltantes, sobrantes y WAPE se calculan con las funciones existentes para los últimos 30 días, sin datos simulados; WAPE identifica cada modelo de referencia. «Sin datos suficientes» no equivale a cero.

## Pedido guiado

1. Cliente: «Registrar un pedido».
2. Elegir nombre exacto o ID del producto.
3. Cantidad entera positiva.
4. Entrega o Retiro.
5. Día y franja: «Mañana 09-11» o «2026-11-27 14-16».
6. Si faltan, indicar teléfono y dirección. Se usan solo para el pedido, sin modificar el perfil.
7. Aceptar tratamiento de datos, con enlace a privacidad. Se informa el pago en efectivo contra entrega/retiro.
8. Revisar resumen, total y datos de contacto. Responder «Sí» a «¿Confirmas? Sí/no» para guardar.

Aceptar privacidad aún no crea el pedido. «Tal vez» y «Sí por favor» no son confirmación final: se exige exactamente «Sí», normalizado sin tildes. «No» o «Cancelar» abandonan el flujo sin guardar. El total se calcula con precios del servidor y se vuelve a solicitar confirmación si el precio cambia. crear_pedido controla stock, reservas FIFO y kardex; una clave de idempotencia impide duplicar la operación por reenvío. Si el stock ya no alcanza al confirmar, no se crea el pedido. Los datos de demostración siguen las reglas ya existentes del servicio.

## Cierre guiado

1. Producción: «Cierre diario».
2. Se muestra balance material de hoy y códigos de lotes con saldo. El balance incluye simulados, como la pantalla actual, y lo indica expresamente.
3. Elegir lote, cantidad, destino y motivo.
4. Responder «Sí» a la confirmación final.

Se utiliza registrar_sobrante dentro de una transacción, se bloquea producto/lote y se vuelve a comprobar saldo y estado. Se evita clasificar dos veces una venta posterior en la misma jornada y vender posteriormente un lote vencido. Si el lote liberado venció mientras se conversaba, al confirmar una salida se aplica el servicio de vencimiento existente; este revisa los lotes vencidos de la planta. Los sobrantes conservan la marca simulada del lote y un identificador de operación en el motivo para evitar duplicados por reenvío.

El flujo clasifica un lote por operación. Para saldos iniciales sin lote, el chat enlaza a la pantalla Cierre diario. No existe un modelo de «cierre completado»: se registran sobrantes y destinos conforme al modelo original. Al cambiar de día se pide reiniciar el flujo. Los permisos y el usuario se comprueban en cada paso.

## API y voz

POST /chatbot/mensaje/, Content-Type application/json, cuerpo:

```json
{"mensaje": "Horarios de entrega"}
```

Respuesta:

```json
{"respuesta": "…", "sugerencias": ["Registrar un pedido"], "enlaces": [{"texto": "…", "url": "/…/"}]}
```

CSRF obligatorio, incluso para visitantes. El parcial incorpora un token de Django y lo envía mediante X-CSRFToken. Se rechazan JSON inválidos, mensajes vacíos, valores que no sean texto y mensajes superiores a 500 caracteres. GET devuelve 405; errores de entrada, 400; CSRF inválido, 403. La respuesta 403 es la estándar de Django.

El control por voz ya utiliza estos puntos de integración. Consulta docs/VOZ.md. También se pueden probar desde la consola del navegador:

```javascript
// Texto recibido del componente de reconocimiento de voz.
window.enviarMensajeChatbot('Horarios de entrega'); // Devuelve Promise con el JSON, o null en error.

// Texto que podrá leer un componente de síntesis de voz.
window.addEventListener('chatbot:respuesta', evento => {
  console.log(evento.detail.respuesta);
});
```

Los mensajes enviados por voz y teclado se serializan en el widget para mantener el orden de la sesión. El control de voz en tienda/static/tienda/voz.js incorpora reconocimiento y síntesis mediante las APIs del navegador. El historial visual dura hasta recargar la página; el paso pendiente permanece en la sesión del servidor.

## Diez frases para la demo

1. «¿Qué puedes hacer?»
2. «¿Cuánto hay de pan de agua?»
3. «¿Cuánto cuesta el pan de agua?»
4. «¿Cómo va mi pedido?»
5. «¿Qué horarios de entrega tienen?»
6. «¿Qué lotes vencen hoy o mañana?»
7. «Trazabilidad L20261125-P1-01» — reemplazar por un código real del QR.
8. «¿Cuál es el plan de producción de hoy y qué propone el agente?»
9. «Muéstrame los indicadores OTIF, faltantes, sobrantes y WAPE»
10. «Cierre diario» — como responsable; después, «Registrar un pedido» con una cuenta cliente para demostrar el otro flujo.

Para demostrar aislamiento, solicitar desde un cliente el número de un pedido ajeno: la respuesta será igual a la de una referencia no visible. Para demostrar confirmación, avanzar hasta «¿Confirmas?» y responder «No»: no se registrará el pedido ni el sobrante.
