# Reporte de calidad · fixture-dev-001

Corte `2026-11-29` · datos de prueba: sí · idempotencia verificada: sí.

## Antes y después por tabla

| Tabla | Antes (filas) | Después (conservadas) | Corregidas | Descartadas | Cuarentena |
| --- | ---: | ---: | ---: | ---: | ---: |
| sucursal | 2 | 2 | 2 | 0 | 0 |
| cliente | 4 | 2 | 2 | 2 | 0 |
| producto | 7 | 4 | 1 | 1 | 2 |
| venta | 8 | 2 | 1 | 2 | 4 |
| detalle_venta | 9 | 3 | 0 | 4 | 2 |

## Decisiones por regla

| Regla | Tabla | Acción | Filas | Llaves | Motivo |
| --- | --- | --- | ---: | --- | --- |
| R02 | venta | descartar | 1 | 700007.5 | venta_id no es un entero exacto ('700007.5'). |
| R03 | sucursal | corregir | 1 | 9901 | Espacios repetidos en nombre. |
| R04 | sucursal | corregir | 1 | 9902 | fecha_apertura convertida a ISO 8601. |
| R04 | venta | corregir | 1 | 700001 | fecha convertida a ISO 8601. |
| R05 | venta | cuarentena | 1 | 700004 | fecha imposible ('2026-02-30 10:00'); queda para revisión. |
| R06 | venta | cuarentena | 1 | 700005 | fecha ambigua ('03-04-26'). Lecturas posibles: 2003-04-26, 2026-03-04, 2026-04-03. |
| R07 | cliente | anular_campo | 1 | 8002 | fecha_nacimiento fuera de rango (futura o edad mayor a 120); se deja nulo. |
| R07 | venta | cuarentena | 1 | 700006 | fecha posterior al corte 2026-11-29. |
| R08 | cliente | corregir | 1 | 8002 | afiliado_lealtad mapeado a false con la tabla de booleanos. |
| R08 | cliente | corregir | 1 | 8001 | afiliado_lealtad mapeado a true con la tabla de booleanos. |
| R08 | cliente | descartar | 1 | 8003 | afiliado_lealtad no es un booleano reconocido. |
| R08 | producto | corregir | 1 | 900002 | requiere_receta mapeado a false con la tabla de booleanos. |
| R09 | sucursal | corregir | 1 | 9901 | estado unificado con la tabla de equivalencias. |
| R09 | cliente | corregir | 1 | 8001 | genero unificado con la tabla de equivalencias. |
| R10 | detalle_venta | descartar | 1 | 600005 | venta_id vacío en campo obligatorio. |
| R11 | venta | ninguna | 1 | 700002 | Venta sin cliente identificado; se conserva con nulo. |
| R12 | venta | descartar | 1 | 700001 | Duplicado exacto; se conserva una fila. |
| R13 | cliente | descartar | 1 | 8002 | Duplicado lógico tras normalizar; se conserva una fila. |
| R14 | producto | cuarentena | 2 | 900004, 900004 | 2 filas con producto_id 900004 y datos incompatibles: todas a cuarentena. |
| R15 | producto | ninguna | 2 | 900001, 900002 | Mismo nombre, presentaciones distintas: productos válidos. |
| R16 | producto | reportar | 3 | 900001, 900002, 900005 | nombre con variantes sin equivalencia declarada: ['Analgesico Demo 500 mg', 'Analgésico Demo 500 mg']. No se unifican. |
| R17 | venta | cuarentena | 1 | 700003 | cliente_id 8003 existe en cliente, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 600004 | venta_id 700003 existe en venta, pero esa fila fue separada en la limpieza. |
| R17 | detalle_venta | cuarentena | 1 | 600007 | venta_id 799999 no existe en venta. |
| R18 | detalle_venta | descartar | 1 | 600009 | cantidad -2 contradice el esquema. |
| R18 | detalle_venta | descartar | 1 | 600006 | cantidad 0 contradice el esquema. |
| R19 | detalle_venta | descartar | 1 | 600008 | descuento 120.00 fuera del rango 0-100. |
| R20 | producto | descartar | 1 | 900006 | precio_venta 0.00 contradice el esquema. |
| R22 | producto | reportar | 1 | 900005 | Costo mayor que precio de venta; se conserva y se informa. |
| R24 | cliente | anular_campo | 1 | 8001 | correo con formato inválido; se deja nulo. |

## Entradas

| Archivo | Filas | SHA-256 |
| --- | ---: | --- |
| practica/sucursal.csv | 2 | `89017dcdae85deba…` |
| practica/cliente.csv | 4 | `06f2cb8f0a3f8089…` |
| practica/producto.csv | 7 | `be7a8a647bd28a86…` |
| practica/venta.csv | 8 | `5d9a3493329b5563…` |
| practica/detalle_venta.csv | 9 | `b86eb98b57bb2b3b…` |

Las corregidas están incluidas en conservadas; filas_entrada = conservadas + descartadas + cuarentena.
