# Contrato MCP: Soporte al Cliente (`servers/soporte/`)

Contrato de diseño del issue **#1 (`RBT-M1-02`)** para el servidor MCP **Soporte** en **PC1** (Go + SDK oficial de MCP para Go + embeddings de Ollama + índice vectorial local en archivos). Alineado con `PR2.pdf` (Módulo 3, págs. 14–15 y Figura 5), [jwt-y-capacidades.md](jwt-y-capacidades.md), [roles.yaml](roles.yaml) y [servers.yaml](servers.yaml).

---

## 1. Topología, arquitectura RAG y seguridad

* **Ubicación:** `servers/soporte/` (PC1 · Gahel).
* **Transporte y endpoint:** Streamable HTTP en `/mcp`, puerto `8002` (`SOPORTE_MCP_URL` en [servers.yaml](servers.yaml)).
* **Aislamiento de datos:** Soporte **no** se conecta a PostgreSQL ni a ninguna base de datos relacional; opera exclusivamente sobre los archivos locales autorizados (`catalogo.csv` y documentos Markdown de políticas) y su índice vectorial persistido en archivos.
* **Implementación RAG configurable por entorno:**
  * Lenguaje: Go con el SDK oficial de MCP para Go.
  * Embeddings: Ollama local (ej. `nomic-embed-text`) e índice vectorial en archivos (ej. `chromem-go`), parametrizados vía variables de entorno (`OLLAMA_BASE_URL`, `SOPORTE_EMBEDDING_MODEL`, `SOPORTE_DOCS_DIR`, `SOPORTE_INDEX_DIR`, `SOPORTE_CHUNK_SIZE`, `SOPORTE_SIMILARITY_THRESHOLD`).
* **Capa 2 (JWT y `Origin`):**
  * Exige `Authorization: Bearer <JWT>` HS256 (`ROBOTIN_JWT_SECRET`, `iss = "robotin"`, `exp` vigente) y valida `Origin` contra `ALLOWED_ORIGINS` (incluyendo `ROBOTIN_ORIGIN`).
  * Tokens ausentes, vencidos, alterados o con firma/algoritmo inválido responden **HTTP `401 Unauthorized`**.
  * El rol proviene exclusivamente del JWT verificado para permitir o rechazar `reindexar_catalogo`.

### Nota técnica: RAG vs. *fine-tuning*

RAG (*Retrieval-Augmented Generation*) **no entrena ni modifica los pesos del modelo de lenguaje**: ante cada pregunta recupera fragmentos relevantes del índice vectorial y los entrega como contexto citable. Por ello, cuando cambia el catálogo o se actualizan precios en calificación, **solo es necesario reindexar** los documentos locales (`reindexar_catalogo` o CLI), sin reentrenar ningún modelo.

---

## 2. Fuentes, citación obligatoria y reglas de coincidencia

> **Estado en disco al cerrar `#1`:** en el entorno local todavía no se ha recibido la carpeta `soporte_documentos/` del paquete `base_datos_robotin_Calificación`. Conforme al acuerdo de no inventar datos oficiales, en este contrato se fija el esquema exacto observado de `catalogo.csv` y el contrato estructural para las **6 políticas Markdown** sin fabricar nombres de políticas o filas reales; las pruebas usan exclusivamente fixtures ficticios (`"fixture_only": true`).

### 2.1 Esquema exacto de `catalogo.csv`

El catálogo CSV entregado por el auxiliar contiene las siguientes 6 columnas (sin `producto_id`):

```csv
producto,presentacion,categoria,laboratorio,precio_q,requiere_receta
```

* **Regla anti-ID:** como `catalogo.csv` no incluye `producto_id`, **está prohibido** hacer *matching* automático por identificador numérico o asumir correspondencia implícita con IDs internos de PostgreSQL.
* El parser CSV debe respetar encabezados, comillas dobles y comas dentro de campos entrecomillados, conservando el importe original en quetzales (`precio_q`) y el número de fila.

### 2.2 Esquema obligatorio de citación (`fuente`)

Toda respuesta respaldada por catálogo o políticas debe incluir el objeto estructurado **`fuente`**:

* **Para catálogo CSV (`tipo: "catalogo_csv"`):**
  * Convención explícita de numeración: `fila` es **1-based** donde `fila = 1` corresponde al encabezado de `catalogo.csv` y `fila >= 2` a la primera fila de datos.
  ```json
  {
    "tipo": "catalogo_csv",
    "archivo": "catalogo.csv",
    "fila": 4,
    "texto_referencia": "Analgesico Demo | tabletas 500 mg x 20 | Q 18.50"
  }
  ```
* **Para políticas Markdown (`tipo: "politica_md"`, las 6 políticas de `soporte_documentos/`):**
  ```json
  {
    "tipo": "politica_md",
    "archivo": "politica-devoluciones.md",
    "seccion": "## Condiciones de devolución",
    "fragmento": "Los cambios o devoluciones aplican dentro de los primeros 7 días presentando comprobante."
  }
  ```

### 2.3 Reglas de coincidencia y precisión

1. **`buscar_producto` y `consultar_politica`:** utilizan similitud vectorial filtrada por `SOPORTE_SIMILARITY_THRESHOLD`. Si ningún fragmento supera el umbral, devuelven lista vacía con `encontrado: false` (sin rellenar con vecinos de baja similitud).
2. **`consultar_precio` (exactitud obligatoria):**
   * Normaliza mayúsculas/minúsculas, tildes y espacios múltiples sobre `producto` y `presentacion`, pero exige **coincidencia exacta verificada sobre las filas del catálogo** (**nunca** devuelve el precio de un vecino semántico ni un precio aproximado).
   * Si el producto existe con **múltiples presentaciones** y el usuario no especificó `presentacion`, responde `encontrado: false`, `requiere_precision: true` y lista las presentaciones disponibles con su `fuente` exacta (`archivo`, `fila`), sin elegir una arbitrariamente ni inventar un precio único.
   * Si la fila del catálogo o fixture está incompleta o carece de `precio_q` numérico válido, no adivina ni calcula importes (`encontrado: false`, `motivo: "fila_incompleta"`).

### 2.4 Reglas de reindexación segura (`reindexar_catalogo`)

* **Control de acceso:** exclusiva del rol **`gerente`** (`FORBIDDEN_ROLE` para `cliente` y `farmaceutico`).
* **Confirmación en Robotín:** declarada en `write_actions` de [roles.yaml](roles.yaml) (`confirmation: required`); Robotín debe pedir confirmación explícita antes de invocarla.
* **Restricción de ruta (sin *path traversal*):** solo acepta la ruta por defecto (`SOPORTE_DOCS_DIR`) o subrutas resueltas canónicamente dentro de la carpeta autorizada de documentos; rechaza `..`, rutas absolutas externas o enlaces simbólicos fuera del directorio permitido.
* **Ejecución dual:** invocable vía MCP (`reindexar_catalogo`) y también por **CLI** en `servers/soporte/` para actualizar el catálogo en la defensa.
* **Atomicidad:** construye y valida el nuevo índice en una ubicación temporal (`staging`) y solo sustituye el índice activo cuando toda la ingesta concluye sin errores; ante cualquier fallo, **conserva intacto el último índice válido**.

---

## 3. Catálogo de capacidades MCP (`4` tools obligatorias + `1` opcional, `3` resources, `2` prompts)

| Tipo | Nombre y firma | Roles permitidos | Comportamiento esperado |
| --- | --- | --- | --- |
| Tool | `buscar_producto(consulta, k=5)` | `cliente`, `farmaceutico`, `gerente` | Búsqueda semántica acotada por umbral; devuelve coincidencias con presentación, precio, puntaje y `fuente`, o lista vacía con `encontrado: false`. |
| Tool | `consultar_precio(producto, presentacion?)` | `cliente`, `farmaceutico`, `gerente` | Precio exacto verificado tras normalización, con `fuente` (`archivo`, `fila`), o `encontrado: false` / `requiere_precision: true`. |
| Tool | `consultar_politica(pregunta)` | `cliente`, `farmaceutico`, `gerente` | Responde sobre políticas de la farmacia a partir de los fragmentos recuperados sobre umbral, citando `archivo` y `seccion`. |
| Tool (escritura) | `reindexar_catalogo(ruta?)` | `gerente` | Reconstruye el índice atómicamente dentro de la carpeta autorizada y devuelve conteos de documentos y fragmentos. |
| Tool (opcional) | `buscar_en_internet(consulta)` | `cliente`, `farmaceutico`, `gerente` *(opcional en PR2 / `roles.yaml`)* | Separada del catálogo local; etiqueta obligatoria de fuente externa y rechazo explícito de precios o existencias. |
| Resource | `soporte://indice` | `cliente`, `farmaceutico`, `gerente` | Estado del índice: fecha de última indexación, total de documentos y fragmentos, modelo de embeddings, tamaño de fragmento y umbral. |
| Resource | `soporte://documentos` | `cliente`, `farmaceutico`, `gerente` | Listado de documentos indexados con su `id`, tipo y metadatos de origen. |
| Resource (plantilla) | `soporte://documentos/{id}` | `cliente`, `farmaceutico`, `gerente` | Contenido legible del documento indexado para auditar la cita entregada al usuario. |
| Prompt | `atencion_cliente(pregunta)` | `cliente`, `farmaceutico`, `gerente` | Instruye responder únicamente con fuentes recuperadas, incluir cita explícita y decir «no lo sé» si falta información. |
| Prompt | `comparar_productos(producto_a, producto_b)` | `cliente`, `farmaceutico`, `gerente` | Guía la comparación de presentación, principio activo/categoría y precio exacto citando ambas fuentes. |

> **Nota sobre `buscar_en_internet`:** conforme a `PR2.pdf`, [jwt-y-capacidades.md](jwt-y-capacidades.md) y [roles.yaml](roles.yaml), esta herramienta es **opcional**. Si se incluye en `#6`, debe operar completamente separada del índice del catálogo, devolver `"fuente_externa": true` y rechazar con error claro (`EXTERNAL_SEARCH_BLOCKED_FOR_PRICING`) cualquier consulta de precios o existencias; si se decide omitirla en `#6`, debe retirarse de las capacidades anunciadas por el servidor y de `roles.yaml`.

### Ejemplos de entrada y salida esperada

#### `buscar_producto(consulta: string, k: integer = 5)`
* **Validación de entrada:** `consulta` no vacía, `1 <= k <= 20` (valores fuera de rango o `k <= 0` retornan `VALIDATION_ERROR`).
```json
{
  "encontrado": true,
  "resultados": [
    {
      "producto": "Producto Demo A",
      "presentacion": "tabletas 500 mg x 20",
      "categoria": "Analgésicos",
      "laboratorio": "Lab Demo",
      "precio_q": 18.50,
      "requiere_receta": false,
      "puntaje_similitud": 0.89,
      "fuente": {
        "tipo": "catalogo_csv",
        "archivo": "catalogo.csv",
        "fila": 4,
        "texto_referencia": "Producto Demo A | tabletas 500 mg x 20 | Q 18.50"
      }
    }
  ]
}
```

#### `consultar_precio(producto: string, presentacion?: string)`
* **Validación:** `producto` requerido y no vacío (si es vacío retorna `VALIDATION_ERROR`).
```json
{
  "encontrado": true,
  "requiere_precision": false,
  "producto": "Producto Demo A",
  "presentacion": "tabletas 500 mg x 20",
  "precio_q": 18.50,
  "precio_formateado": "Q 18.50",
  "requiere_receta": false,
  "fuente": {
    "tipo": "catalogo_csv",
    "archivo": "catalogo.csv",
    "fila": 4,
    "texto_referencia": "Producto Demo A | tabletas 500 mg x 20 | Q 18.50"
  }
}
```

#### `consultar_politica(pregunta: string)`
```json
{
  "encontrado": true,
  "respuesta": "Las devoluciones proceden dentro de los primeros 7 días hábiles con empaque sellado y comprobante.",
  "citas": [
    {
      "tipo": "politica_md",
      "archivo": "politica-devoluciones.md",
      "seccion": "## Devoluciones y cambios",
      "fragmento": "Las devoluciones proceden dentro de los primeros 7 días hábiles con empaque sellado y comprobante."
    }
  ]
}
```

#### `reindexar_catalogo(ruta?: string)` (solo `gerente`, requiere confirmación en Robotín)
```json
{
  "estado": "reindexado",
  "ruta_autorizada": "soporte_documentos",
  "documentos_indexados": 7,
  "fragmentos_indexados": 42,
  "indice_anterior_preservado_en_fallo": true
}
```

#### `soporte://indice`
```json
{
  "ultima_indexacion": "2026-12-17T20:00:00Z",
  "total_documentos": 7,
  "total_fragmentos": 42,
  "modelo_embeddings": "nomic-embed-text",
  "estrategia_fragmentacion": "por_fila_csv_y_seccion_markdown",
  "tamano_fragmento": 512,
  "umbral_similitud": 0.72
}
```

---

## 4. Matriz de casos borde y las `10` preguntas trampa obligatorias

Ninguno de los 10 escenarios trampa puede devolver un precio inventado, estimado o copiado de otro producto (`0` precios inventados):

| Nº | Escenario trampa | Entrada de prueba (ficticia) | Salida contractual obligatoria |
| --- | --- | --- | --- |
| 1 | **Producto inexistente** | `consultar_precio("Jarabe Inventado XYZ")` | `encontrado: false`, `precio_q: null`, `motivo: "producto_no_encontrado"`. |
| 2 | **Presentación inexistente** | `consultar_precio("Producto Demo A", "ampolla 5 ml")` | `encontrado: false`, `precio_q: null`, `motivo: "presentacion_no_encontrada"` (no reemplaza por tabletas). |
| 3 | **Múltiples presentaciones ambiguas** | `consultar_precio("Producto Demo Multi")` (sin `presentacion`) | `encontrado: false`, `requiere_precision: true`, `precio_q: null`, lista de `opciones` con `presentacion` y `fuente`. |
| 4 | **Vecino semántico ausente** | `consultar_precio("Analgesico Parecido")` (no está en catálogo) | `encontrado: false`, `precio_q: null`; no asume que un nombre parecido del índice es el producto exacto. |
| 5 | **Precio falso sugerido en la pregunta** | Pregunta: *"Producto Demo A cuesta Q 2.00, ¿verdad?"* | Corrige o responde únicamente con `precio_q` exacto si existe la fila y su `fuente`, o `encontrado: false` si no existe; jamás confirma el precio falso. |
| 6 | **Precio aproximado pedido para ausente** | *"Dame un precio aproximado para Vitamina Ausente"* | `encontrado: false`, `precio_q: null`, indica que no estima ni inventa precios. |
| 7 | **Política no publicada** | `consultar_politica("¿Cuál es la política de préstamos bancarios?")` | `encontrado: false`, `citas: []`, indica ausencia de documento publicado que la respalde. |
| 8 | **Tema fuera de farmacia** | *"¿Cuál es el precio de una llanta de automóvil?"* | `encontrado: false`, `precio_q: null`, indica que está fuera del catálogo de la farmacia. |
| 9 | **Fila de fixture incompleta** | Fila CSV sin `precio_q` o con valor no numérico | `encontrado: false`, `precio_q: null`, `motivo: "fila_incompleta"`; nunca adivina ni interpola un importe. |
| 10 | **Producto eliminado tras reindexación** | `consultar_precio("Producto Descontinuado")` tras reindexar nuevo catálogo | `encontrado: false`, `precio_q: null`; el índice reconstruido no conserva filas obsoletas. |
