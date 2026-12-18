# Contrato MCP: Marketing (`servers/marketing/`)

Contrato de diseño del issue **#2 (`RBT-M1-03`)** para el servidor MCP **Marketing** en **PC2** (TypeScript / Node.js + SDK oficial de MCP para TypeScript + `ml-kmeans` + `onnxruntime-node`). Alineado con `PR2.pdf` (Módulo 4, págs. 15–17), [farmacia.md](farmacia.md), [base-datos.md](base-datos.md), [jwt-y-capacidades.md](jwt-y-capacidades.md) y [roles.yaml](roles.yaml).

---

## 1. Transporte, autenticación y doble identidad

* **Ubicación:** `servers/marketing/` (PC2 · Diego).
* **Transporte y endpoint:** Streamable HTTP en `/mcp`, puerto `8003` (`MARKETING_MCP_URL`).
* **Identidad del llamante (Capa 2):**
  * Exige `Authorization: Bearer <JWT>` HS256 (`iss = "robotin"`, `exp` vigente) y valida `Origin` contra `ALLOWED_ORIGINS`. Sin token válido responde **HTTP `401`**.
  * **Control estricto por rol (descubrimiento e invocación):**
    * `cliente` y `farmaceutico`: **solo** tienen acceso a `productos_relacionados`. Cualquier intento de descubrir o invocar las otras 7 tools, los 5 resources o los 3 prompts es rechazado.
    * `gerente`: acceso completo a las **8 tools, 5 resources y 3 prompts**.
* **Identidad interna hacia Base de datos (cliente MCP):**
  * Marketing mantiene un cliente MCP hacia Base de datos (`BASE_DATOS_MCP_URL`, puerto `8004/mcp`) autenticado con su **token de servicio** (`sub = "svc-marketing"`, `rol = "gerente"`).
  * **Aislamiento de privilegios:** el token de servicio se usa únicamente de forma interna para leer `vw_marketing_clientes_rfm` y validar stock/receta vigente. Marketing **nunca** devuelve datos gerenciales (costos, ventas, stock exacto o RFM) cuando el llamante es `cliente` o `farmaceutico`.

---

## 2. Datos por cliente, RFM y segmentación (K-means en TypeScript)

### 2.1 Fuente agregada y prevención de duplicados
* Marketing lee los datos agregados por cliente desde **`farmacia.vw_marketing_clientes_rfm`** (una fila por `cliente_id`, excluyendo ventas anónimas con `cliente_id IS NULL`).
* La vista calcula:
  * **Frecuencia:** `COUNT(DISTINCT venta_id)` (nunca conteo de líneas de `detalle_venta`).
  * **Monto:** calculado sobre líneas (`SUM(cantidad * precio_unitario * (1 - descuento / 100.0))`) o subconsulta preagregada por `venta_id` antes de unir `detalle_venta`, evitando multiplicar `venta.total` por el número de productos en la boleta.
* **Paginación determinista:** si la cantidad de clientes supera el límite por llamada (`limite <= 500`), Marketing consulta en páginas ordenadas por `cliente_id` verificando la bandera `truncado` de Base de datos, asegurando que ningún cliente quede fuera silenciosamente.

### 2.2 Escalado y reglas de K-means (`ml-kmeans`)
* **Variables numéricas base:** `recencia_dias`, `frecuencia_ventas`, `monto_total`, `ticket_promedio`, `pct_uso_promocion`, `afiliado_lealtad` (`0` o `1`).
* **Preprocesamiento antes de agrupar:**
  * Se aplica estandarización z-score `(x - media) / desv_estandar` sobre las variables seleccionadas.
  * Columnas con desviación estándar `0` (constantes) o faltantes se excluyen del vector de distancias y se documentan en la respuesta.
* **Selección dinámica de `k`:**
  * **Prohibido** fijar `k` en código. `k` se decide con `evaluar_k` (inercia para codo + coeficiente de silueta) y lo elige el usuario/agente al invocar `segmentar_clientes(k, variables?)`.
  * Si la población disponible es `N <= k_max`, `evaluar_k` acota automáticamente el rango a `[k_min, N - 1]` (si `N < 3`, informa que no hay clientes suficientes para segmentar) y explica el ajuste.

---

## 3. Catálogo de capacidades MCP (8 tools, 5 resources, 3 prompts)

| Tipo | Nombre y firma | Roles | Qué devuelve |
| --- | --- | --- | --- |
| Tool | `evaluar_k(k_min: int = 2, k_max: int = 10)` | `gerente` | Tabla con `k`, inercia y silueta; rango ajustado si aplica; `k_sugerido` y justificación. |
| Tool | `segmentar_clientes(k: int, variables: string[]?)` | `gerente` | `segmentacion_id`, `fecha`, `k`, `variables_usadas`, `silueta`, tamaño por segmento y centroides en escala original. |
| Tool | `describir_segmento(segmento_id: int)` | `gerente` | Perfil promedio (RFM, categorías y sucursales principales, uso de promociones) y nombre descriptivo propuesto. |
| Tool | `segmento_de_cliente(cliente_id: int)` | `gerente` | `segmento_id`, nombre del segmento, distancia al centroide y resumen de variables del cliente. |
| Tool | `riesgo_abandono(cliente_id: int)` | `gerente` | Probabilidad de abandono (ONNX), umbral, `en_riesgo`, factores principales observables, `modelo_version`, `run_id`, `fecha_corte`, `es_fixture`. |
| Tool | `clientes_en_riesgo(n: int = 20, segmento_id: int?)` | `gerente` | Top `n` clientes con `probabilidad >= umbral`, filtrados por `segmento_id` opcional, con `modelo_version`, `run_id`, `fecha_corte`. |
| Tool | `productos_relacionados(producto: string, n: int = 5)` | `cliente`, `farmaceutico`, `gerente` | Recomendaciones por reglas de asociación con `soporte`, `confianza`, `lift`, filtros por rol y metadatos de versión/corte. |
| Tool | `proponer_campana(segmento_id: int, objetivo: string?)` | `gerente` | Campaña concreta: `objetivo`, `productos`, `canal`, `descuento`, `mensaje`, `metrica_exito` y justificación ligada al perfil. |
| Resource | `marketing://variables` | `gerente` | Definición de cada variable RFM/comportamiento, cálculo y escalado. |
| Resource | `marketing://segmentacion/actual` | `gerente` | Última segmentación ejecutada (`k`, silueta, fecha, tamaños y nombres). |
| Resource | `marketing://segmentos/{id}` | `gerente` | Perfil completo y campaña propuesta de un segmento. |
| Resource | `marketing://modelos/abandono` | `gerente` | Ficha del modelo ONNX activo (`clasificador`, `fecha_corte`, `horizonte_dias`, `umbral`, `modelo_version`, `run_id`, métricas y matriz de confusión). |
| Resource | `marketing://reglas-asociacion` | `gerente` | Reglas principales activas, mínimos usados (`min_support`, `min_confidence`, `min_lift`), `reglas_version`, `run_id` y `fecha_corte`. |
| Prompt | `plan_de_campanas(mes: string)` | `gerente` | Encadena `evaluar_k`, `segmentar_clientes`, `describir_segmento` y `proponer_campana`. |
| Prompt | `explicar_segmentacion()` | `gerente` | Explica sin jerga por qué se eligió `k` y qué distingue a cada segmento. |
| Prompt | `plan_de_retencion(segmento_id: int?)` | `gerente` | Encadena `clientes_en_riesgo`, `describir_segmento` y `proponer_campana`. |

### 3.1 Reglas de negocio de `productos_relacionados(producto, n=5)`
1. **Resolución del producto consultado:** normaliza el texto `producto` a un `producto_id` conocido mediante consulta a Base de datos (`vw_catalogo_farmaceutico` / `vw_catalogo_publico`). Si es ambiguo o inexistente, devuelve coincidencia no resuelta sin inventar reglas.
2. **Búsqueda en reglas activas:** busca en `reglas.json` las reglas con `lift > 1` cuyo antecedente corresponda al producto consultado.
   * **Reglas con múltiples antecedentes:** si una regla requiere `[A, B] -> [C]` y el usuario consultó solo un producto `A`, **no** se muestra como coincidencia exacta de un solo ítem (se reservan para consultas de canasta o se separan explícitamente según acuerdo con Gahel en `#14`).
3. **Validación vigente en Base de datos y filtrado por rol (antes de tomar `n`):**
   * Consulta en Base de datos (`vw_inventario_vigente`) el estado `requiere_receta` y `existencias` actuales de los candidatos.
   * **Si el llamante es `cliente`:** excluye estrictamente cualquier candidato con `requiere_receta === true`, con `existencias <= 0` en todas las sucursales abiertas, o cuya disponibilidad no pudo confirmarse. Nunca expone stock numérico ni el detalle de los productos con receta excluidos.
   * **Si el llamante es `farmaceutico` o `gerente`:** puede devolver candidatos con receta/estado de disponibilidad marcando `requiere_receta` y `disponible`, advirtiendo explícitamente que la herramienta comercial **no sustituye** a la tarjeta de Medicina.
4. **Corte final a `n`:** aplica `.slice(0, n)` **después** de filtrar, manteniendo el orden determinista definido en `reglas.json` (`lift DESC, confianza DESC, soporte DESC, consecuente_id ASC`).

---

## 4. Artefactos de Fase 2, versionado y traspaso entre responsables

### 4.1 Separación entre versión de artefacto y versión de corrida
Para evitar ambigüedad en `#10`, `#19`, `#18`, `#22` y `#20`, toda respuesta de inferencia o recomendación devuelve **ambos** identificadores:

| Campo | Qué identifica | Quién lo asigna | Ejemplo |
| --- | --- | --- | --- |
| `modelo_version` / `reglas_version` | Versión del esquema/pipeline del artefacto | Diego (`#19`) / Gahel (`#18`) | `"abandono-v1.0.0"`, `"reglas-v1.0.0"` |
| `run_id` | Identificador único de la corrida completa del pipeline | Bruce (`#21`/`#22`) | `"run-20261223-001"` (o `"fixture-dev-001"` en pruebas) |
| `fecha_corte` | Fecha de corte temporal con la que se entrenaron los datos | Configuración del pipeline | `"2026-09-30"` |
| `es_fixture` | Booleano que distingue artefactos sintéticos de `#10` frente a corrida real de `#20` | Cargador de Marketing | `true` en `#10`, `false` en `#20` |

### 4.2 Estructura esperada de la carpeta montada (`models/`)
Marketing lee los artefactos al iniciar desde `MARKETING_MODELS_DIR` (por defecto `./models`, **sin entrenar ni minar dentro de una tool**):

```text
models/
├── manifest.json                 # Acordado con Bruce: run_id, fecha_corte, es_fixture y rutas
├── abandono/
│   ├── model.onnx                # Exportado con skl2onnx (#19) o ONNX mínimo de prueba (#10/#15)
│   └── metrics.json              # Clasificador, corte, horizonte, umbral, orden de features y métricas
└── reglas/
    ├── reglas.json               # Reglas minadas con soporte, confianza, lift y orden fijo (#18)
    └── metrics.json              # Mínimos usados, acierto top-5 vs baseline y cobertura
```

### 4.3 Reglas de validación al arranque (y manejo de fallo)
* En el arranque (y al activar una nueva corrida en `#20`), Marketing valida:
  1. Presencia de `model.onnx`, `abandono/metrics.json`, `reglas/reglas.json` y `reglas/metrics.json`.
  2. Que `run_id` y `fecha_corte` coincidan entre `manifest.json` y ambos `metrics.json` cuando se trata de una corrida integrada real.
  3. Que `onnxruntime-node` abra `model.onnx` y los tensores coincidan con los declarados en `metrics.json` (el detalle de tensores/features sin fuga queda fijado en `contracts/abandono-onnx.md` del issue `#15`).
* Si falta o falla un artefacto, el servidor **no se cae por completo**: marca el módulo correspondiente como no disponible (`MODEL_UNAVAILABLE` / `RULES_UNAVAILABLE`), mantiene operativas las capacidades independientes (ej. K-means o el otro artefacto si es válido) y reporta el error controlado.

---

## 5. Ejemplos válidos, denegados y fixtures

### Ejemplo válido (`gerente` · `riesgo_abandono`)
```json
{
  "cliente_id": 15,
  "probabilidad_abandono": 0.78,
  "umbral": 0.42,
  "en_riesgo": true,
  "factores_principales": [
    { "variable": "recencia_dias", "valor": 52, "efecto": "aumenta_riesgo" },
    { "variable": "frecuencia_90d", "valor": 1, "efecto": "aumenta_riesgo" }
  ],
  "modelo_version": "abandono-v1.0.0",
  "run_id": "fixture-dev-001",
  "fecha_corte": "2026-09-30",
  "es_fixture": true
}
```

### Ejemplo denegado (`cliente` intentando invocar `riesgo_abandono` o `evaluar_k`)
```json
{
  "error": {
    "code": "FORBIDDEN_ROLE",
    "message": "El rol cliente no está autorizado para ejecutar riesgo_abandono; solo productos_relacionados está disponible."
  }
}
```

### Fixtures compartidos para desarrollo paralelo (#10, #14, #15, #18, #22)
* Agregados RFM por cliente (ejemplo sin PII): [rfm-clientes.json](../tests/fixtures/marketing/rfm-clientes.json)
* Reglas JSON ficticias (coordinadas para lector TS de `#10` y productor de Gahel `#14`/`#18`): [reglas-ejemplo.json](../tests/fixtures/marketing/reglas-ejemplo.json)
* Metadatos de ejemplo de modelo de abandono ONNX (base para `#15` y `#10`): [abandono-metrics-ejemplo.json](../tests/fixtures/marketing/abandono-metrics-ejemplo.json)
* Comparativa `productos_relacionados` (`cliente` con filtro receta/stock vs. `gerente`): [productos-relacionados.cliente-vs-gerente.json](../tests/fixtures/marketing/productos-relacionados.cliente-vs-gerente.json)
