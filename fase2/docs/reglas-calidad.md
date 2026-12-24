# Reglas de calidad y limpieza

Documento del issue **#16 (`RBT-M3-01`)**. Define qué revisa el módulo `fase2/limpieza/` (#22), qué hace con cada anomalía y qué evidencia deja. Las columnas y tipos están en [diccionario-datos.md](diccionario-datos.md).

## 1. Principios

1. **Los archivos originales no se modifican.** Los datos procesados y el reporte se escriben en la carpeta de la corrida.
2. **Lectura controlada:** todo se lee como texto y se convierte por columna. Así un ID no se convierte en flotante (`15` → `15.0`) y los precios no pierden decimales.
3. **No inventar datos.** Una fecha ambigua o imposible no se “adivina”: se deja nula y se registra para revisión. Si se imputa, el reporte dice por qué.
4. **Cada fila termina en un único destino:** `conservada` (sin cambios o corregida), `descartada` o `cuarentena` (requiere revisión). Así se cumple `filas_entrada = conservadas + descartadas + cuarentena` y una fila corregida nunca se cuenta también como descartada.
5. **Atípico válido no es error.** Un valor poco frecuente que respeta el esquema se reporta y se conserva.
6. **Idempotencia:** aplicar la limpieza a una salida ya limpia no produce cambios ni descartes.
7. **Privacidad:** el reporte identifica filas por su llave (`cliente_id`, `venta_id`, …) y nunca copia nombres ni correos.

## 2. Acciones posibles

| Acción | Significado |
| --- | --- |
| `rechazar_tabla` | El archivo no cumple el esquema; no se procesa y la etapa falla de forma visible. |
| `corregir` | Se normaliza el valor y la fila se conserva. Se cuenta en `corregidas`. |
| `anular_campo` | El valor de un campo opcional se deja nulo y la fila se conserva. Se registra para revisión. |
| `descartar` | La fila contradice el esquema y no se puede usar. Se cuenta en `descartadas` con su motivo. |
| `cuarentena` | La fila puede ser válida, pero no hay criterio para decidir. Se separa a `cuarentena/` y se reporta. |
| `reportar` | La fila se conserva sin cambios y se deja constancia (atípico válido o discrepancia). |

## 3. Matriz de reglas

| ID | Tabla · campo | Tipo de anomalía | Acción | Entrada de prueba | Resultado esperado | Motivo | Evidencia requerida |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `R01` | Todas · encabezado | Columna faltante, extra o renombrada | `rechazar_tabla` | `venta.csv` sin `total` | Etapa falla con `ESQUEMA_INVALIDO` | No se puede cargar sin la columna obligatoria. | Columnas esperadas y recibidas en el log de la etapa |
| `R02` | Todas · IDs | Tipo de llave | `corregir` / `descartar` | `"15"`, `" 15 "`, `"15.0"`, `"15.5"`, `"abc"` | `15`, `15`, `15`; `15.5` y `abc` se descartan | Solo se acepta un entero exacto. | Llave original y convertida; motivo del descarte |
| `R03` | Todas · texto | Espacios y mayúsculas | `corregir` | `"  Zona   10 "` | `"Zona 10"` | Representación uniforme sin cambiar el significado. | Conteo de valores normalizados por columna |
| `R04` | Fechas | Formato conocido | `corregir` | `2026-03-05`, `05/03/2026` (formato `dd/mm/aaaa` configurado) | `2026-03-05` | Los formatos aceptados se declaran en la configuración. | Formato detectado y valor convertido |
| `R05` | Fechas | Fecha imposible | Obligatoria: `cuarentena`. Opcional: `anular_campo` | `2026-02-30` | `venta`: a cuarentena. `cliente.fecha_nacimiento`: nulo | No existe la fecha correcta para deducir. | Llave, campo y valor original en cuarentena |
| `R06` | Fechas | Fecha ambigua | Igual que `R05` | `03-04-26` sin formato configurado | Revisión, sin conversión | Admite más de una interpretación. | Llave, valor original e interpretaciones posibles |
| `R07` | `venta.fecha`, `cliente.fecha_nacimiento` | Fecha fuera de rango | `cuarentena` / `anular_campo` | Venta posterior a la fecha de corte o antes de la apertura de la sucursal; nacimiento futuro o edad > 120 | Revisión | Contradice la línea de tiempo del negocio. | Llave, fecha y límite que incumple |
| `R08` | Booleanos | Representación | `corregir` / `descartar` | `Sí`, `si`, `1`, `true`, `No`, `0`, `quizá` | `true`, `true`, `true`, `true`, `false`, `false`; `quizá` se descarta si es obligatorio | Valores conocidos se mapean con una tabla explícita. | Tabla de mapeo aplicada y valores no reconocidos |
| `R09` | Dimensiones (`genero`, `categoria`, `region`, `estado`) | Variantes de un mismo valor | `corregir` | `F`, `fem`, `Femenino` | `femenino` | Tabla de equivalencias versionada. Un valor desconocido se reporta, no se fuerza. | Versión de la tabla de equivalencias y valores desconocidos |
| `R10` | Obligatorias | Nulo en campo requerido | `descartar` | `detalle_venta.venta_id` vacío | Descartada: “detalle no vinculable” | No se puede vincular a una venta. | Llave de la fila y campo nulo |
| `R11` | `venta.cliente_id` | Nulo permitido | Ninguna | `cliente_id` vacío | Conservada con nulo | Venta sin cliente identificado: el esquema lo admite. | Conteo de ventas sin cliente conservadas |
| `R12` | Todas | Duplicado exacto | `descartar` copias | Dos filas idénticas en todas las columnas | Se conserva una; la otra se cuenta como duplicada | Información repetida. | Llave y número de copias eliminadas |
| `R13` | Todas | Duplicado lógico | `descartar` copias | Misma fila que solo difiere en espacios, mayúsculas o formato de fecha | Se conserva una después de normalizar | Es el mismo registro con distinta representación. | Llaves agrupadas y normalización que las igualó |

| `R14` | Todas · PK | Conflicto de llave | `cuarentena` todas las versiones | `producto_id = 7` en dos filas con `precio_venta` distinto | Ambas a cuarentena como conflicto | No hay criterio para elegir cuál es correcta. | Todas las versiones con la misma llave en cuarentena |
| `R15` | `producto` | Mismo nombre, otra presentación | Ninguna | `Acetaminofén 500 mg` tabletas y jarabe | Ambas conservadas | Son productos distintos válidos. | Pares nombre-presentación conservados |
| `R16` | `producto.nombre`, `producto.laboratorio` | Nombre inconsistente | `corregir` / `reportar` | `Acetaminofen` y `Acetaminofén` | Solo se unifican si están en la tabla de equivalencias; una coincidencia por similitud se reporta como ambigua | No se deduce una equivalencia solo por parecido. | Pares unificados y pares ambiguos reportados |
| `R17` | `detalle_venta` → `venta`, `producto`; `venta` → `sucursal`, `cliente` | Referencia rota | `cuarentena` | `detalle.venta_id = 999` inexistente | A cuarentena como huérfano | La relación no se puede verificar con las entradas disponibles. | Llave huérfana y tabla de referencia |
| `R18` | `detalle_venta.cantidad` | Valor imposible | `descartar` | `0`, `-2` | Descartada | El esquema exige cantidad positiva. | Llave y valor imposible |
| `R19` | `detalle_venta.descuento` | Fuera de rango | `descartar` | `-5`, `120` | Descartada | El descuento es un porcentaje entre 0 y 100. | Llave y valor fuera de rango |
| `R20` | Precios, costos y totales | Valor fuera de rango | `descartar` | `precio_venta = 0`, `precio_unitario = 0`, costo negativo | Descartada | Los precios deben ser positivos y los costos y totales no negativos. | Llave, campo y valor |
| `R21` | `detalle_venta.cantidad`, precios | Atípico estadístico | `reportar` | Cantidad 40 cuando la mediana es 1 | Conservada y listada para revisión | Puede ser una compra real. Sin evidencia no se elimina ni se imputa. Revisar antes del análisis. | Llave, valor y percentil que lo marca |
| `R22` | `producto` | Costo mayor que precio | `reportar` | `costo = 30`, `precio_venta = 25` | Conservada y listada | Puede ser una promoción o un error; se informa al dueño del análisis. | Llave, costo y precio |
| `R23` | `venta.total` | Total distinto de la suma del detalle | `reportar` | Total `100.00` y detalle neto `95.00` | Conservada, diferencia registrada | La regla de redondeo y descuentos no está confirmada; no se corrige. | Llave, total y suma del detalle |
| `R24` | `cliente.correo` | Formato inválido | `anular_campo` | `correo-sin-arroba` | Nulo; solo se registra el `cliente_id` | Dato opcional. El valor no se copia al reporte. | Solo `cliente_id`; nunca el correo |
| `R25` | Todas | Entrada ya limpia | Ninguna | Salida de una corrida anterior | Mismo contenido, 0 correcciones y 0 descartes | Idempotencia. | Hash de entrada y salida; 0 cambios |

En ventas con IDs distintos, el mismo cliente identificado, sucursal, minuto y total generan una alerta R13 para revisar los detalles. Se conservan ambas ventas hasta confirmar si son duplicadas.

Las reglas `R17` y `R23` se evalúan solo cuando están disponibles las dos tablas relacionadas. Si falta una, se reporta `no_evaluada` en lugar de declarar éxito.

## 4. Casos de prueba

[`muestras/casos-limpieza.csv`](muestras/casos-limpieza.csv) lista una entrada mínima y el resultado esperado para cada regla. #22 convierte cada fila en una prueba de `pytest`.
