# Tablero en Power BI (fase F7)

## 1. Obtener los datos

- Desde la app: **Planta → Indicadores → Exportar para Power BI** (descarga un ZIP), o
- Desde la terminal: `python manage.py exportar_powerbi` (deja los CSV en `exportes/powerbi/`).

Por defecto se exportan solo datos reales. Para practicar con los simulados: `--incluir-simulados` (y filtrar o rotular
`es_simulado` en el tablero).

## 2. Modelo en estrella

En Power BI Desktop: *Obtener datos → Texto/CSV* para cada archivo, luego en *Vista de modelo* crear relaciones
**de uno a varios** desde las dimensiones hacia los hechos:

| Dimensión | Campo | Hechos |
|---|---|---|
| `dim_fecha` | `fecha` | `hechos_ventas[fecha]`, `hechos_produccion[fecha]`, `hechos_sobrantes[fecha]`, `hechos_faltantes[fecha]`, `hechos_entregas[fecha]` |
| `dim_producto` | `producto_id` | `hechos_ventas`, `hechos_produccion`, `hechos_sobrantes`, `hechos_faltantes` |
| `dim_zona` | `zona_id` | `hechos_ventas`, `hechos_entregas` |

No relacionar hechos entre sí (evita multiplicar filas).

## 3. Medidas DAX (tabla 5C)

```DAX
Producido = SUM(hechos_produccion[cantidad_aceptada])
Sobrante u = SUM(hechos_sobrantes[cantidad])
Sobrante % = DIVIDE([Sobrante u], [Producido])
Desperdicio kg = CALCULATE(SUM(hechos_sobrantes[peso_kg]), hechos_sobrantes[destino] = "descarte")
Faltante u = SUM(hechos_faltantes[cantidad])
Entregados = CALCULATE(COUNTROWS(hechos_entregas), hechos_entregas[estado] = "entregado")
OTIF % = DIVIDE(CALCULATE(COUNTROWS(hechos_entregas), hechos_entregas[otif] = TRUE()), [Entregados])
Lead time min = AVERAGE(hechos_entregas[lead_time_min])
Pedidos = DISTINCTCOUNT(hechos_ventas[pedido_id])
```

## 4. Páginas sugeridas

1. **Resumen**: tarjetas Producido, Sobrante %, Desperdicio kg, Faltante u, OTIF %, Lead time; fecha de actualización
   (archivo `LEEME.txt`).
2. **Sobrantes y faltantes por producto y día de la semana** (¿qué producto acumula sobrantes?, ¿qué jornada tiene faltantes?).
3. **Servicio**: OTIF y lead time por canal (E2), zona y modalidad.
4. **Temperatura**: `hechos_temperatura` por equipo, con lecturas fuera de rango.

Cada valor puede rastrearse hasta sus filas en los CSV (y estas hasta los registros del aplicativo por sus IDs).
