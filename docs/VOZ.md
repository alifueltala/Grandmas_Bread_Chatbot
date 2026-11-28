# Control por voz de Grandma's Bread

## Alcance y compatibilidad

Se añadió dictado y lectura utilizando únicamente SpeechRecognition / webkitSpeechRecognition y speechSynthesis del navegador. El proyecto no instala librerías de voz, no solicita claves y no envía audio a Django: solo envía el texto reconocido al endpoint existente, con el mismo CSRF y los mismos permisos.

El navegador decide dónde procesa el reconocimiento. En algunas implementaciones el audio se envía al servicio del propio navegador, por lo que puede necesitar internet. Esta implementación no garantiza dictado sin internet ni procesamiento exclusivamente local. El chatbot de texto conserva su motor local. La síntesis utiliza las voces disponibles en el equipo/navegador; se prefiere es-EC, después es-ES y después cualquier voz es-*.

| Navegador | Comportamiento previsto |
| --- | --- |
| Chrome de escritorio con SpeechRecognition o webkitSpeechRecognition habilitado | Dictado y síntesis, sujetos a permisos y disponibilidad del servicio |
| Edge de escritorio con la API habilitada | Se detecta la API; si la versión o política del equipo no la ofrece, se informa y se oculta Mic |
| Cualquier navegador sin reconocimiento | Se oculta Mic y se desactiva manos libres; el chat escrito sigue funcionando |
| Navegador sin speechSynthesis | Se desactiva lectura y manos libres; se conserva texto y dictado si está disponible |

La marca Chrome/Edge por sí sola no garantiza que la API esté habilitada. Verificar en el equipo de la exposición. Este trabajo incorpora comprobación de capacidades; no instala idiomas ni descarga paquetes de reconocimiento locales.

Referencias técnicas: [SpeechRecognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition) y [Using the Web Speech API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API).

## Actualizar el proyecto que ya está ejecutándose

1. Guardar una copia de respaldo de los archivos actuales. Detener runserver con Ctrl+C.
2. Copiar las carpetas tienda, planta, docs y tests de la actualización dentro de la carpeta que contiene manage.py, combinando carpetas y reemplazando únicamente los archivos incluidos. Esta actualización no contiene base de datos ni entorno virtual.
3. Si se hicieron cambios propios en los mismos archivos después de la entrega anterior, combinar esos cambios antes de reemplazarlos.
4. Con el entorno virtual activo, ejecutar:

```console
python manage.py test
python manage.py runserver
```

No hay nuevas dependencias ni migraciones. En un despliegue que sirve archivos estáticos recopilados, ejecutar también `python manage.py collectstatic --noinput` y publicar el nuevo archivo estático.

5. Abrir http://127.0.0.1:8000/ en el mismo computador. Recargar con Ctrl+F5 para evitar una copia anterior del widget.
6. Iniciar sesión según el flujo que se quiere demostrar. El cliente registra pedidos; producción usa el cierre guiado. Navegar por voz no concede permisos adicionales.

## HTTPS, permisos y primer uso

Usar HTTPS con certificado válido cuando se accede desde otro dispositivo. En el equipo donde corre Django sirven http://localhost:8000/ o http://127.0.0.1:8000/. Una IP de la red por HTTP, como http://192.168.1.10:8000/, no cumple el requisito que verifica el controlador. Si se usa un celular, localhost apunta al celular, no al computador servidor.

1. Abrir el widget y activar «Leer respuestas en voz alta» si se desea escuchar las respuestas. La preferencia se guarda en localStorage; no se guarda el historial ni audio allí.
2. Pulsar «Mic» o Alt+V. La primera vez, autorizar el micrófono en el navegador. No empieza a escuchar al cargar la página.
3. Esperar «Escuchando (es-EC)…». El botón pulsa en rojo y muestra «Parar mic».
4. Hablar con una frase breve. La transcripción provisional se muestra en tiempo real debajo de los controles. Solo los resultados finales se envían.
5. El texto se procesa como consulta o como comando local. Al no hablar, la escucha termina por ausencia de voz o tras 15 segundos sin resultados, sin enviar datos provisionales.
6. Si el navegador informa que es-EC no está disponible, se reintenta una vez con es-ES. No se cambia de idioma por un error de red o de permisos.

Si no hay voz española instalada, el sintetizador solicita es-ES al navegador. Si falla, se indica que se revisen las voces de español del sistema. Las voces que se cargan después del inicio se detectan con voiceschanged.

## Estados y accesibilidad

| Estado | Señal visible |
| --- | --- |
| Inactivo | Botón Mic y mensaje de estado |
| Escuchando | Botón rojo pulsante, texto «Escuchando…», transcripción visible |
| Procesando | Botón con puntos y mensaje de solicitud de permiso, envío o lectura |
| Error | Mensaje específico en la zona de estado y botón rojo oscuro |

Los estados incluyen texto y no dependen solo del color. Botones etiquetados con aria-label, foco visible, uso de Tab y Enter/Espacio, y atajo Alt+V. Con la preferencia del sistema de movimiento reducido no se muestra la animación pulsante. La transcripción intermedia no se anuncia continuamente a lectores de pantalla; los cambios de estado sí tienen aria-live. Todo el chat sigue disponible mediante teclado.

## Comandos exactos de navegación y control

Los comandos se comparan sin tildes, signos de puntuación ni diferencia entre mayúsculas y minúsculas, pero deben ser frases completas. «Lotes» navega; «¿Qué lotes vencen mañana?» consulta al chatbot. Las rutas se inyectan mediante {% url %} desde la plantilla y no se escriben manualmente en voz.js.

| Comando | Acción | Disponible para |
| --- | --- | --- |
| Ir a la tienda | Abre lista_productos | Todos |
| Mis pedidos | Abre mis_pedidos | Cliente o staff, conforme a la vista existente |
| Panel de planta | Abre planta_panel | Producción o staff |
| Lotes | Abre planta_lotes | Producción o staff |
| Indicadores | Abre planta_indicadores | Producción o staff |
| Cierre diario | Abre planta_cierre | Producción o staff |
| Abrir chat | Abre el widget | Todos |
| Cerrar chat | Cierra el widget, detiene micrófono, lectura y manos libres | Todos |
| Repetir | Lee otra vez la última respuesta del servidor, aunque la lectura automática esté apagada | Todos, si existe síntesis |
| Detener | Detiene síntesis y escucha; desactiva manos libres | Todos |
| Ayuda | Muestra y, si la lectura está activada, lee los comandos del perfil actual | Todos |

La lista desplegable «Comandos de voz disponibles» muestra solo los comandos que las vistas permiten a la cuenta. También son botones utilizables con teclado. Si se pronuncia un comando reservado a otro perfil, no se navega ni se envía al chatbot: se informa que no está disponible. Django sigue comprobando el acceso a cada destino.

Al navegar se detiene la voz y no se reanuda automáticamente en la página de destino. Si el chat está cerrado, Alt+V permite abrirlo y empezar a escuchar; no queda un micrófono oculto activo para escuchar «abrir chat».

## Dictado y confirmaciones de los agentes guiados

Las frases que no son comandos se envían con enviarMensajeChatbot(texto), igual que al escribir. No se modificó el endpoint ni se añadió un mecanismo paralelo de creación de datos.

- Cliente: «Registrar un pedido». Seguir producto, cantidad, modalidad, día/franja y datos de contacto si faltan. Ejemplo de horario escrito: «mañana 09-11». Si el reconocimiento dicta números u horas con otra forma, escribir la franja para conservar el formato que valida el chatbot actual.
- Producción: «Iniciar cierre diario» inicia el agente guiado por chat. La frase exacta «Cierre diario» es el comando de navegación requerido y abre su pantalla. Los códigos de lote y las franjas conservan la validación original; cuando el reconocimiento no los transcribe bien, introducirlos por teclado.
- «¿Qué puedes hacer?» consulta la ayuda del chatbot. La palabra exacta «Ayuda» muestra los comandos de voz locales.
- Al estar ante una pregunta de confirmación, «sí», «confirmo» o «dale» se convierten en «sí» para el servidor. Se reconocen frases completas: «sí, pero cambia la cantidad» no se convierte en autorización.
- «No» y «cancelar» conservan la cancelación del flujo. «Detener» solo apaga la voz: no cancela el pedido pendiente de la sesión. Para abandonar ese pedido, decir o escribir «cancelar».
- La aceptación de privacidad y la confirmación final siguen siendo pasos separados. Aceptar privacidad no crea el pedido.

La transcripción reconocida aparece antes del envío. El servidor sigue exigiendo confirmación, calculando total y validando inventario, permisos y estado de sesión. Para registrar un pedido o sobrante real, revisar el resumen antes de confirmarlo.

## Modo manos libres y lectura

Activar «Manos libres» es una acción voluntaria: enciende también lectura y empieza a escuchar. Al terminar cada respuesta hablada, espera 650 ms y vuelve a escuchar. Durante toda la síntesis se aborta la escucha y se descartan resultados tardíos, para evitar que el micrófono capture la respuesta del asistente.

Se desactiva con «detener» durante un turno de escucha, pulsando Mic mientras el modo está activo, con «Detener lectura», al cerrar el chat o al cambiar/ocultar la pestaña. También se desactiva si hay error o silencio para no crear un bucle de reintentos. No se guarda como activado al recargar la página.

Mientras habla el sintetizador, el micrófono está apagado: no puede reconocer «detener» durante esa lectura. Para cortarla inmediatamente, usar el botón «Detener lectura» con ratón o teclado. Al finalizar la lectura, «detener» funciona en el siguiente turno de escucha.

Las respuestas se limpian de URLs, marcas HTML y símbolos antes de hablarse. Se leen las partes textuales, en fragmentos, sin leer la lista de enlaces. Las respuestas del chat escrito también se leen cuando la preferencia está activada.

## Errores previstos

| Caso | Qué hacer |
| --- | --- |
| not-allowed o permiso denegado | Revisar permisos del sitio junto a la dirección; permitir micrófono y volver a pulsar Mic |
| Página por HTTP en una IP de red | Abrir localhost/127.0.0.1 en el equipo servidor o usar HTTPS desde otros dispositivos |
| audio-capture / micrófono ausente | Conectar micrófono, revisar dispositivo de entrada y permisos de micrófono de Windows |
| no-speech o timeout | Esperar «Escuchando», acercarse al micrófono e intentar una frase breve |
| network | Verificar conexión y disponibilidad del reconocimiento del navegador; seguir usando texto |
| Idioma no admitido | Se prueba es-ES; si tampoco funciona, usar un navegador con reconocimiento en español o texto |
| Error de lectura | Revisar voces de español del sistema; utilizar chat escrito |
| Sin API de voz | El botón se oculta y se mantiene el chat de texto |

## Guion de exposición de dos minutos

Preparación: navegador verificado, localhost/HTTPS, micrófono autorizado, volumen moderado, cuenta cliente con un pedido visible o cuenta de demostración sin datos sensibles. Haber probado previamente los permisos de producción con otra cuenta.

| Tiempo | Demostración |
| --- | --- |
| 0:00–0:15 | Mostrar el widget, Mic y el atajo Alt+V. Explicar que el motor del chatbot es local y la disponibilidad del dictado depende del navegador. Activar lectura. |
| 0:15–0:35 | Pulsar Mic y decir «¿Cuánto cuesta el pan de agua?». Mostrar transcripción provisional, respuesta y lectura española. |
| 0:35–0:50 | Pulsar Mic y decir «ayuda». Mostrar únicamente los comandos del cliente. |
| 0:50–1:10 | Decir «mis pedidos». Señalar que se navega a la ruta real del usuario. Abrir el widget de nuevo. |
| 1:10–1:35 | Activar manos libres y preguntar «¿Qué horarios de entrega tienen?». Mostrar que Mic deja de escuchar mientras habla y se reactiva al finalizar. Decir «repetir». |
| 1:35–1:45 | Detener lectura con el botón. Mostrar que manos libres se apagó. |
| 1:45–2:00 | Indicar «Registrar un pedido» para iniciar el flujo y luego «cancelar». Explicar que guardar requiere la confirmación final y que producción dispone de sus propios comandos. |

Prueba complementaria previa a la exposición: completar un pedido de demostración y verificar «confirmo», «dale», «no» y «cancelar» en turnos separados; entrar como producción y comprobar navegación a lotes/indicadores/cierre. No afirmar que se validó una creación si solo se inició y canceló el flujo.

## Pruebas automáticas y límites de la evidencia

```console
python manage.py test
node --test tests/voz.test.cjs
```

Node solo se necesita para ejecutar las pruebas de JavaScript; no para utilizar el sitio. No requiere npm install. La suite utiliza el módulo de pruebas de Node y simula DOM, reconocimiento y síntesis. Se verifican transcripciones provisionales/finales, respaldo de idioma, confirmaciones exactas, comandos y filtrado por rol, lectura y limpieza, persistencia, cancelación, errores, manos libres, bloqueo de eco y teclado. Las pruebas de Django comprueban también comandos renderizados por rol, rutas y disponibilidad del archivo estático.

Las pruebas automatizadas no certifican calidad acústica, permisos reales del sistema ni compatibilidad física de un equipo. La siguiente tabla se deja sin resultados para completarla con participantes reales: no se inventaron resultados de usabilidad.

## Registro de validación con usuarios

Fecha: __________  Participante (código): __________  Rol: __________
Equipo / sistema: __________  Navegador y versión: __________
Entorno (localhost/HTTPS): __________  Micrófono: __________
Tiempo total: __________  Observaciones: ______________________________

Marcar Sí solo después de observar el resultado esperado. Si una función no está disponible en el equipo, registrar el mensaje mostrado y No/No aplica según el protocolo del evaluador.

| Comando / tarea | Resultado esperado | Resultado obtenido | Aprobado sí/no |
| --- | --- | --- | --- |
| Pulsar Mic y permitir acceso | Cambia a escuchando, muestra indicador y transcripción | Pendiente de prueba con usuario | — |
| «¿Cuánto cuesta el pan de agua?» | Texto final enviado una vez y precio real del catálogo | Pendiente de prueba con usuario | — |
| Activar lectura | Respuesta leída en español sin URLs ni símbolos | Pendiente de prueba con usuario | — |
| «Ir a la tienda» | Navega al catálogo sin consultar al chatbot | Pendiente de prueba con usuario | — |
| «Mis pedidos» como cliente | Navega a sus pedidos | Pendiente de prueba con usuario | — |
| «Panel de planta» como producción | Navega al panel permitido | Pendiente de prueba con usuario | — |
| «Lotes» como producción | Navega a logística interna / lotes | Pendiente de prueba con usuario | — |
| «Indicadores» como producción | Navega a indicadores | Pendiente de prueba con usuario | — |
| «Cierre diario» como producción | Navega a la pantalla de cierre | Pendiente de prueba con usuario | — |
| «Panel de planta» como cliente | Informa que no está disponible y no navega | Pendiente de prueba con usuario | — |
| «Ayuda» | Muestra solo los comandos del rol actual | Pendiente de prueba con usuario | — |
| «Cerrar chat» y Alt+V / «Abrir chat» | Cierra sin micrófono oculto; Alt+V abre y activa escucha | Pendiente de prueba con usuario | — |
| «Repetir» | Relee última respuesta sin enviar otra consulta | Pendiente de prueba con usuario | — |
| Activar manos libres y preguntar | Pausa micrófono al hablar y vuelve a escuchar al terminar | Pendiente de prueba con usuario | — |
| «Detener» durante escucha | Desactiva manos libres y micrófono | Pendiente de prueba con usuario | — |
| Botón Detener lectura durante síntesis | Cancela lectura y manos libres | Pendiente de prueba con usuario | — |
| «Confirmo» en la confirmación final | Envía sí; el servidor crea una sola operación válida | Pendiente de prueba con usuario | — |
| «Dale» en otra confirmación final | Envía sí y respeta el total y el stock del servidor | Pendiente de prueba con usuario | — |
| «No» / «Cancelar» en un flujo | Abandona sin crear la operación | Pendiente de prueba con usuario | — |
| Permanecer en silencio | Termina con mensaje y no envía una consulta vacía | Pendiente de prueba con usuario | — |
| Denegar permiso | Mensaje claro y posibilidad de continuar escribiendo | Pendiente de prueba con usuario | — |
| Micrófono desconectado | Mensaje para revisar dispositivo de entrada | Pendiente de prueba con usuario | — |
| Alt+V y navegación por Tab | Control utilizable sin ratón, con foco visible | Pendiente de prueba con usuario | — |
