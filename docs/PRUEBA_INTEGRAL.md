# Prueba integral y guion del video (sección 5.5.7)

Recorre un pedido desde la captura hasta la entrega y el tablero. Usa datos **de prueba** y no muestres teléfonos ni
direcciones reales en el video.

## Preparación

```powershell
.venv\Scripts\activate
python manage.py runserver 0.0.0.0:8000
```

Usuarios: un cliente, `Vendedor`, `repartidor`, `responsable` (con contraseña asignada) y `admin`.

## Recorrido feliz

| # | Quién | Dónde | Qué hacer | Evidencia a mostrar |
|---|---|---|---|---|
| 1 | Responsable | Plan de producción | Jornada = hoy → *Generar propuesta*; leer la explicación; cambiar una cantidad **con motivo**; *Aprobar* | Plan aprobado con cantidad original, aprobada y motivo |
| 2 | Responsable | Lotes | Registrar la tanda vinculada al plan → *Liberar* | Código de lote, QR, insumos descontados, disponible en la tienda |
| 3 | Cliente | Tienda | Agregar al carrito, elegir modalidad, día y horario, aceptar privacidad, confirmar | Mensaje "Pedido #TUL-… recibido" con promesa |
| 4 | Vendedor/Responsable | Gestión de pedidos | Abrir el pedido → *Confirmar* | Hora de confirmación; pedido en la cola de Odoo |
| 5 | Repartidor | Entregas | *Tomar pedido* → *Marcar como entregado* | Horas de salida y entrega, "a tiempo" |
| 6 | Cliente | Mis pedidos | Ver estado "Entregado" y abrir el QR del lote | Trazabilidad pública sin datos sensibles |
| 7 | Responsable | Cierre diario | Ver balance; registrar sobrante con destino | Balance cuadrado; sobrante en kg |
| 8 | Responsable | Indicadores | Ver OTIF, lead time, sobrante %, E1–E3; *Exportar para Power BI* | ZIP con hechos y dimensiones |

## Manejo de errores (cada caso tiene una prueba automática en `planta/tests.py`)

| Caso | Cómo provocarlo | Resultado esperado |
|---|---|---|
| Falta de producto | Pedir más que el disponible | Pedido rechazado, inventario intacto, faltante registrado |
| Falta de insumo | Registrar un lote mayor a lo que permiten los insumos | Lote rechazado con el insumo que falta |
| Aprobar sin permiso | Abrir un plan con el usuario Vendedor | "Solo el responsable de producción puede aprobar" |
| Propuesta incompatible | Aprobar una cantidad mayor a la capacidad diaria o menor al lote mínimo | Aprobación bloqueada con el motivo |
| Rechazo de propuesta | *Rechazar propuesta* con comentario | Plan rechazado y registrado (E3) |
| Reenvío de mensaje | Repetir un `POST /api/v1/pedidos/` con la misma `Idempotency-Key` | Mismo pedido, `"duplicado": true`, sin doble descuento |
| Recepción duplicada CEDI | Repetir el `id_recepcion` | `"duplicado": true`; otro id → 409 |
| Sensor desconectado | `simular_sensor ... --cortes` o detener el simulador 6 minutos | Equipo "Sin señal"; no se inventan lecturas |
| Lectura repetida | `simular_sensor ... --reenviar-ultima` | `repetidas_ignoradas: 1` |
| API no disponible | Detener el servidor mientras corre `simular_sensor` | El simulador informa el error; no rellena datos |
| Odoo no disponible | *Odoo → Enviar pendientes* sin configuración | Estado "Error" visible con el motivo; se reintenta sin duplicar |
| Lote vencido | Esperar el vencimiento o ver *Cierre diario* | Sale del inventario vendible; pide registrar su destino |

Ejecutar todas las pruebas: `python manage.py test` (21 pruebas).
