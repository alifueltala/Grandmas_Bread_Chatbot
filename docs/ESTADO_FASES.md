# Estado del proyecto por fase (F1–F10)

Fecha de corte: 12 de octubre de 2026. Criterio: una fase se marca **completa** solo con la evidencia exigida en la
tabla 5.2. "Prototipo listo" significa que el software existe y está probado, pero falta la evidencia de campo.

| Fase | Trabajo previsto | Estado | Evidencia disponible | Pendiente para cerrar |
|---|---|---|---|---|
| F1 | Diagnóstico y línea base | ⏳ Pendiente de campo | Formularios para registrar producción, ventas, sobrantes y faltantes desde el primer día | Visita, mapa validado, mediciones reproducibles de la práctica habitual |
| F2 | Requerimientos y TSM-7 | 🟡 Parcial | Requerimientos verificables implementados (ver abajo) | Matriz TSM-7 con ponderaciones aprobadas |
| F3 | Arquitectura y contrato | ✅ Prototipo listo | Modelo de datos (DICCIONARIO_DATOS.md), API y contrato CEDI (CONTRATO_API.md), pruebas de mensajes | Validar contrato con el CEDI real |
| F4 | Aplicativo e identificación | ✅ Prototipo listo | Módulos de pedidos, producción, lotes, kardex, entregas; QR por lote; transacciones; 21 pruebas | Validar recetas, vida útil y capacidades reales |
| F5 | Odoo y comercio digital | 🟡 Integración lista, sin conexión real | Tienda en línea; cola idempotente hacia Odoo (XML-RPC) probada con un Odoo simulado | Instancia Odoo, correspondencia de productos `UPEC-<id>`, conciliación |
| F6 | Sensores | 🟡 Recepción lista | API de lecturas sin duplicados, detección de "sin señal", simulador y flujo Node-RED | Sensor físico, calibración contra referencia, 4 semanas de datos |
| F7 | Analítica | ✅ Prototipo listo | Indicadores tabla 5C en la app; exportación en esquema estrella | Construir el tablero en Power BI (POWERBI.md) y reconciliar con registros |
| F8 | Pronóstico | 🟡 Modelos de referencia listos | Semana anterior y promedio 4 semanas; evaluación con origen móvil (MAE, WAPE, MAPE, sesgo) | 8 semanas de datos reales; comparar con modelos de mayor complejidad si se justifica |
| F9 | Agente y aprobación | ✅ Prototipo listo | Propuesta con explicación, datos consultados y versión; aprobación solo del responsable; bloqueos por capacidad, lote mínimo, insumos y permisos (probados) | Experimento E3 con datos reales; opcional: conectar un modelo de lenguaje para redactar la explicación |
| F10 | Validación y divulgación | ⏳ Pendiente | Guion de prueba integral, cuestionario SUS | Video, póster, informe E1–E3 con datos reales |

## Requerimientos verificables implementados (5.5.3)

- Un pedido no se confirma sin líneas válidas y promesa registrada.
- El total se calcula en el servidor con los precios de la base de datos.
- El despacho no supera la cantidad disponible y liberada; el inventario nunca queda negativo.
- Un lote no se vende hasta ser liberado; los lotes vencidos salen automáticamente del inventario vendible.
- La receta conserva su versión; el lote guarda la receta usada y los insumos consumidos (con lote del proveedor).
- Las integraciones (API de pedidos, Odoo, recepción CEDI, lecturas de sensor) no duplican ante reintentos.
- Las correcciones se hacen con movimientos compensatorios; los productos se desactivan, no se borran.
- Permisos por rol; el registro público solo crea clientes; solo el responsable aprueba planes.
- El QR público no muestra cantidades ni datos de clientes; la exportación analítica anonimiza clientes.

## Riesgo de calendario

La guía pide **8 semanas** de datos para el pronóstico. Del 12 de octubre al 2 de diciembre hay unas 7 semanas, por lo
que conviene **empezar a registrar desde ya** y, si no existe histórico válido, ampliar la evaluación predictiva y
declarar la limitación (sección 5.5.3).
