# Contrato de la API (versión 1.0)

Base: `http://<servidor>:8000/api/v1/`. Todas las llamadas requieren la cabecera:

```
Authorization: Token <token>
```

Los tokens se crean en **Panel Admin → Planta de panificación → Tokens de API** (uno por sistema o dispositivo).
Respuestas en JSON. Errores: `{"error": "mensaje"}` con código 400 (datos inválidos), 401 (sin token), 404, 409 (regla
de negocio o conflicto).

## Productos

`GET /api/v1/productos/` → `{"productos": [{"id", "nombre", "precio", "unidad", "disponible", "categoria"}]}`

## Pedidos (idempotente)

`POST /api/v1/pedidos/` con cabecera **`Idempotency-Key: <clave única del sistema emisor>`**

```json
{
  "cliente_nombre": "Ana Pérez",
  "telefono": "0991234567",
  "direccion": "Sucre y Bolívar",
  "modalidad": "entrega",
  "fecha_promesa": "2026-10-13T11:00:00-05:00",
  "metodo_pago": "Efectivo contra entrega",
  "lineas": [{"producto_id": 21, "cantidad": 10}]
}
```

- `201` → `{"id_pedido": 812, "codigo": "TUL-812", "estado": "pendiente", "total": "1.50", "duplicado": false}`
- Reenviar la misma `Idempotency-Key` devuelve `200` con el mismo pedido y `"duplicado": true` (no descuenta dos veces).
- Sin stock suficiente → `409` y la demanda no atendida queda registrada como faltante.

## Lecturas de sensores

`POST /api/v1/sensores/lecturas/` (una lectura o una lista)

```json
{"equipo": "Horno 1", "valor": 201.4, "unidad": "°C", "medido_en": "2026-10-12T05:32:00-05:00", "secuencia": 1045}
```

- `equipo` debe existir (Panel Admin → Equipos). `medido_en` es la hora del dispositivo; la hora de recepción se guarda
  aparte (`recibido_en`) para detectar retrasos.
- `secuencia` identifica el mensaje: un reenvío con la misma secuencia se ignora (`repetidas_ignoradas`).
- Una lectura ausente **no** se rellena con cero. Si no llegan lecturas en 3 periodos, el equipo aparece "Sin señal".
- Respuesta: `{"creadas": 1, "repetidas_ignoradas": 0, "rechazadas": []}`.

## Consulta de lote (autenticada)

`GET /api/v1/lotes/<codigo>/` → producto, estado, receta, fechas, cantidades, insumos con lote del proveedor y pedidos
abastecidos. La consulta **pública** del QR (`/trazabilidad/lote/<codigo>/`) muestra solo producto, lote, fechas, receta
e insumos, sin cantidades ni clientes.

## Contrato planta → CEDI

1. La planta confirma un despacho en *Planta → Despachos CEDI* (estado `pendiente`).
2. El CEDI lo consulta: `GET /api/v1/cedi/despachos/<id_despacho>/` (pasa a `transmitido`):

```json
{
  "version": "1.0",
  "id_despacho": "DES-20261012153000-A1B2",
  "planta": "Planta de panificación UPEC",
  "destino": "CEDI",
  "fecha": "2026-10-12T15:30:00-05:00",
  "condiciones_conservacion": null,
  "lineas": [
    {"producto": "Pan de agua", "producto_id": 21, "lote": "L20261012-P21-01", "cantidad": 100,
     "unidad": "unidad", "vence_en": "2026-10-13T05:10:00-05:00"}
  ]
}
```

3. El CEDI confirma la recepción: `POST /api/v1/cedi/despachos/<id_despacho>/recepcion/`

```json
{"id_recepcion": "CEDI-REC-5531", "estado": "aceptado", "observaciones": ""}
```

- `estado`: `aceptado` o `discrepancia` (en ese caso incluir el detalle en `observaciones` o `lineas`).
- Respuesta `201`: `{"id_despacho": "...", "estado": "recibido", "duplicado": false}`.
- Reenviar el mismo `id_recepcion` → `200` con `"duplicado": true` (no crea otra recepción).
- Un `id_recepcion` distinto para un despacho ya recibido → `409` (queda para conciliación).

## Ejemplo con PowerShell

```powershell
$h = @{ Authorization = "Token TU_TOKEN"; "Idempotency-Key" = "pedido-0001" }
$cuerpo = '{"cliente_nombre":"Ana","telefono":"099","lineas":[{"producto_id":21,"cantidad":2}]}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/pedidos/ -Headers $h -Body $cuerpo -ContentType "application/json"
```
