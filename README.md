# Grandma's Bread — gestión de la cadena de suministro de una panadería artesanal

Caso de aplicación: planta de panificación UPEC (Capítulo 5).

Aplicativo Django del **Capítulo 5** (TICs Aplicadas a la Logística, UPEC). Conecta en un mismo flujo verificable:
pedidos en línea y por teléfono → plan de producción (pronóstico + agente con aprobación humana) → lotes con QR e
insumos → inventario por movimientos (kardex) → entregas con promesa → cierre diario (sobrantes y faltantes) →
indicadores, exportación a Power BI, API y Odoo.

Módulos: **Abastecimiento** (proveedores, compras) · **Producción** (plan, lotes, PCC, capacidad, bodega) · **Inventarios** (stock, modelo de inventario, demanda) · **Distribución y transporte** (rutas, despachos) · **Clientes y ventas** (tipos de cliente, reportes) · **Talento humano** (roles) · **Red de distribución**.

El nombre del sistema se cambia con la variable `NOMBRE_SISTEMA`.

> **Nota de alcance.** Los valores del catálogo (recetas, vida útil, capacidades, precios) son **ejemplos a validar**
> con el responsable de la planta (fase F1). El comando `generar_datos_demo` crea **datos simulados** marcados con
> `es_simulado`; sirven para demostrar el sistema y **no son resultados de la planta**. Los indicadores los excluyen
> por defecto.

## 1. Instalación (Windows)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py crear_roles
python manage.py cargar_catalogo_panaderia --desactivar-otros
python manage.py changepassword responsable
python manage.py runserver 0.0.0.0:8000
```

Abrir `http://127.0.0.1:8000` (o `http://<IP-del-equipo>:8000` desde otro computador de la misma red).

Datos de demostración (opcional, se pueden borrar):

```powershell
python manage.py generar_datos_demo          # 8 semanas simuladas hasta ayer
python manage.py generar_datos_demo --borrar # elimina todo lo simulado
```

## 2. Roles y pantallas

| Rol | Cómo se crea | Pantallas |
|---|---|---|
| Cliente | Registro público (`/registro/`) | Tienda, Mis pedidos (estado, lotes con QR, reclamos) |
| Vendedor | Panel admin | Mis productos (activar/desactivar, sin borrar), Mis ventas, Gestión de pedidos |
| Repartidor | Panel admin | Entregas: disponibles → tomar (hora de salida) → entregar (hora de entrega, OTIF) / reportar problema |
| Responsable de producción | Panel admin (rol *Responsable de producción* + *Es staff* + grupo) | Panel de planta, Plan de producción (agente y manual), Lotes, Insumos, Cierre diario, Despachos CEDI, Sensores, Indicadores, Odoo, Gestión de pedidos |
| Administrador | `createsuperuser` | Todo + Reportes y Panel admin |

Iniciar sesión acepta **usuario o correo**.

## 3. Flujo diario (prueba integral, sección 5.5.7)

1. **Pedido**: el cliente compra en la tienda (o se registra por teléfono en *Gestión de pedidos → Registrar pedido*),
   elige modalidad, día y horario (promesa). El total se calcula en el servidor. Si no hay stock, se registra la
   **demanda no atendida** (faltante).
2. **Plan**: en *Plan de producción* el agente propone cantidades con su explicación; el responsable ajusta (con motivo)
   y **aprueba**. También puede elaborar un plan manual (experimento E3).
3. **Producción**: en *Lotes* se registra cada tanda (descuenta insumos según la receta vigente) y se **libera** tras
   la verificación. Solo entonces suma al inventario vendible. Cada lote tiene QR público.
4. **Pedido confirmado → Odoo**: en *Gestión de pedidos* se confirma (total o parcial). Queda en cola para Odoo.
5. **Entrega**: el repartidor toma el pedido (salida) y lo entrega (llegada). Se calcula OTIF y lead time.
6. **Cierre**: en *Cierre diario* se ve el balance material y se registra el destino de los sobrantes.
7. **Indicadores / Power BI**: *Indicadores* muestra la tabla 5C y los experimentos E1–E3; el botón exporta CSV.

Guion detallado para el video: [docs/PRUEBA_INTEGRAL.md](docs/PRUEBA_INTEGRAL.md).

## 4. Comandos

| Comando | Para qué |
|---|---|
| `crear_roles` | Grupos y permisos por rol |
| `cargar_catalogo_panaderia [--desactivar-otros]` | Productos, insumos, recetas, zonas, equipos y token de API de ejemplo |
| `generar_datos_demo [--semanas N] [--borrar]` | Histórico **simulado** para demostración |
| `exportar_powerbi [--incluir-simulados]` | CSV en esquema estrella en `exportes/powerbi/` |
| `sincronizar_odoo` | Envía pedidos confirmados a Odoo (idempotente) |
| `conciliar_inventario` | Verifica que el disponible coincida con el kardex |
| `test` | 21 pruebas automáticas de reglas y manejo de errores |

## 5. Configuración por variables de entorno

| Variable | Uso | Por defecto |
|---|---|---|
| `DJANGO_SECRET_KEY` | Clave secreta en producción | clave de desarrollo |
| `DJANGO_DEBUG` | `0` para producción | `1` |
| `SITE_URL` | Dirección que se codifica en los QR | `http://127.0.0.1:8000` |
| `ODOO_URL`, `ODOO_DB`, `ODOO_USER`, `ODOO_PASSWORD` | Conexión XML-RPC con Odoo | sin configurar |
| `DJANGO_DB`, `DJANGO_MEDIA` | Base y carpeta de archivos alternativas (pruebas) | `db.sqlite3`, `media/` |

Ejemplo en PowerShell: `$env:SITE_URL = "http://172.20.225.228:8000"` antes de `runserver`.

## 6. Estructura

```
tienda/   catálogo, usuarios y roles, pedidos, entregas, trazabilidad pública
planta/   modelos de producción (5.5.4), servicios de inventario, pronóstico, agente, indicadores,
          API, Odoo, exportación Power BI, comandos y pruebas
docs/     diccionario de datos, contrato API, prueba integral, estado por fase, Power BI, SUS, flujo Node-RED
```

## 7. Documentación

- [Estado por fase F1–F10 y pendientes](docs/ESTADO_FASES.md)
- [Diccionario de datos](docs/DICCIONARIO_DATOS.md)
- [Contrato de la API y del CEDI](docs/CONTRATO_API.md)
- [Guía Power BI](docs/POWERBI.md)
- [Prueba integral y guion del video](docs/PRUEBA_INTEGRAL.md)
- [Cuestionario SUS](docs/SUS.md)
