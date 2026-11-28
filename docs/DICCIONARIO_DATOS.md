# Diccionario de datos

Generado automáticamente con `python manage.py generar_diccionario` a partir de los modelos.

## Reglas generales

- **Unidades.** Las cantidades de producto terminado son enteras en la unidad del producto (`unidad`, `paquete`, `kg`).
  Las cantidades de insumo usan la unidad del insumo (kg, l, unidad) con 3 decimales. El dinero usa 2 decimales en USD.
  El desperdicio se expresa en kg con `peso_unitario_kg`. Unidades, kilogramos y dinero nunca se mezclan en un campo.
- **Auditoría.** Los eventos guardan `fecha_evento` (cuándo ocurrió), `creado_en` (cuándo se registró) y
  `registrado_por` (usuario de origen).
- **Datos simulados.** `es_simulado = true` identifica datos de demostración; se excluyen de los indicadores por defecto.
- **Correcciones.** No se borran eventos usados en el análisis: se registran movimientos compensatorios con motivo.
- **Inventario.** El disponible de un producto (`Product.stock`) es siempre la suma de `MovimientoInventario.cantidad`
  (verificable con `python manage.py conciliar_inventario`).
- **Demanda (D) para el pronóstico.** Unidades solicitadas en pedidos no cancelados, por día de promesa (o de recepción si
  no hay promesa), más los faltantes registrados ese día. Los días sin operación no se cuentan como ventas cero.
- **Datos personales.** Nombre, teléfono, dirección y coordenadas de clientes solo se usan para el pedido; la exportación
  analítica los reemplaza por un código anónimo (`CLI-xxxxxxxxxx`).


## Aplicación `tienda` — Tienda

### Zona (`tienda_zona`)

Zona de reparto para agrupar clientes (sección 5.3.4).

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | Único. |
| `descripcion` | TextField | no | — |
| `alcance` | CharField | sí | Nivel de la red de distribución Valores: `regional` (Regional), `nacional` (Nacional), `internacional` (Internacional) |

### User (`tienda_user`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `username` | CharField | sí | nombre de usuario. Requerido. 150 carácteres como máximo. Únicamente letras, dígitos y @/./+/-/_ Único. |
| `first_name` | CharField | no | nombre. |
| `last_name` | CharField | no | apellidos. |
| `email` | CharField | no | dirección de correo electrónico. |
| `is_staff` | BooleanField | sí | es staff. Indica si el usuario puede entrar en este sitio de administración. |
| `is_active` | BooleanField | sí | activo. Indica si el usuario debe ser tratado como activo. Desmarque esta opción en lugar de borrar la cuenta. |
| `role` | CharField | sí | Valores: `client` (Cliente), `vendor` (Vendedor), `delivery` (Repartidor), `production` (Responsable de producción) |
| `telefono` | CharField | no | — |
| `direccion` | CharField | no | — |
| `referencia_acceso` | CharField | no | Indicaciones para llegar (separado de las coordenadas) |
| `zona` | ForeignKey → Zona | no | — |
| `latitud` | DecimalField(9,6) | no | — |
| `longitud` | DecimalField(9,6) | no | — |
| `tipo_cliente` | CharField | sí | Valores: `final` (Consumidor final), `minorista` (Minorista), `mayorista` (Mayorista) |

### Categoria (`tienda_categoria`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | Único. |
| `descripcion` | TextField | no | — |
| `orden` | PositiveIntegerField | sí | Posición en la tienda |

### Product (`tienda_product`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `vendor` | ForeignKey → User | sí | — |
| `name` | CharField | sí | Nombre del producto. |
| `description` | TextField | sí | Descripción. |
| `price` | DecimalField(10,2) | sí | Precio. |
| `stock` | PositiveIntegerField | sí | Disponible para venta. Se actualiza solo con movimientos de inventario (kardex) |
| `unidad` | CharField | sí | Valores: `unidad` (Unidad), `paquete` (Paquete), `kg` (Kilogramo) |
| `peso_unitario_kg` | DecimalField(8,3) | sí | Peso por unidad (kg). Para expresar el desperdicio en kilogramos |
| `vida_util_horas` | PositiveIntegerField | sí | Vida útil comercial (horas). Criterio validado por el responsable para este producto |
| `criterio_vida_util` | CharField | no | Fundamento de la vida útil. |
| `requiere_frio` | BooleanField | sí | Requiere cadena de frío. |
| `lote_minimo` | PositiveIntegerField | sí | Lote mínimo de producción (unidades). |
| `capacidad_diaria` | PositiveIntegerField | no | Capacidad máxima diaria (unidades). |
| `activo` | BooleanField | sí | Los productos no se borran: se desactivan para conservar el historial |
| `image` | FileField | no | Foto del producto. |
| `credito_imagen` | CharField | no | Crédito de la foto. Autor, licencia y fuente si la foto no es propia |
| `latitude` | DecimalField(9,6) | no | Latitud. |
| `longitude` | DecimalField(9,6) | no | Longitud. |
| `qr_code` | FileField | no | — |
| `qr_data` | CharField | no | — |
| `created_at` | DateTimeField | no | — |
| `categoria` | ForeignKey → Categoria | no | — |

### CuentaBancaria (`tienda_cuentabancaria`)

Cuenta o QR donde los clientes pagan por transferencia o Deuna.

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `banco` | CharField | sí | Ej.: Banco Pichincha |
| `tipo` | CharField | sí | Valores: `ahorros` (Ahorros), `corriente` (Corriente), `qr` (Solo QR (Deuna u otro)) |
| `numero` | CharField | no | Número de cuenta. |
| `titular` | CharField | sí | — |
| `identificacion` | CharField | no | Cédula o RUC del titular. |
| `correo` | CharField | no | Correo para comprobantes. |
| `qr_imagen` | FileField | no | Imagen del QR (Deuna u otro). Descárgala desde la app de tu banco y súbela aquí |
| `instrucciones` | CharField | no | — |
| `activa` | BooleanField | sí | — |
| `orden` | PositiveIntegerField | sí | — |

### Venta (`tienda_venta`)

Pedido de un cliente (Pedido en el modelo de la sección 5.5.4).

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `cliente` | ForeignKey → User | no | — |
| `repartidor` | ForeignKey → User | no | — |
| `registrado_por` | ForeignKey → User | no | Usuario que capturó el pedido (teléfono/mostrador) |
| `estado` | CharField | sí | Valores: `pendiente` (Recibido), `confirmado` (Confirmado), `en_camino` (En camino), `entregado` (Entregado), `cancelado` (Cancelado) |
| `canal` | CharField | sí | Valores: `web` (Tienda en línea), `telefono` (Teléfono), `mostrador` (Mostrador), `api` (API / sistema externo) |
| `modalidad` | CharField | sí | Valores: `entrega` (Entrega a domicilio), `retiro` (Retiro en planta) |
| `cliente_nombre` | CharField | sí | — |
| `telefono` | CharField | sí | — |
| `direccion` | CharField | no | — |
| `referencia_acceso` | CharField | no | — |
| `zona` | ForeignKey → Zona | no | — |
| `latitud` | DecimalField(9,6) | no | — |
| `longitud` | DecimalField(9,6) | no | — |
| `tipo_cliente` | CharField | sí | Valores: `final` (Consumidor final), `minorista` (Minorista), `mayorista` (Mayorista) |
| `metodo_pago` | CharField | sí | — |
| `total` | DecimalField(10,2) | sí | — |
| `fecha_promesa` | DateTimeField | no | Promesa de entrega/retiro. |
| `acepta_privacidad` | BooleanField | sí | — |
| `observaciones` | TextField | no | — |
| `motivo_cancelacion` | CharField | no | — |
| `clave_idempotencia` | CharField | no | Único. |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `estado_pago` | CharField | sí | Valores: `contra_entrega` (Efectivo contra entrega), `pendiente` (Pendiente de comprobante), `por_verificar` (Por verificar), `verificado` (Verificado), `rechazado` (Rechazado) |
| `referencia_pago` | CharField | no | N.º de comprobante o referencia. |
| `comprobante_pago` | FileField | no | — |
| `cuenta_pago` | ForeignKey → CuentaBancaria | no | Cuenta a la que pagó. |
| `pago_verificado_por` | ForeignKey → User | no | — |
| `pago_verificado_en` | DateTimeField | no | — |
| `nota_pago` | CharField | no | — |
| `fecha` | DateTimeField | no | Recibido en. |
| `confirmado_en` | DateTimeField | no | — |
| `salida_en` | DateTimeField | no | — |
| `entregado_en` | DateTimeField | no | — |
| `cancelado_en` | DateTimeField | no | — |

### DetalleVenta (`tienda_detalleventa`)

Línea de pedido: cantidad solicitada y cantidad confirmada.

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `venta` | ForeignKey → Venta | sí | — |
| `producto` | ForeignKey → Product | no | — |
| `cantidad` | PositiveIntegerField | sí | Cantidad solicitada. |
| `cantidad_confirmada` | PositiveIntegerField | no | — |
| `precio_unitario` | DecimalField(10,2) | no | — |
| `subtotal` | DecimalField(10,2) | sí | — |

## Aplicación `planta` — Planta de panificación

### Proveedor (`planta_proveedor`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | Único. |
| `ruc` | CharField | no | — |
| `contacto` | CharField | no | — |
| `telefono` | CharField | no | — |
| `correo` | CharField | no | — |
| `ciudad` | CharField | no | — |
| `dias_entrega` | PositiveIntegerField | sí | Tiempo de entrega (lead time) en días |
| `activo` | BooleanField | sí | — |

### Insumo (`planta_insumo`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | Único. |
| `unidad` | CharField | sí | Valores: `kg` (Kilogramo), `l` (Litro), `unidad` (Unidad) |
| `stock_minimo` | DecimalField(10,3) | sí | — |
| `proveedor_principal` | ForeignKey → Proveedor | no | — |

### RecepcionInsumo (`planta_recepcioninsumo`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `insumo` | ForeignKey → Insumo | sí | — |
| `proveedor` | ForeignKey → Proveedor | sí | — |
| `cantidad` | DecimalField(10,3) | sí | — |
| `lote_proveedor` | CharField | no | — |
| `fecha_vencimiento` | DateField | no | — |
| `aceptado` | BooleanField | sí | — |
| `observacion` | CharField | no | — |

### MovimientoInsumo (`planta_movimientoinsumo`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `insumo` | ForeignKey → Insumo | sí | — |
| `tipo` | CharField | sí | Valores: `recepcion` (Recepción), `consumo` (Consumo en lote), `ajuste` (Ajuste) |
| `cantidad` | DecimalField(10,3) | sí | Positivo entra, negativo sale |
| `motivo` | CharField | no | — |
| `recepcion` | ForeignKey → RecepcionInsumo | no | — |
| `lote` | ForeignKey → Lote | no | — |

### Receta (`planta_receta`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `producto` | ForeignKey → Product | sí | — |
| `version` | PositiveIntegerField | sí | — |
| `vigente_desde` | DateField | sí | — |
| `rendimiento_tanda` | PositiveIntegerField | sí | Unidades que produce una tanda |
| `activa` | BooleanField | sí | — |
| `notas` | TextField | no | — |
| `creado_en` | DateTimeField | no | — |
| `creado_por` | ForeignKey → User | no | — |

### DetalleReceta (`planta_detallereceta`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `receta` | ForeignKey → Receta | sí | — |
| `insumo` | ForeignKey → Insumo | sí | — |
| `cantidad_por_tanda` | DecimalField(10,3) | sí | — |

### PlanProduccion (`planta_planproduccion`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha` | DateField | sí | Jornada que se planifica |
| `origen` | CharField | sí | Valores: `manual` (Responsable (manual)), `agente` (Agente de planificación) |
| `estado` | CharField | sí | Valores: `propuesto` (Pendiente de aprobación), `aprobado` (Aprobado), `rechazado` (Rechazado) |
| `creado_por` | ForeignKey → User | no | — |
| `inicio_planificacion` | DateTimeField | sí | — |
| `plan_listo_en` | DateTimeField | no | — |
| `aprobado_por` | ForeignKey → User | no | — |
| `aprobado_en` | DateTimeField | no | — |
| `version_modelo` | CharField | no | — |
| `datos_consultados` | JSONField | no | — |
| `explicacion` | TextField | no | — |
| `comentario` | TextField | no | — |
| `es_simulado` | BooleanField | sí | — |

### DetallePlan (`planta_detalleplan`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `plan` | ForeignKey → PlanProduccion | sí | — |
| `producto` | ForeignKey → Product | sí | — |
| `demanda_pronosticada` | DecimalField(10,2) | sí | — |
| `pedidos_firmes` | PositiveIntegerField | sí | — |
| `stock_utilizable` | PositiveIntegerField | sí | — |
| `cantidad_recomendada` | PositiveIntegerField | sí | Cantidad original del plan |
| `cantidad_aprobada` | PositiveIntegerField | no | — |
| `motivo_ajuste` | CharField | no | — |

### Pronostico (`planta_pronostico`)

Pronóstico guardado tal como se calculó (no se sobrescribe al conocer la venta).

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `producto` | ForeignKey → Product | sí | — |
| `fecha_objetivo` | DateField | sí | — |
| `modelo` | CharField | sí | — |
| `valor` | DecimalField(10,2) | sí | — |
| `datos_hasta` | DateField | sí | Último día de datos usado |
| `calculado_en` | DateTimeField | no | — |
| `detalle_plan` | ForeignKey → DetallePlan | no | — |

### Lote (`planta_lote`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `codigo` | CharField | sí | Único. |
| `producto` | ForeignKey → Product | sí | — |
| `receta` | ForeignKey → Receta | no | — |
| `detalle_plan` | ForeignKey → DetallePlan | no | — |
| `tanda` | PositiveIntegerField | sí | — |
| `cantidad_producida` | PositiveIntegerField | sí | — |
| `cantidad_aceptada` | PositiveIntegerField | sí | Unidades que pasan la verificación |
| `estado` | CharField | sí | Valores: `en_proceso` (En proceso / verificación), `liberado` (Liberado para venta), `bloqueado` (Bloqueado), `vencido` (Vencido) |
| `liberado_en` | DateTimeField | no | — |
| `vence_en` | DateTimeField | no | — |
| `observacion` | CharField | no | — |
| `qr_code` | FileField | no | — |

### ConsumoLote (`planta_consumolote`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `lote` | ForeignKey → Lote | sí | — |
| `insumo` | ForeignKey → Insumo | sí | — |
| `cantidad` | DecimalField(10,3) | sí | — |
| `recepcion_origen` | ForeignKey → RecepcionInsumo | no | Lote del proveedor usado (trazabilidad hacia atrás) |

### MovimientoInventario (`planta_movimientoinventario`)

Kardex de producto terminado: el stock disponible es la suma de estos movimientos.

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `producto` | ForeignKey → Product | sí | — |
| `tipo` | CharField | sí | Valores: `inicial` (Saldo inicial), `produccion` (Lote liberado), `venta` (Reserva por pedido), `cancelacion` (Pedido cancelado), `devolucion` (Devolución con reingreso), `sobrante` (Salida de sobrante), `bloqueo` (Lote bloqueado), `vencimiento` (Lote vencido sin vender), `despacho_cedi` (Despacho a CEDI), `ajuste` (Ajuste con motivo) |
| `cantidad` | IntegerField | sí | Positivo entra, negativo sale |
| `lote` | ForeignKey → Lote | no | — |
| `venta` | ForeignKey → Venta | no | — |
| `motivo` | CharField | no | — |

### AsignacionLote (`planta_asignacionlote`)

Qué lote abastece cada línea de pedido (un lote puede abastecer varios pedidos).

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `detalle` | ForeignKey → DetalleVenta | sí | — |
| `lote` | ForeignKey → Lote | sí | — |
| `cantidad` | PositiveIntegerField | sí | — |

### Sobrante (`planta_sobrante`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `fecha` | DateField | sí | Jornada de cierre |
| `producto` | ForeignKey → Product | sí | — |
| `lote` | ForeignKey → Lote | no | — |
| `cantidad` | PositiveIntegerField | sí | — |
| `destino` | CharField | sí | Valores: `venta_posterior` (Venta posterior (sigue disponible)), `donacion` (Donación), `reproceso` (Reproceso autorizado), `descarte` (Descarte) |
| `motivo` | CharField | no | — |

### Faltante (`planta_faltante`)

Demanda no atendida (demanda censurada, sección 5.3.2).

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `producto` | ForeignKey → Product | sí | — |
| `cantidad` | PositiveIntegerField | sí | — |
| `canal` | CharField | sí | — |
| `motivo` | CharField | sí | Valores: `agotado` (Producto agotado), `cancelado` (Cancelado por la planta), `otro` (Otro) |
| `observacion` | CharField | no | — |

### Incidencia (`planta_incidencia`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `venta` | ForeignKey → Venta | sí | — |
| `tipo` | CharField | sí | Valores: `reclamo` (Reclamo), `devolucion` (Devolución), `entrega_parcial` (Entrega parcial), `no_recibido` (No recibido), `error_registro` (Error de registro) |
| `producto` | ForeignKey → Product | no | — |
| `lote` | ForeignKey → Lote | no | — |
| `cantidad` | PositiveIntegerField | sí | — |
| `destino` | CharField | no | Valores: `reingreso` (Reingreso a inventario), `descarte` (Descarte), `donacion` (Donación) |
| `descripcion` | TextField | sí | — |
| `resuelta` | BooleanField | sí | — |

### DespachoCEDI (`planta_despachocedi`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `codigo` | CharField | sí | Único. |
| `planta` | CharField | sí | — |
| `destino` | CharField | sí | — |
| `estado` | CharField | sí | Valores: `borrador` (Borrador), `pendiente` (Pendiente de transmisión), `transmitido` (Transmitido), `recibido` (Recibido por CEDI), `discrepancia` (Recibido con discrepancia) |
| `condiciones_conservacion` | CharField | no | — |
| `id_recepcion_cedi` | CharField | no | Único. |
| `respuesta_cedi` | JSONField | no | — |

### LineaDespacho (`planta_lineadespacho`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `despacho` | ForeignKey → DespachoCEDI | sí | — |
| `lote` | ForeignKey → Lote | sí | — |
| `cantidad` | PositiveIntegerField | sí | — |

### PuntoCritico (`planta_puntocritico`)

Punto crítico de control del proceso (enfoque HACCP), p. ej. temperatura de horneado.

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | — |
| `etapa` | CharField | sí | Valores: `recepcion` (Recepción de insumos), `fermentacion` (Fermentación), `horneado` (Horneado), `enfriamiento` (Enfriamiento), `empaque` (Empaque), `almacenamiento` (Almacenamiento) |
| `producto` | ForeignKey → Product | no | Vacío = aplica a todos los productos |
| `variable` | CharField | sí | Ej.: temperatura interna, tiempo |
| `unidad` | CharField | sí | — |
| `limite_min` | DecimalField(8,2) | no | — |
| `limite_max` | DecimalField(8,2) | no | — |
| `accion_correctiva` | CharField | no | Qué hacer si se sale del límite |
| `activo` | BooleanField | sí | — |

### RegistroPCC (`planta_registropcc`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `fecha_evento` | DateTimeField | sí | — |
| `creado_en` | DateTimeField | no | — |
| `registrado_por` | ForeignKey → User | no | — |
| `es_simulado` | BooleanField | sí | Dato de demostración; no usar como resultado |
| `lote` | ForeignKey → Lote | sí | — |
| `punto` | ForeignKey → PuntoCritico | sí | — |
| `valor` | DecimalField(8,2) | sí | — |
| `cumple` | BooleanField | sí | — |
| `accion_tomada` | CharField | no | — |

### TokenAPI (`planta_tokenapi`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `nombre` | CharField | sí | Sistema o dispositivo que usa el token |
| `token` | CharField | sí | Único. |
| `usuario` | ForeignKey → User | sí | — |
| `activo` | BooleanField | sí | — |
| `creado_en` | DateTimeField | no | — |

### SincronizacionOdoo (`planta_sincronizacionodoo`)

| Campo | Tipo | Obligatorio | Descripción / valores permitidos |
|---|---|---|---|
| `id` | BigAutoField | no | ID. |
| `venta` | ForeignKey → Venta | sí | — |
| `clave` | CharField | sí | Clave de idempotencia (client_order_ref en Odoo) Único. |
| `estado` | CharField | sí | Valores: `pendiente` (Pendiente), `enviado` (Enviado), `error` (Error) |
| `intentos` | PositiveIntegerField | sí | — |
| `odoo_id` | IntegerField | no | — |
| `ultimo_error` | TextField | no | — |
| `actualizado_en` | DateTimeField | no | — |
