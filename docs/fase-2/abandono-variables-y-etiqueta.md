# Abandono de clientes: unidad, etiqueta temporal y variables al corte

**Issue:** #15 · `RBT-M3-03` (Parte 1: definición de etiqueta, fronteras temporales y variables sin fuga)  
**Responsable:** Diego (`DiegoUConstanza`)  
**Fuentes de esquema y acuerdos:** `PR2.pdf` (Módulo 11, págs. 22–23), `farmacia/01_esquema.sql`, [contrato de Farmacia](../../contracts/farmacia.md), [contrato de Marketing](../../contracts/marketing.md) y [diseño de quiebres/pronóstico](diseno-quiebres-y-pronostico.md).

---

## 1. Unidad de análisis y criterios de elegibilidad

La unidad de observación del modelo es el par **`(cliente_id, fecha_corte)`**: un cliente identificado evaluado en una fecha de corte $t_c$.

### 1.1 Exclusión de ventas anónimas
En `farmacia.venta`, la columna `cliente_id` admite `NULL` para compras mostrador sin identificar.
* **Regla:** toda transacción con `cliente_id IS NULL` se **excluye** del cálculo de variables individuales y de la etiqueta de abandono, pues no permite seguir la recompra de una persona concreta.
* El pipeline (`fase2/abandono/`) registra en su reporte el conteo de ventas anónimas excluidas en el período evaluado, sin mezclarlas con clientes identificados.

### 1.2 Elegibilidad de clientes en un corte $t_c$
Un registro `cliente_id` entra en el conjunto evaluable de un corte $t_c$ si y solo si cumple las dos condiciones siguientes:
1. **Existencia al corte:** `cliente.fecha_registro <= t_c`.
2. **Historial mínimo previo:** registra al menos **una compra identificada** en $[T_{\min}, t_c]$ (`venta.fecha::date <= t_c`).

> **Justificación:** El problema modela el cese de compra (recompra en 60 días vs. abandono) y se compara contra la línea base de recencia (`> 45` días sin comprar). Un cliente registrado que nunca ha comprado carece de fecha de última compra real (`recencia_dias` indefinida). Estos casos se contabilizan aparte en el reporte de cobertura y no se imputan silenciosamente como falsos abandonos.

---

## 2. Etiqueta temporal, horizonte y fronteras

### 2.1 Convención de fecha/hora
Alineado con el diseño de quiebres y pronóstico (`#17`), la columna `venta.fecha` (`timestamp` sin zona horaria) se interpreta en hora local **`America/Guatemala`**. Para un corte calendario $t_c$ (`YYYY-MM-DD`):
* **Pasado y presente al corte (variables):** `venta.fecha::date <= t_c` (incluye todo el día de $t_c$ hasta las `23:59:59.999999`).
* **Futuro posterior al corte (solo etiqueta):** `venta.fecha::date > t_c` y `venta.fecha::date <= t_c + horizonte_dias`.

### 2.2 Definición formal de la etiqueta (`abandono`)
Con horizonte configurable $H = 60$ días (`horizonte_dias = 60` por defecto):

$$\text{etiqueta}(i, t_c) = \begin{cases} 1 \text{ (abandono)} & \text{si el cliente } i \text{ tiene } 0 \text{ compras identificadas en } (t_c,\, t_c + H] \\ 0 \text{ (activo / retiene)} & \text{si el cliente } i \text{ tiene } \ge 1 \text{ compra identificada en } (t_c,\, t_c + H] \end{cases}$$

### 2.3 Fronteras temporales y descarte de cortes incompletos
Sea $T_{\max}$ la última fecha calendario con cobertura completa confirmada en `farmacia.venta` (después de validar la extracción/limpieza).
* **Condición de observabilidad completa:** un corte $t_c$ solo tiene etiqueta conocida si se observaron los $H$ días completos posteriores:
  $$t_c + H \le T_{\max}$$
* **Descarte obligatorio:** todo corte candidato con $t_c + H > T_{\max}$ tiene etiqueta censurada/desconocida y **se descarta automáticamente** de entrenamiento, validación y prueba. Nunca se asume `abandono = 1` por falta de datos posteriores a $T_{\max}$.
* **Ventana retrospectiva inicial:** para evitar truncar la ventana de 90 días al inicio del extracto, los cortes de entrenamiento cumplen $t_c \ge T_{\min} + W_{\text{feat}}$ (con $W_{\text{feat}} = 90$ días por defecto).
* **Uso en producción (Marketing `#10`/`#20`):** cuando Marketing predice sobre el corte operativo vigente $t_{\text{prod}}$ (donde aún no han transcurrido $H$ días futuros), no existe etiqueta; únicamente se evalúan las variables $\le t_{\text{prod}}$ y el modelo ONNX estima $\hat{p}(\text{abandono}=1)$.

```text
|<-------- Ventana variables (<= t_c) -------->|<-- Ventana etiqueta (t_c, t_c + 60d] -->|
|  ... historial ...  [ t_c - 90d  ...  t_c ]  |   (solo define y = 0 o 1; prohibido   |
                                                    entrar en X)
                                                ^ requiere (t_c + 60d <= T_max)
```

---

## 3. Tablas de Farmacia relevantes

El cálculo utiliza únicamente el esquema `farmacia` (`01_esquema.sql`):

| Tabla | Columnas usadas | Rol en el dataset y precaución |
| --- | --- | --- |
| `venta` | `venta_id`, `fecha`, `sucursal_id`, `cliente_id`, `total` | Filtra `cliente_id IS NOT NULL` y particiona por fecha respecto a $t_c$. |
| `detalle_venta` | `detalle_id`, `venta_id`, `producto_id`, `cantidad`, `precio_unitario`, `descuento` | Fuente para monto neto por línea (`cantidad * precio_unitario * (1 - descuento/100)`) y uso de descuento, evitando duplicar `venta.total`. |
| `producto` | `producto_id`, `categoria`, `principio_activo` | Dimensión de categoría preferida y diversidad de categorías compradas. |
| `sucursal` | `sucursal_id`, `nombre`, `region` | Determina sucursal habitual al corte sin usar campos futuros. |
| `cliente` | `cliente_id`, `afiliado_lealtad`, `fecha_registro` | `afiliado_lealtad` y `fecha_registro` al corte. **`nombre`, `correo`, `fecha_nacimiento` y `municipio` no entran al vector del modelo.** |
| `promocion` | `promocion_id`, `producto_id`, `categoria`, `sucursal_id`, `fecha_inicio`, `fecha_fin`, `descuento_pct` | Referencia comercial complementaria. Por falta de marca de publicación histórica señalada en `#17`, el indicador principal de promociones al corte se toma del `detalle_venta.descuento > 0` efectivamente observado en las compras $\le t_c$. |

---

## 4. Variables permitidas al corte ($\le t_c$) y vector base

Todas las variables se calculan con ventana retrospectiva estándar $W_{\text{feat}} = 90$ días: $(t_c - 90\text{ días}, t_c]$, más acumulados históricos hasta $t_c$.

### 4.1 Conjunto numérico base (11 variables para el contrato ONNX)

| # | Nombre exacto | Tipo | Definición matemática al corte $t_c$ | Manejo de ausencia / borde |
| ---: | --- | --- | --- | --- |
| 1 | `recencia_dias` | `float32` | Días calendario entre la última compra $\le t_c$ y $t_c$: `(t_c - MAX(fecha)::date)`. | Siempre definido ($\ge 0$) para clientes elegibles con compra previa. |
| 2 | `frecuencia_90d` | `float32` | `COUNT(DISTINCT venta_id)` del cliente en `(t_c - 90d, t_c]`. | `0.0` si no compró en los últimos 90 días. |
| 3 | `monto_90d` | `float32` | `SUM(cantidad * precio_unitario * (1 - descuento/100))` en `(t_c - 90d, t_c]`. | `0.0` si `frecuencia_90d == 0`. |
| 4 | `ticket_promedio_90d` | `float32` | `monto_90d / frecuencia_90d` si `frecuencia_90d > 0`. | `0.0` cuando `frecuencia_90d == 0` (acompañado por `frecuencia_90d == 0` en el vector). |
| 5 | `tendencia_monto_90d` | `float32` | `(monto_ult_45d - monto_prev_45d) / (monto_prev_45d + 1.0)` donde `ult_45d = (t_c - 45d, t_c]` y `prev_45d = (t_c - 90d, t_c - 45d]`. | Suavizado `+ 1.0` evita división por cero y es idéntico en Python y TS. |
| 6 | `tendencia_frecuencia_90d` | `float32` | `freq_ult_45d - freq_prev_45d` (ventas distintas). | `0.0` si no hay compras en ninguna de las dos mitades. |
| 7 | `frecuencia_historica` | `float32` | `COUNT(DISTINCT venta_id)` del cliente desde el inicio de datos hasta $t_c$. | Siempre $\ge 1.0$ para clientes elegibles. |
| 8 | `antiguedad_dias` | `float32` | Días desde `cliente.fecha_registro` hasta $t_c$: `MAX(0, t_c - fecha_registro)`. | Si `fecha_registro` faltara tras limpieza, imputar con mediana del fold de entrenamiento. |
| 9 | `pct_uso_descuento_90d` | `float32` | Proporción de líneas de detalle en `(t_c - 90d, t_c]` con `descuento > 0` (`lineas_desc / total_lineas_90d`). | `0.0` si `total_lineas_90d == 0`. |
| 10 | `categorias_distintas_90d` | `float32` | `COUNT(DISTINCT producto.categoria)` compradas en `(t_c - 90d, t_c]`. | `0.0` si `frecuencia_90d == 0`. |
| 11 | `afiliado_lealtad` | `float32` | `1.0` si `cliente.afiliado_lealtad = true`, sino `0.0`. | `0.0` si nulo (tras validación). |

### 4.2 Variables complementarias permitidas al corte y regla anti-fuga de K-means
Si en `#19` se evalúa ampliar el conjunto con atributos categóricos o de segmentación disponibles en $t_c$:
* **`categoria_preferida` y `sucursal_habitual`:** se determinan contando únicamente ventas en $[T_{\min}, t_c]$ (desempate determinista por compra más reciente $\le t_c$ y menor ID) y su codificador (`OneHotEncoder(handle_unknown="ignore")`) se ajusta exclusivamente sobre entrenamiento.
* **Segmento de K-means (regla estricta anti-fuga):**
  * Si el segmento de K-means se utiliza como variable predictora, el algoritmo de clustering debe ajustarse y asignar el segmento usando **únicamente variables RFM calculadas con ventas $\le t_c$ del conjunto de entrenamiento**.
  * **Prohibido:** unir al dataset de entrenamiento/prueba la tabla de segmentos calculada por Marketing con ventas posteriores a $t_c$, ya que los centroides y asignaciones incorporarían comportamiento futuro dentro de $(t_c, t_c + 60]$ (fuga de información).
  * **Implementación actual:** se ajusta K-means con RFM del entrenamiento y se agrega `segmento_kmeans` al vector del clasificador. Los centros, la escala y las medianas se exportan en `metrics.json`. Validación, prueba y Marketing asignan el centro más cercano sin reajustar. El identificador comienza en 0 y ordena los centros por gasto descendente, frecuencia descendente y recencia ascendente. La segmentación interactiva de Marketing puede usar otros grupos y se mantiene separada.
  * Los artefactos históricos de 11 variables siguen siendo compatibles. Los nuevos declaran 12 en `onnx.features_order` y requieren `segmentacion_features`.

---

## 5. Separación de PII y prueba invariante contra fuga de datos

### 5.1 Separación de identificadores y datos personales (PII)
* `cliente_id` se mantiene únicamente como llave índice en el dataframe de trabajo y en la respuesta de Marketing; **nunca** entra en la matriz de características `X`.
* `cliente.nombre` y `cliente.correo` se omiten desde la consulta de extracción (conforme a `farmacia.vw_clientes_analisis` definida en [farmacia.md](../../contracts/farmacia.md)).

### 5.2 Por qué cada variable es observable al corte y por qué el futuro solo define la etiqueta
Cada una de las 11 variables depende únicamente de registros con `venta.fecha::date <= t_c` y `cliente.fecha_registro <= t_c`:
* Si un cliente realiza una compra en $t_c + 10$ días, esa compra pertenece a $(t_c, t_c + 60]$: altera únicamente la etiqueta `abandono` (de `1` a `0`), pero **ninguna** consulta de variables puede verla al corte $t_c$.
* **Invariante verificable en pruebas (`#19`):** al tomar una copia de prueba de la base, insertar o modificar una transacción con `fecha > t_c` para un cliente dado **debe producir exactamente el mismo vector de features $X(t_c)$** (diferencia numérica `0.0` en todas las columnas) y cambiar únicamente el valor esperado de $y(t_c)$.
