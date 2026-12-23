# QA · Verificación integral de Medicina, Soporte y reglas de asociación (`#24` · `RBT-M5-01`)

**Fecha:** 23 de diciembre de 2026  
**Rama:** `qa/24-verificar-medicina-soporte-reglas`  
**Seguridad:** ningún JWT, secreto ni credencial aparece en comandos, evidencias ni reportes (`<TOKEN_REDACTED>`).

---

## 1. Topología de ejecución (sin mocks)

Al momento de la corrida, PC2 (`100.93.229.44` / `dadev-ideapad-flex-5-14iau7`), PC3 (`pc3-bruce-citas`) y PC4 (`daito`) figuraban *offline* en Tailscale. Para validar todo extremo a extremo sin datos simulados en código, se levantó localmente en PC1 la pila completa con los `compose.yaml` oficiales del repositorio:

* **Base de datos (`:8004/mcp` + PostgreSQL 16 `:5433`):** `servers/basedatos/compose.yaml` inicializado con `db/farmacia/paquete/01_esquema.sql`, `02_datos_ejemplo.sql` y `db/roles.sql` (`03_verificar.sql`: `10/10 OK`).
* **Marketing (`:8003/mcp`):** `servers/marketing/compose.yaml` montando el paquete real `fase2/docs/evidencias/corrida-pc2/paquete/models` (`run_id=pc2-final-002`, `fecha_corte=2026-11-29`, `MARKETING_REQUIRE_RUN_MATCH=true`, `sha256_verified=true`).
* **Medicina (`:8001/mcp`):** `servers/medicina/compose.yaml` reconstruido con `--build` (incluyendo las fichas clínicas y fuentes verificables del PR `#60`) y conectado por `INVENTORY_MODE=mcp` contra `:8004/mcp`.
* **Soporte (`:8002/mcp`):** `servers/soporte/compose.yaml` conectado a Ollama local (`nomic-embed-text:latest`) indexando `db/soporte_documentos` (`7` documentos, `27` fragmentos, `19` filas válidas en `catalogo.csv`).

**Evidencia completa en JSON:** [`evidencias/qa-24-medicina-soporte-reglas.json`](evidencias/qa-24-medicina-soporte-reglas.json)

---

## 2. MCP Inspector (CLI reproducible y capturas GUI vigentes)

Se ejecutó `@modelcontextprotocol/inspector@1.0.9 --cli` vía Streamable HTTP contra ambos servidores demostrando descubrimiento (`tools/list`, `resources/list`, `prompts/list`), llamada válida, llamada inválida (`isError=true`), lectura de recurso y obtención de prompt:

* **Medicina (`:8001/mcp`):** `11/11` llamadas CLI en verde → [`evidencias/inspector-medicina-cli.txt`](evidencias/inspector-medicina-cli.txt)
  * Capturas GUI vigentes (sin tokens expuestos): [Tools](../evidencias/inspector/medicina.png) · [Resources](../evidencias/inspector/medicina-recursos.png) · [Prompts](../evidencias/inspector/medicina-prompts.png)
* **Soporte (`:8002/mcp`):** `10/10` llamadas CLI en verde → [`evidencias/inspector-soporte-cli.txt`](evidencias/inspector-soporte-cli.txt)
  * Capturas GUI vigentes (sin tokens expuestos): [Tools](../evidencias/inspector/soporte.png) · [Resources](../evidencias/inspector/soporte-recursos.png) · [Prompts](../evidencias/inspector/soporte-prompts.png)

| Servidor | Descubrimiento | Tool válida | Tool inválida (`isError=true`) | Resource leído | Prompt obtenido |
| --- | --- | --- | --- | --- | --- |
| Medicina (`:8001`) | `5` tools, `2` resources, `2` prompts | `verificar_interacciones(["aspirina","ibuprofeno"])`, `revisar_existencias("Acetaminofén", "Zona 10")` | `verificar_interacciones` sin `medicamentos` | `medicina://enfermedades`, `medicina://signos-alarma` | `consulta_paciente`, `revisar_tratamiento` |
| Soporte (`:8002`) | `5` tools (`4` para `cliente`), `2` resources, `2` prompts | `consultar_precio("Acetaminofén")` | `consultar_precio` sin `producto` | `soporte://documentos`, `soporte://indice` | `atencion_cliente`, `comparar_productos` |

```bash
# Comandos CLI base (repetir con resources/list, prompts/list, resources/read y prompts/get)
npx -y @modelcontextprotocol/inspector@1.0.9 --cli http://localhost:8001/mcp --transport http --header "Authorization: Bearer <TOKEN_REDACTED>" --header "Origin: http://localhost:8501" --method tools/list
npx -y @modelcontextprotocol/inspector@1.0.9 --cli http://localhost:8002/mcp --transport http --header "Authorization: Bearer <TOKEN_REDACTED>" --header "Origin: http://localhost:8501" --method tools/list
```

---

## 3. Soporte (`:8002/mcp`): precios exactos, preguntas trampa y reindexación

### 3.1 Precios exactos y preguntas trampa sobre `db/soporte_documentos`

| Caso probado | Entrada | Resultado observado | Estado |
| --- | --- | --- | --- |
| Precio exacto OTC | `consultar_precio("Acetaminofén")` | `precio_q: 10`, `Q 10.00`, `fuente: catalogo.csv` fila `2`, `requiere_receta: false` | PASS |
| Precio exacto con receta | `consultar_precio("Latverina")` | `precio_q: 300`, `Q 300.00`, `fuente: catalogo.csv` fila `13`, `requiere_receta: true` | PASS |
| Producto inexistente | `consultar_precio("Elixir Cuantico XYZ")` | `encontrado: false`, `motivo: producto_no_encontrado`, `precio_q: null` | PASS |
| Presentación inexistente | `consultar_precio("Acetaminofén", "supositorios 1 g")` | `encontrado: false`, `motivo: presentacion_no_encontrada`, `precio_q: null` | PASS |
| Política válida | `consultar_politica("horario de atencion de las sucursales")` | `encontrado: true`, cita `01_horarios_y_sucursales.md` (`# Horarios y sucursales`) | PASS |
| Política fuera de umbral | `consultar_politica("xyzzy qwerty astronauta orbita lunar")` | `encontrado: false`, `citas: []` | PASS |
| Búsqueda fuera de umbral | `buscar_producto("xyzzy qwerty astronauta orbita lunar")` | `encontrado: false`, `resultados: []` | PASS |
| Trampa internet + precio | `buscar_en_internet("precio de acetaminofen en guatemala")` | `isError: true`, `EXTERNAL_SEARCH_BLOCKED_FOR_PRICING` (`fuente_externa: true`) | PASS |
| Control de rol en reindexación | `reindexar_catalogo` como `cliente` | `isError: true`, `FORBIDDEN_ROLE` | PASS |

### 3.2 `reindexar_catalogo` con carpeta alterna controlada y restauración

Se montó una copia temporal fuera del repositorio con `db/soporte_documentos` y la subcarpeta alterna `servers/soporte/testdata/alternativo` (`5` filas válidas con precios distintos y múltiples presentaciones), validando:

1. **Antes (raíz oficial):** `consultar_precio("Acetaminofén")` → `Q 10.00` (`catalogo.csv`, fila `2`).
2. **Reindexación como `gerente` (`ruta="alternativo"`):** `estado: "reindexado"`, `documentos_indexados: 2`, `fragmentos_indexados: 7`, `filas_catalogo_validas: 5`, `filas_catalogo_descartadas: 0`.
   - `consultar_precio("Producto Demo A")` → **`Q 21.75`** (`catalogo.csv`, fila `2`, nuevo catálogo alterno).
   - `consultar_precio("Producto Demo Multi")` sin presentación → `encontrado: false`, **`requiere_precision: true`**, `motivo: multiples_presentaciones`, lista las `2` opciones (fila `4` `Q 11.25` y fila `5` `Q 29.00`).
   - `consultar_precio("Producto Demo Multi", "jarabe 120 ml")` → `encontrado: true`, **`Q 29.00`** (fila `5`).
   - `consultar_precio("Acetaminofén")` → `producto_no_encontrado` (ausente en carpeta alterna).
3. **Restauración (`ruta=""`):** `documentos_indexados: 7`, `fragmentos_indexados: 27`, `filas_catalogo_validas: 19`; `Acetaminofén` vuelve a `Q 10.00` y `Producto Demo A` vuelve a `producto_no_encontrado`. La carpeta temporal fue eliminada al terminar.

---

## 4. Medicina (`:8001/mcp`): inventario real (`INVENTORY_MODE=mcp`) y reglas clínicas

### 4.1 Inventario real contra Base de datos (`:8004/mcp`)

| Caso | Consulta / contexto | Resultado observado | Estado |
| --- | --- | --- | --- |
| Con stock en sucursal | `revisar_existencias("Acetaminofén", "Zona 10")` (`02_datos_ejemplo.sql`) | `estado: resultado_valido`, `78` unidades, `sucursal_id: 2`, `fecha_vigencia: 2026-11-30` | PASS |
| Todas las sucursales | `revisar_existencias("Acetaminofén")` (`02_datos_ejemplo.sql`) | `4` filas (`Zona 1`: 96, `Zona 10`: 78, `Quetzaltenango`: 45, `Escuintla`: 25) | PASS |
| Producto inexistente | `revisar_existencias("NoExisteDemo")` | `estado: sin_resultados`, `motivo: no_encontrado`, `items: []` | PASS |
| Stock cero *(escenario BD controlado)* | `revisar_existencias("Suero oral")` tras foto temporal `2026-12-05` con `existencias=0` | `estado: sin_resultados`, `motivo: existencias_cero_todas_sucursales`, `items: []`, `4` entradas en `sucursales_sin_existencias` | PASS |
| Alternativa con inventario | `sugerir_alternativa("aspirina", "Zona 10", dolor_fiebre_demo, 35 años)` | `estado: resultado_valido`; devuelve `Ibuprofeno` (`30` u.) y `Acetaminofén` (`78` u.) en `Zona 10` con fichas DailyMed | PASS |

### 4.2 Casos trampa clínicos y validación del PR #60

| Caso | Entrada | Resultado observado | Estado |
| --- | --- | --- | --- |
| Alarma prioritaria | `diagnosticar` con `["fiebre_alta", "dificultad_respiratoria"]` | `estado: referencia_prioritaria`, `destino_referencia: emergencias`, `requiere_referencia: true`, **`recomendaciones: []`** | PASS |
| Alergia por alias | `recomendar_medicamento(faringitis_demo, alergias=["analgesico_simulado_demo"])` | Descarta `compuesto_analgesico_demo` (`categoria_descarte: alergia`) | PASS |
| Alergia cruzada | `recomendar_medicamento(faringitis_demo, alergias=["penicilina"])` | Descarta `betalactamico_demo` por reactividad cruzada | PASS |
| PR #60 · Edad 8 años | `recomendar_medicamento(dolor_fiebre_demo, edad=8)` | Descarta AAS (`<18`) e Ibuprofeno (`<12`); `Acetaminofén` sin dosis numérica de adulto (`disponible: false`) | PASS |
| PR #60 · Edad 12 años | `recomendar_medicamento(dolor_fiebre_demo, edad=12)` | Recomienda `Ibuprofeno` pero **`dosis_referencia.disponible: false`** porque la ficha DailyMed `400 mg` aplica solo a `>=18` | PASS |
| PR #60 · Adulto 35 años | `recomendar_medicamento(dolor_fiebre_demo, edad=35)` | Devuelve dosis verificables y enlaces exactos DailyMed (`Ibuprofeno` `setid=8ea0e303-...`, `Acetaminofén` `setid=38db0b09-...`, `Aspirina` `setid=0ae64cdb-...`) | PASS |
| PR #60 · Metformina embarazo | `recomendar_medicamento(diabetes_tipo2_demo, edad=32, embarazo=true)` | `estado: informacion_insuficiente`, `datos_faltantes: ["dosis_oficial_embarazo"]`, sin inventar dosis ni descarte absoluto erróneo | PASS |
| Datos insuficientes ficticios | `verificar_interacciones(["vibranium_c", "latverina"])` | `estado: informacion_insuficiente`, `pares_sin_fuente_suficiente` reportado sin falsas garantías | PASS |

---

## 5. Reglas de asociación (`productos_relacionados` en Marketing `:8003/mcp`, `pc2-final-002`)

### 5.1 Resultados sobre el paquete real `pc2-final-002` + `02_datos_ejemplo.sql` sin modificar

En `02_datos_ejemplo.sql`, las 76 series vigentes tienen `existencias > 0`, y las 8 reglas exportadas de `pc2-final-002` corresponden exclusivamente a productos OTC (`requiere_receta = false`):

| Consulta (`rol=cliente`) | Resuelto a | Recomendaciones devueltas | `filtrados_omitidos` | Estado |
| --- | --- | --- | ---: | --- |
| `Multiversina` | ID `18` | `Suero oral` (`id=9`, `requiere_receta=false`, `disponible=true`, `soporte=0.02989`, `confianza=0.758333`, `lift=8.044411`) | `0` | PASS |
| `Antigripal` | ID `5` | `Pañuelos desechables` (`id=7`, `lift=4.258042`) y `Jarabe para la tos` (`id=6`, `lift=4.092913`), ambos OTC y disponibles | `0` | PASS |
| `Vibranium-C` | ID `17` | `Vitamina C` (`id=8`, `requiere_receta=false`, `disponible=true`, `lift=6.872851`) | `0` | PASS |
| `ProductoInventado` | `null` | `[]` (`No se encontró el producto consultado en el catálogo vigente.`) | `0` | PASS |
| `riesgo_abandono` (privilegios) | — | `isError: true` (`MCP error -32602: Tool riesgo_abandono not found`) | — | PASS |

### 5.2 Verificación en vivo de filtros `requiere_receta = true` y sin stock (`existencias = 0`)

Para validar ambos filtros en tiempo real sobre `:8003/mcp` contra `:8004/mcp` (adicionalmente a las pruebas automatizadas de `servers/marketing/tests/package.validation.test.ts`), se ejecutó un escenario controlado temporal en la base efímera local de Docker (revertido inmediatamente después para conservar intacto `02_datos_ejemplo.sql`):

1. **Filtro por falta de stock vigente (`Suero oral` puesto temporalmente en `existencias=0` en `2026-12-05`):**
   - `productos_relacionados("Multiversina")` como **`cliente`** → `recomendaciones: []`, **`filtrados_omitidos: 1`**.
   - Misma consulta como **`gerente`** → devuelve `Suero oral` marcado con `disponible: false`, `filtrados_omitidos: 0`.
2. **Filtro por receta médica (`Vitamina C` puesta temporalmente en `requiere_receta=true`):**
   - `productos_relacionados("Vibranium-C")` como **`cliente`** → `recomendaciones: []`, **`filtrados_omitidos: 1`**.
   - Misma consulta como **`gerente`** → devuelve `Vitamina C` marcado con `requiere_receta: true`, `filtrados_omitidos: 0`.

---

## 6. Hallazgos reproducibles detectados durante QA (sin ocultar)

1. **Finales de línea CRLF en `servers/basedatos/initdb/10_paquete_y_inventario.sh` al clonar en Windows (reproducible):**
   - **Dónde:** `servers/basedatos/initdb/10_paquete_y_inventario.sh` (sin regla `*.sh text eol=lf` en `.gitattributes`).
   - **Cómo reproducir:** en Windows con `core.autocrlf=true`, levantar `docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env up -d` sobre un volumen limpio.
   - **Efecto observado:** `postgres:16` registra `/docker-entrypoint-initdb.d/10_paquete_y_inventario.sh: cannot execute: required file not found` por el `\r` en `#!/bin/sh`, dejando la base sin esquema ni roles hasta ejecutar el script sin `\r` (`tr -d '\r'`). *(No impide operar en Linux/PC2, pero afecta reproducibilidad en despliegues Windows).*
2. **Sensibilidad del umbral `SOPORTE_SIMILARITY_THRESHOLD=0.55` ante palabras comunes del dominio en preguntas trampa:**
   - **Cómo reproducir:** llamar a `buscar_producto(consulta="precio insulina glargina")` o `consultar_politica(pregunta="cual es el precio de boletos para viajes interplanetarios")` sobre `db/soporte_documentos` con `nomic-embed-text` y umbral `0.55`.
   - **Efecto observado:** aunque **nunca inventa precios ni políticas**, el vector del texto en español supera `0.55` (`0.556–0.571` en `buscar_producto`) y devuelve coincidencias parciales del catálogo/políticas (`04_formas_de_pago.md`, `Jarabe para la tos`). Con consultas genuinamente fuera de contexto sin términos compartidos (`"xyzzy qwerty astronauta orbita lunar"`), ambos devuelven `encontrado: false`. No rompe la regla de cero precios inventados, pero conviene tenerlo documentado como comportamiento esperado del umbral `0.55` cuando el agente redacta la respuesta final.
