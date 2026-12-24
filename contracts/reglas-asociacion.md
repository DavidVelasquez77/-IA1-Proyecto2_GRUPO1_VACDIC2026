# Diseño metodológico y contrato: reglas de asociación (`fase2/reglas/`)

**Issue:** #14 · `RBT-M3-02` *(Diseño metodológico, esquema JSON, protocolo de evaluación y fixtures; la implementación ejecutable y exportación real corresponden a `#18` `RBT-M4-02`)*  
**Productor:** `fase2/reglas/` en Python (`mlxtend` / `pandas`, orquestado en el pipeline de Bruce `#16`/`#21`/`#22`)  
**Consumidor:** `servers/marketing/` en TypeScript (`#10` y `#20`, herramienta `productos_relacionados` y recurso `marketing://reglas-asociacion`)  
**Fuentes revisadas:** `PR2.pdf` (Módulo 12, pág. 23; alcance y rúbrica `3.5`, `9.3`, `9.6`), [contracts/marketing.md](marketing.md), [contracts/farmacia.md](farmacia.md), [contracts/pipeline.md](pipeline.md), [contracts/abandono-onnx.md](abandono-onnx.md), [diseno-clasificacion-abandono.md](../docs/fase-2/diseno-clasificacion-abandono.md) y [diseno-quiebres-y-pronostico.md](../docs/fase-2/diseno-quiebres-y-pronostico.md).

---

## 1. Construcción de canastas, granularidad y registros inválidos

### 1.1 Definición de transacción (canasta) y fuentes SQL
Cada transacción **`venta_id`** registrada en `farmacia.venta` conforma una **canasta** $B_v$ integrada por el conjunto de `producto_id` distintos presentes en `farmacia.detalle_venta` unidos por llave primaria contra `farmacia.venta` y `farmacia.producto`:

```sql
farmacia.venta (venta_id PK, fecha, sucursal_id, cliente_id)
  JOIN farmacia.detalle_venta (venta_id FK, producto_id FK, cantidad, precio_unitario, descuento)
  JOIN farmacia.producto (producto_id PK, nombre, principio_activo, presentacion, precio_venta, costo, requiere_receta)
```

* **Fecha de la canasta:** se toma exclusivamente desde `venta.fecha` interpretada en hora local **`America/Guatemala`** (alineado con `#15` y `#17`), derivando la fecha calendario `venta.fecha::date` para asignar cada canasta al corte temporal.
* **Ventas anónimas (`cliente_id IS NULL`):** **se incluyen** en la construcción de canastas porque representan co-compra real en punto de venta (a diferencia de la segmentación o abandono por cliente, aquí la unidad es el ticket `venta_id`, no el `cliente_id`). El reporte de `#18` documentará el conteo de canastas identificadas vs. anónimas.

### 1.2 Granularidad oficial (`producto_id`) y justificación
La unidad de ítem en toda canasta, regla y recomendación es **`producto_id`** (y no `principio_activo` ni `categoria`):

1. **Preserva presentación, precio y margen:** dos presentaciones o marcas con distinto `producto_id` (por ejemplo, tabletas x 10 vs. jarabe o marca vs. genérico) tienen precios, costos (`producto.costo`) y márgenes distintos necesarios para justificar combos y acomodos en anaquel.
2. **Permite validar reglas de negocio en tiempo real:** `Marketing` (`productos_relacionados`) consulta `farmacia.vw_inventario_vigente` por `producto_id` para conocer la bandera exacta **`requiere_receta`** y las **`existencias`** vigentes; agregar por `principio_activo` o `categoria` mezclaría productos de venta libre con productos con receta y ocultaría quiebres de stock específicos.
3. **Conservación de ítems distintos:** dos presentaciones con `producto_id` diferentes permanecen como ítems independientes dentro de la matriz transaccional.

### 1.3 Deduplicación intra-canasta
Si un mismo `producto_id` aparece en múltiples líneas dentro del mismo `venta_id` (por ejemplo, promociones 2x1 o captura repetida en caja), **se colapsa a presencia binaria (`True`, una sola vez por `venta_id`)** al construir la matriz booleana one-hot requerida por `mlxtend` (`TransactionEncoder` / matriz booleana para `fpgrowth`). Las cantidades (`cantidad`) solo se conservan como dato agregado auxiliar para desempatar la línea base de más vendidos.

### 1.4 Registros inválidos, exclusiones y canastas de un solo producto (`|B| = 1`)
Todo registro excluido en la preparación de canastas se contabiliza explícitamente en el reporte de `#18` y en `models/reglas/metrics.json`:

| Condición observada | Tratamiento en `#18` | Registro en reporte / `metrics.json` |
| --- | --- | --- |
| `venta_id IS NULL`, `producto_id IS NULL`, `venta.fecha IS NULL` o `producto_id` huérfano sin fila en `farmacia.producto` | Excluida de la canasta | Contabilizada en `registros_invalidos_excluidos` |
| Línea en `detalle_venta` con `cantidad <= 0` o `precio_unitario < 0` | Línea excluida antes de formar el conjunto de la canasta | Contabilizada en `lineas_invalidas_excluidas` |
| Canasta sin ítems válidos tras filtrar (`|B| = 0`) | Canasta descartada | Contabilizada en `canastas_vacias_excluidas` |
| **Canasta de un solo producto (`|B| = 1`) en entrenamiento** | **Se conserva** en $N_{\text{train}}$ para que `soporte = count(A ∪ B) / N_train` refleje la frecuencia real sobre todas las ventas válidas y para el conteo de más vendidos | Contabilizada en `canastas_un_item_train` dentro de `canastas_train` |
| **Canasta de un solo producto (`|B| = 1`) en prueba** | **No es consulta evaluable (`canastas_insuficientes_un_item`)**, pues carece de un segundo producto co-comprado $B \setminus \{q\}$; se excluye del denominador de `acierto@5` | Reportada explícitamente en `canastas_insuficientes_un_item_prueba` |

---

## 2. Separación temporal sin fuga y parámetros de minería (`FP-Growth`)

### 2.1 Corte temporal estricto (prohibido el split aleatorio)
Está prohibido usar `train_test_split` aleatorio o validación cruzada aleatoria sobre `venta_id`. Todas las transacciones válidas se ordenan cronológicamente por `venta.fecha::date` en hora local `America/Guatemala`:

* **Entrenamiento de evaluación:** ventas anteriores a las últimas $W$ semanas que terminan en `fecha_corte`. Se minan reglas y se calcula la línea base solo con este tramo. Los mínimos se fijan antes de evaluar o mediante un subcorte interno.
* **Prueba:** desde `fecha_corte - 7W + 1` días hasta `fecha_corte`, ambos incluidos. `semanas_evaluacion` vale 4 por defecto. El periodo retenido está disponible incluso si el tutor entrega datos solo hasta el corte.
* **Publicación:** después de evaluar, se vuelven a minar las reglas con todas las ventas que cumplen `venta.fecha::date <= fecha_corte`. Las métricas informadas corresponden al modelo anterior al periodo de prueba.
* **Invariante anti-fuga verificable en `#18`:** modificar, agregar o eliminar canastas con `venta.fecha::date > fecha_corte` no altera las reglas publicadas, las reglas de evaluación ni el ranking de la línea base.

### 2.2 Algoritmo, parámetros configurables y orden determinista
* **Algoritmo por defecto:** **`fpgrowth`** de `mlxtend` (compatible con `apriori` mediante parámetro `algoritmo` cuando se compare equivalencia).
* **Parámetros configurables (YAML/CLI, nunca fijos en código):**
  * `min_support` (ej. `0.01`–`0.03` calibrado en entrenamiento según densidad de la base).
  * `min_confidence` (ej. `0.20`–`0.30`).
  * `min_lift`: piso estricto **`> 1.0`**. Toda regla con **`lift <= 1.0` se descarta obligatoriamente** (asociación neutra o negativa frente a independencia).
  * `max_len` (opcional, por ejemplo `3` para controlar explosión combinatoria de conjuntos frecuentes).
  * `top_n` (`5` por defecto para evaluación top-5).
* **Criterio de calibración:** se ajustan `min_support` y `min_confidence` únicamente sobre entrenamiento/validación interna buscando equilibrio entre cobertura (`cobertura_reglas`) y fuerza de asociación (`lift > 1.0`), justificando la selección por número de reglas útiles sin sobre-filtrar canastas frecuentes ni inundar con ruido de soporte mínimo. En `#18` y en vivo sobre la base del tutor se reportan siempre las métricas reales medidas, aunque sean modestas.
* **Orden determinista fijo (alineado 100 % con [contracts/marketing.md](marketing.md)):**
  1. `lift` descendente (`lift DESC`)
  2. `confianza` descendente (`confianza DESC`)
  3. `soporte` descendente (`soporte DESC`)
  4. `consecuente_id` ascendente (`consecuente_id ASC`)
  5. En reglas con múltiples antecedentes: `len(antecedentes)` ascendente y tupla ordenada de `antecedentes` ascendente (`antecedentes ASC`).

---

## 3. Protocolo reproducible de evaluación `acierto@5` y línea base

### 3.1 Generación determinista de consultas sobre canastas de prueba
Para cada canasta retenida $B$ de prueba con **`|B| >= 2`** (ordenadas por `venta_id` ascendente) y para cada ítem $q \in B$ (en orden ascendente de `producto_id`), se genera exactamente una consulta `(venta_id, q)` cuyo conjunto esperado es $T = B \setminus \{q\}$. Tanto el recomendador basado en reglas como la línea base se evalúan sobre exactamente el mismo conjunto de consultas $Q$.

### 3.2 Recomendación top-5, definición de acierto y métricas
Dado el ítem consultado $q$:
1. Se filtran las reglas exportadas que cumplen `tipo_regla == "simple"`, `antecedentes == [q]` y `lift > 1.0`.
2. Se ordenan según el orden determinista fijo (§2.2).
3. Se descarta $q$ y se deduplican `consecuentes[0]` conservando la primera regla por orden prioritario hasta obtener un máximo de `top_k = 5` productos recomendados ($R_5(q)$).
4. **Definición de acierto (`hit`):**
   $$\text{hit}(B, q) = \begin{cases} 1 & \text{si } R_5(q) \cap (B \setminus \{q\}) \neq \emptyset \\ 0 & \text{en caso contrario} \end{cases}$$
   *(Si $q$ no tiene reglas aplicables, $R_5(q) = \emptyset$ y cuenta como **`hit = 0`** en el promedio global.)*

Métricas obligatorias en `models/reglas/metrics.json`:
* `total_consultas_evaluadas`: $|Q| = \sum_{|B| \ge 2} |B|$
* `consultas_con_candidatos_reglas` y `consultas_sin_candidatos_reglas`
* `cobertura_reglas`: `consultas_con_candidatos_reglas / total_consultas_evaluadas`
* `acierto_reglas` (`acierto_top_5_global`): promedio de `hit` sobre **todas** las consultas $Q$ (incluyendo las sin candidatos como `0`)
* `acierto_top_5_sobre_cubiertas`: promedio diagnóstico únicamente sobre consultas con al menos 1 regla candidata
* `acierto_baseline_mas_vendidos`: promedio de `hit` de la línea base sobre las **mismas** consultas $Q$
* `mejora_relativa_pct`:
  $$\text{mejora\_relativa\_pct} = \frac{\text{acierto\_reglas} - \text{acierto\_baseline}}{\text{acierto\_baseline}} \times 100$$
  *(Referencia `PR2.pdf` §9.3 / §9.4: **Suficiente** si supera al baseline; **Excelente** si `acierto_reglas >= acierto_baseline * 1.20`, es decir `mejora_relativa_pct >= 20.0`.)*

### 3.3 Línea base determinista de más vendidos
Calculada exclusivamente sobre las transacciones válidas de **entrenamiento de evaluación**, anteriores al inicio del periodo retenido, ordenando cada `producto_id` por:
1. `COUNT(DISTINCT venta_id)` descendente (frecuencia de presencia en canastas).
2. Desempate 1: `SUM(cantidad)` (`unidades_vendidas`) descendente.
3. Desempate 2: `producto_id` ascendente.

Para cualquier consulta $q$, la línea base recomienda los primeros `5` productos de ese ranking excluyendo $q$.

### 3.4 Simetría de filtros offline vs. producción (`Marketing`)
* **Evaluación histórica offline (`#14` / `#18`):** se mide co-compra observada aplicando exactamente el mismo criterio de elegibilidad tanto a reglas como a la línea base (sin aplicar asimétricamente un filtro distinto al baseline). Si en un escenario experimental se filtrara disponibilidad/receta, el mismo filtro debe aplicarse a ambos sistemas.
* **Producción en `Marketing` (`productos_relacionados`):** el paquete exportado `models/reglas/reglas.json` conserva la evidencia estadística histórica completa sin eliminar permanentemente productos por rol o quiebre puntual; en tiempo real, `Marketing` consulta **`farmacia.vw_inventario_vigente`** y:
  * Para **`cliente`**: excluye estrictamente cualquier candidato con **`requiere_receta == true`** o **`existencias <= 0`** (o disponibilidad no confirmada) **antes** de recortar la lista a `n`.
  * Para **`farmaceutico` / `gerente`**: puede listar candidatos señalando `requiere_receta` y `disponible`, advirtiendo explícitamente que la recomendación comercial **no sustituye** a la tarjeta de Medicina.

### 3.5 Ejemplo aritmético paso a paso reproducible (`tests/fixtures/reglas/escenarios-evaluacion.json`)

**1. Ranking baseline derivado de las $N_{\text{train}} = 40$ canastas explícitas de entrenamiento (`T01`–`T40`, `fecha <= 2026-10-31`):**

| Posición | `producto_id` | Ventas (`COUNT(DISTINCT venta_id)`) | Unidades (`SUM(cantidad)`) | Regla de desempate aplicada |
| ---: | ---: | ---: | ---: | --- |
| 1 | `101` | `10` | `13` | Empate en `10` ventas con `102`; gana por `unidades_vendidas DESC` (`13 > 11`) |
| 2 | `102` | `10` | `11` | Segundo por `unidades_vendidas DESC` |
| 3 | `103` | `7` | `9` | Empate en `7` ventas y `9` unidades con `104`; gana por `producto_id ASC` (`103 < 104`) |
| 4 | `104` | `7` | `9` | Cuarto por `producto_id ASC` |
| 5 | `105` | `6` | `7` | Empate en `6` ventas con `106`; gana por `unidades_vendidas DESC` (`7 > 6`) |
| 6 | `106` | `6` | `6` | Entra como 5.º lugar del baseline solo cuando $q \in \{101, 102, 103, 104, 105\}$ |
| 7 | `107` | `5` | `5` | Fuera del top-5 baseline *(empatado en `5` ventas con `108`, `107 < 108`)* |

**2. Reglas derivadas exhaustivamente de `canastas_entrenamiento` ($N_{\text{train}} = 40$, `min_support = 0.05`, `min_confidence = 0.60`, `min_lift = 1.0`):**
* Conteos base derivados de `T01`–`T40`: $c(102)=10$, $c(107)=5$, $c(108)=5$, $c(109)=4$, $c(110)=4$, $c(111)=3$; co-ocurrencias: $c(107,108)=3$, $c(107,109)=3$, $c(107,108,110)=2$, $c(102,111)=2$.
* **Todas las reglas simples elegibles (`tipo_regla = "simple"`):**
  * `[109] -> [107]` (`soporte = 0.075`, `confianza = 0.75`, `lift = 6.00`) e inversa `[107] -> [109]` (`soporte = 0.075`, `confianza = 0.60`, `lift = 6.00`, simetría exacta: $\frac{0.75 \times 0.60}{0.075} = 6.00$).
  * `[107] -> [108]` (`soporte = 0.075`, `confianza = 0.60`, `lift = 4.80`) e inversa `[108] -> [107]` (`soporte = 0.075`, `confianza = 0.60`, `lift = 4.80`, simetría exacta: $\frac{0.60 \times 0.60}{0.075} = 4.80$).
  * `[111] -> [102]` (`soporte = 0.05`, `confianza = 0.6667`, `lift = 2.6667`). Para `102 -> 111`, $\text{conf} = 2/10 = 0.20 < 0.60$, por lo que `102` queda sin candidatos.
* **Trío `107+108+110` ($c = 2$):** en reglas simples produce $c(107,110)=2$ ($\text{conf}(107\to 110)=2/5=0.40 < 0.60$; $\text{conf}(110\to 107)=2/4=0.50 < 0.60$) y $c(108,110)=2$ ($\text{conf}<0.60$), por lo que ninguna regla simple con `110` supera el umbral; en cambio sí activa la regla multi-antecedente `[107, 108] -> [110]` (`soporte = 0.05`, `confianza = 2/3 = 0.6667`, `lift = 6.6667`), ignorada al consultar `107` de forma individual.

**3. Evaluación sobre 3 canastas de prueba (`fecha > 2026-10-31`):**

| Canasta | Ítems | Consulta `q` | Esperado `B \ {q}` | Top-5 Reglas `R_5(q)` | Hit Reglas | Top-5 Baseline | Hit Baseline |
| --- | --- | ---: | --- | --- | ---: | --- | ---: |
| `V-9001` (`|B|=3`) | `{107, 108, 109}` | `107` | `{108, 109}` | `[109, 108]` *(por `lift`: `6.0 > 4.8`; ignora `[107,108]->[110]`)* | `1` | `[101, 102, 103, 104, 105]` | `0` |
| `V-9001` (`|B|=3`) | `{107, 108, 109}` | `108` | `{107, 109}` | `[107]` | `1` | `[101, 102, 103, 104, 105]` | `0` |
| `V-9001` (`|B|=3`) | `{107, 108, 109}` | `109` | `{107, 108}` | `[107]` | `1` | `[101, 102, 103, 104, 105]` | `0` |
| `V-9002` (`|B|=2`) | `{102, 111}` | `102` | `{111}` | `[]` *(sin candidatos)* | `0` | `[101, 103, 104, 105, 106]` | `0` |
| `V-9002` (`|B|=2`) | `{102, 111}` | `111` | `{102}` | `[102]` | `1` | `[101, 102, 103, 104, 105]` | `1` |
| `V-9003` (`|B|=1`) | `{101}` | — | — | *(Canasta insuficiente; `evaluable: false`, 0 consultas)* | — | — | — |

**4. Totales verificables:**
* `total_canastas_prueba = 3` (`2` evaluables, `canastas_insuficientes_un_item = 1` excluida).
* `total_consultas = 5`, `consultas_con_candidatos = 4`, `consultas_sin_candidatos = 1`.
* `cobertura_reglas = 4 / 5 = 0.80` (`80.0 %`).
* `acierto_reglas = 4 / 5 = 0.80` (`acierto_top_5_sobre_cubiertas = 4 / 4 = 1.00`).
* `acierto_baseline_mas_vendidos = 1 / 5 = 0.20`.
* `mejora_relativa_pct = ((0.80 - 0.20) / 0.20) * 100 = 300.0 %`.

---

## 4. Reglas con múltiples antecedentes (acuerdo con Diego · Marketing)

Para impedir falsas recomendaciones en `productos_relacionados(producto, n)` cuando el usuario consulta **un único producto** `A`:

1. Cada entrada en `reglas.json` declara explícitamente el campo **`tipo_regla`**:
   * `"simple"`: `len(antecedentes) == 1` y `len(consecuentes) == 1`. Alimenta **`productos_relacionados`** y el protocolo **`acierto@5`**.
   * `"multi_antecedente"`: `len(antecedentes) > 1` (por ejemplo `[A, B] -> [C]`). **Marketing las ignora en consultas de un solo producto** y se reservan exclusivamente para análisis de combos, exhibición cruzada y reporte de Fase 2.
2. En `parametros` de `reglas.json` se registra explícitamente `"solo_un_antecedente_en_consulta_simple": true` para validar esta invariante al cargar el paquete en `#10` y `#20`.

---

## 5. Contrato exacto de `models/reglas/reglas.json` y `metrics.json`

Compatible al 100 % con [contracts/marketing.md](marketing.md), [contracts/pipeline.md](pipeline.md) y [tests/fixtures/marketing/reglas-ejemplo.json](../tests/fixtures/marketing/reglas-ejemplo.json):

### 5.1 Esquema de `models/reglas/reglas.json`

| Campo | Tipo | Descripción |
| --- | --- | --- |
| `schema_version` | `string` | Versión del contrato de esquema (`"1.0.0"`). |
| `reglas_version` | `string` | Versión del artefacto minado (separada de `run_id`, ej. `"reglas-v1.0.0"`). |
| `run_id` | `string` | Identificador de la corrida completa del pipeline de Bruce. |
| `fecha_corte` | `string` (`YYYY-MM-DD`) | Domingo/fecha de corte temporal de entrenamiento. |
| `es_fixture` | `boolean` | `true` en fixtures de prueba; `false` en corrida real. |
| `parametros` | `object` | `{ algoritmo, granularidad, min_support, min_confidence, min_lift, solo_un_antecedente_en_consulta_simple, orden }`. |
| `reglas` | `array<object>` | Cada regla contiene: `antecedentes` (`int[]`), `antecedentes_nombres` (`string[]`), `consecuentes` (`int[]`), `consecuentes_nombres` (`string[]`), `soporte` (`0 < s <= 1`), `confianza` (`0 < c <= 1`), `lift` (`> 1.0`), `tipo_regla` (`"simple" \| "multi_antecedente"`). |

### 5.2 Esquema de `models/reglas/metrics.json`

| Sección / Campo | Tipo | Descripción |
| --- | --- | --- |
| Metadatos raíz | `object` | `schema_version`, `reglas_version`, `run_id`, `fecha_corte`, `es_fixture`, `parametros` (idénticos a `reglas.json`). |
| `datos` | `object` | `ventas_totales_leidas`, `registros_invalidos_excluidos`, `lineas_invalidas_excluidas`, `canastas_vacias_excluidas`, `canastas_anonimas`, `canastas_train`, `canastas_un_item_train`, `canastas_prueba_totales`, `canastas_evaluables_prueba`, `canastas_insuficientes_un_item_prueba`, `total_consultas_evaluadas`. |
| `evaluacion_top_5` | `object` | `top_k` (`5`), `acierto_reglas`, `acierto_top_5_sobre_cubiertas`, `acierto_baseline_mas_vendidos`, `mejora_relativa_pct`, `cobertura_reglas`, `consultas_con_candidatos_reglas`, `consultas_sin_candidatos_reglas`. |
| `resumen_reglas` | `object` | `total_reglas_exportadas`, `reglas_simples`, `reglas_multi_antecedente`, `lift_max`, `lift_mediana`. |

**Consistencia de corrida:** cuando `es_fixture` es `false`, `run_id` y `fecha_corte` en `models/reglas/reglas.json` y `models/reglas/metrics.json` deben coincidir exactamente con `models/manifest.json` y `models/abandono/metrics.json` antes de publicar el paquete en `#22` y activarlo en `#20`.

---

## 6. Interfaz prevista con el pipeline de Bruce (`fase2/reglas/`)

El módulo ejecutable del issue `#18` vivirá en **`fase2/reglas/`** y se invocará de forma independiente o como etapa `reglas` dentro de `python -m fase2.pipeline --config ...`:

```bash
python -m fase2.reglas --config config/fase2.yaml
```

*(Cuando el runner de [contracts/pipeline.md](pipeline.md) invoque la etapa en una corrida integrada, pasará adicionalmente `--run-dir <run_dir> --salida <run_dir>/reglas` y exportará `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`, tomando `FASE2_DATABASE_URL` o `DATABASE_URL` desde variables de entorno sin versionar secretos.)*

### 6.1 Parámetros configurables
* **Fuente de datos:** `origen.postgres.url_env` (`FASE2_DATABASE_URL` / `DATABASE_URL`), esquema `farmacia` o carpeta de tablas limpias producida por la etapa `limpieza`.
* **Corte temporal:** `fecha_corte`, `zona_horaria` (`America/Guatemala`), `semanas_evaluacion` (default `4`).
* **Minado y evaluación:** `algoritmo` (`fpgrowth`), `min_support`, `min_confidence`, `min_lift` (piso `> 1.0`), `max_len`, `top_k` (`5`).
* **Identificadores y salidas:** `run_id`, `reglas_version`, `es_fixture`, `output_models_dir` (o `<run_dir>/reglas`) y `output_reports_dir` (default `reports/fase2/`).

### 6.2 Salidas obligatorias en `#18`
1. `models/reglas/reglas.json` (o `<salida>/reglas.json` dentro de la corrida del pipeline).
2. `models/reglas/metrics.json` (o `<salida>/metrics.json`).
3. `reports/fase2/reglas_reporte.html`: análisis completo que incluye calibración de parámetros, comparativa de `acierto@5` contra la línea base de más vendidos, verificación anti-fuga, al menos **3 propuestas concretas de combos o cambios de acomodo** justificadas con `lift` y margen (`precio_venta - costo`), y la **explicación de al menos una regla sorprendente** separando explícitamente correlación observada de causalidad (por ejemplo, coincidencia por promoción, temporada o quiebre de un sustituto).
