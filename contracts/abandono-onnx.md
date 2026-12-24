# Contrato ONNX y metadatos: clasificación de abandono

**Issue:** #15 · `RBT-M3-03`  
**Productor:** `fase2/abandono/` en Python + `skl2onnx` (#19, integrado en pipeline de Bruce #22)  
**Consumidor:** `servers/marketing/` en TypeScript + `onnxruntime-node` (#10, activación real en #20)  
**Documentos relacionados:** [diseño metodológico](../docs/fase-2/diseno-clasificacion-abandono.md), [variables y etiqueta](../docs/fase-2/abandono-variables-y-etiqueta.md) y [contrato de Marketing](marketing.md).

---

## 1. Interoperabilidad y rutas de artefactos

Marketing carga los artefactos desde `MARKETING_MODELS_DIR` al arrancar el servidor (y al activar una nueva corrida en `#20`), **sin entrenar ni reajustar parámetros dentro de ninguna tool MCP**:

```text
models/abandono/
├── model.onnx     # Pipeline scikit-learn exportado con skl2onnx (zipmap=False)
└── metrics.json   # Contrato de versión, corte, métricas, umbral, tensores y orden de features
```

* **Validación de consistencia de corrida (#20/#22):** `run_id` y `fecha_corte` en `models/abandono/metrics.json` deben coincidir con los de `models/manifest.json` y `models/reglas/metrics.json` cuando proviene de una corrida real del pipeline (`es_fixture: false`).

---

## 2. Esquema obligatorio de `models/abandono/metrics.json`

Marketing (`#10` y `#20`) exige los siguientes campos para alimentar `riesgo_abandono`, `clientes_en_riesgo` y el recurso `marketing://modelos/abandono`:

| Campo | Tipo | Descripción |
| --- | --- | --- |
| `schema_version` | `string` | Versión del formato de metadatos (ej. `"1.0.0"`). |
| `version_modelo` | `string` | Versión del modelo/arquitectura entrenada (separada de `run_id`). |
| `run_id` | `string` | Identificador único de la corrida del pipeline de Bruce (`"fixture-dev-001"` en fixtures). |
| `fecha_corte` | `string` (`YYYY-MM-DD`) | Fecha de corte de referencia usada para el entrenamiento/evaluación o corte operativo vigente. |
| `horizonte_dias` | `integer` | Días futuros observados para la etiqueta (`60` por defecto). |
| `ventana_features_dias` | `integer` | Ventana retrospectiva de comportamiento (`90` por defecto). |
| `es_fixture` | `boolean` | `true` si corresponde a artefacto de prueba; `false` en corrida real. |
| `clasificador` | `string` | Nombre del estimador elegido (`"LogisticRegression"`, `"DecisionTreeClassifier"`, `"RandomForestClassifier"`). |
| `clase_positiva` | `integer` | Etiqueta de abandono (`1`). |
| `indice_probabilidad_positiva` | `integer` | Índice exacto en el tensor de probabilidades correspondiente a `clase_positiva`, obtenido en Python vía `list(clf.classes_).index(1)`. **TypeScript nunca asume `indice == 1` sin leer este campo.** |
| `umbral` | `number` | Umbral de decisión $\theta \in (0, 1)$ elegido por costo en validación (o configurado en vivo). |
| `metricas` | `object` | `{ precision, recall, f1, roc_auc, baseline_recencia_45d_f1, delta_f1_vs_baseline, advertencia_una_clase }` medidos en el corte de prueba. |
| `matriz_confusion` | `object` | `{ tn, fp, fn, tp }` en el corte de prueba al umbral seleccionado. |
| `costos` | `object` | `{ costo_contacto, perdida_abandono, tasa_rescate, costo_total_test, ahorro_vs_no_actuar }`. |
| `features` | `array<object>` | Lista **en el orden exacto** esperado por el tensor de entrada (`nombre`, `tipo`, `nulo_estrategia`, `media_train`, `std_train`, `direccion_riesgo`, `importancia_global`). |
| `onnx` | `object` | `{ input_name, input_dtype, input_shape, output_label_name, output_prob_name, features_order, zipmap }`. |

Ejemplo completo compatible: [abandono-metrics-ejemplo.json](../tests/fixtures/marketing/abandono-metrics-ejemplo.json). *(Nota de compatibilidad con `#2`: Marketing acepta `version_modelo` como campo oficial de `metrics.json` y expone dicho valor en las respuestas MCP).*

---

## 3. Tensores ONNX y frontera de preprocesamiento

> **Nota de validación en `#19`:** los nombres (`float_input`, `output_label`, `output_probability`) y formas exactas de los tensores se confirman automáticamente al ejecutar la conversión real de prueba con `skl2onnx` y `onnxruntime` en el issue **#19**.

### 3.1 Qué viaja dentro de `model.onnx` (Python / `skl2onnx`)
El artefacto `model.onnx` encapsula un `sklearn.pipeline.Pipeline` completo:
1. **`SimpleImputer(strategy="median")`** ajustado únicamente en entrenamiento (imputa valores `NaN` válidos si algún cliente tuviera un atributo nulo como `antiguedad_dias`).
2. **`StandardScaler()`** ajustado únicamente en entrenamiento (aplicado en modelos sensibles a escala como `LogisticRegression`; puede mantenerse en el pipeline común para uniformidad o solo en los que lo requieran).
3. **Clasificador** (`LogisticRegression`, `DecisionTreeClassifier` o `RandomForestClassifier`).
4. **Exportación sin `ZipMap`:** se exporta pasando `options={type(clf): {"zipmap": False}}` para que `output_probability` sea un tensor plano `float32` de forma `[N, 2]` directamente legible por `onnxruntime-node` en TypeScript.

### 3.2 Qué debe preparar TypeScript de forma idéntica antes de inferir

**Extensión compatible para artefactos nuevos.** Cuando `onnx.features_order` contiene
`segmento_kmeans`, se calcula antes de construir el tensor. `metrics.json` incluye
`segmentacion_features` con `variables`, `medianas`, `media`, `escala` y
`centros_escalados` en el orden aprendido en entrenamiento. Se estandariza RFM
con esos valores y se usa el índice del centro de menor distancia euclídea,
comenzando en 0. El tensor nuevo tiene 12 columnas. Los artefactos históricos de
11 columnas conservan el comportamiento descrito abajo. Marketing no reajusta
estos centros durante la inferencia.
Antes de invocar `session.run({ [input_name]: tensor })`, `servers/marketing/` debe ejecutar exactamente los mismos pasos que el extractor Python de `fase2/abandono/`:
1. **Consulta en Base de datos:** mediante su token de servicio `gerente` (`sub = "svc-marketing"`), obtiene para el `cliente_id` (o lote de clientes elegibles) las compras identificadas (`cliente_id IS NOT NULL`) con `fecha::date <= fecha_corte` y la fecha de registro de `vw_clientes_analisis` (sin leer `nombre` ni `correo`).
2. **Cálculo determinista al corte:** aplica las 11 fórmulas exactas de [abandono-variables-y-etiqueta.md](../docs/fase-2/abandono-variables-y-etiqueta.md):
   * `recencia_dias`, `frecuencia_90d`, `monto_90d`, `ticket_promedio_90d`, `tendencia_monto_90d`, `tendencia_frecuencia_90d`, `frecuencia_historica`, `antiguedad_dias`, `pct_uso_descuento_90d`, `categorias_distintas_90d`, `afiliado_lealtad`.
3. **Manejo de faltantes:** si `antiguedad_dias` es ausente (`fecha_registro IS NULL`), TypeScript coloca `Number.NaN` en el `Float32Array` para que el nodo `SimpleImputer` dentro de `model.onnx` aplique exactamente la mediana aprendida en entrenamiento (no reemplaza con `0` por su cuenta). Para métricas de actividad (`frecuencia_90d`, `monto_90d`, etc.), ausencia de compras en los últimos 90 días es `0.0`, igual que en Python.
4. **Construcción del tensor:** ordena los valores exactamente según `metrics.features` / `onnx.features_order` en un `ort.Tensor("float32", Float32Array, [1, 11])` (o `[N, 11]`).
5. **Lectura de probabilidad y decisión:**
   * Toma `prob = output_probability.data[row * numClasses + metrics.indice_probabilidad_positiva]`.
   * Decide `en_riesgo = prob >= metrics.umbral`.
   * Calcula la explicación individual sin jerga comparando el vector del cliente contra `media_train`, `std_train`, `direccion_riesgo` e `importancia_global` declarados en `metrics.features`.

### 3.3 Criterio de paridad Python–TypeScript (#19 y #20)
Sobre el conjunto de prueba de paridad (incluyendo al menos un vector completo y un vector con `NaN` válido en `antiguedad_dias`):
* Diferencia máxima permitida en probabilidad: $|\hat{p}_{\text{python}} - \hat{p}_{\text{ts}}| \le 10^{-5}$.
* Coincidencia en clasificación binaria (`en_riesgo`): **100 %**.

---

## 4. Vector ficticio completo e interpretación de negocio

Archivo JSON reproducible: [abandono-vector-ejemplo.json](../tests/fixtures/marketing/abandono-vector-ejemplo.json).

### Entrada sintética (`cliente_id = 9001`, corte `2026-09-30`, sin PII enviada al modelo)

| Posición | Variable | Valor crudo | Significado al corte |
| ---: | --- | ---: | --- |
| 0 | `recencia_dias` | `52.0` | Última compra hace 52 días |
| 1 | `frecuencia_90d` | `1.0` | 1 venta en `(2026-07-02, 2026-09-30]` |
| 2 | `monto_90d` | `78.5` | Q78.50 netos en los últimos 90 días |
| 3 | `ticket_promedio_90d` | `78.5` | Q78.50 promedio por venta |
| 4 | `tendencia_monto_90d` | `-0.9874` | Compró Q78.50 en el tramo previo `(-90d, -45d]` y Q0.00 en `(-45d, 0]` |
| 5 | `tendencia_frecuencia_90d` | `-1.0` | 0 ventas últimos 45 d vs. 1 venta en los 45 d previos |
| 6 | `frecuencia_historica` | `4.0` | 4 ventas acumuladas hasta `2026-09-30` |
| 7 | `antiguedad_dias` | `447.0` | Registrado 447 días antes del corte |
| 8 | `pct_uso_descuento_90d` | `0.0` | 0 % de líneas con descuento en 90 d |
| 9 | `categorias_distintas_90d` | `1.0` | 1 categoría comprada en 90 d |
| 10 | `afiliado_lealtad` | `1.0` | Pertenece al programa de lealtad |

* **Tensor de entrada (`float_input`, `float32`, `[1, 11]`):**
  `[52.0, 1.0, 78.5, 78.5, -0.9874, -1.0, 4.0, 447.0, 0.0, 1.0, 1.0]`
* **Salida ONNX esperada (ficticia):**
  * `output_label`: `[1]`
  * `output_probability` (índice positivo `1`): `[0.22, 0.78]` → `probabilidad_abandono = 0.78`
  * Comparación contra `umbral = 0.42`: `0.78 >= 0.42` → **`en_riesgo = true`**
* **Interpretación devuelta por `riesgo_abandono` (sin jerga técnica):**
  > *"Cliente con probabilidad estimada de abandono del 78.0 % (supera el umbral operativo de 42.0 %). Factores principales observables al corte: lleva 52 días sin comprar (por encima del promedio de 22 días), su actividad cayó de 1 compra en los 45 días previos a 0 en los últimos 45 días, y registra solo 1 compra en el trimestre."*
