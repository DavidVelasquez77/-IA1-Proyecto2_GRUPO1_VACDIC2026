# MCP Marketing · PC2 (Issue #10 · RBT-M2-05)

Servidor MCP **Marketing** en **TypeScript (Node.js 22)** con SDK oficial `@modelcontextprotocol/sdk`, `ml-kmeans`, `onnxruntime-node` y `jose` (JWT HS256). Escucha por **Streamable HTTP en `:8003/mcp`**.

> **Artefactos de prueba en `#10`:** incluye un `model.onnx` real sintético exportado con `skl2onnx` (`fixtures/models/abandono/model.onnx`) y las reglas canónicas de `#14` (`fixtures/models/reglas/reglas.json`). Los artefactos reales de una corrida integrada del pipeline se activan en **`#20`**.

---

## 1. Arquitectura y control de acceso

* **Doble identidad separada:**
  * **Llamante externo (`Authorization: Bearer <JWT>` HS256, `iss=robotin`):** rechazado con `401` si falta, está alterado, vencido o usa algoritmo inválido, y `403` si el encabezado `Origin` no coincide con `ALLOWED_ORIGINS`.
  * **Cliente MCP interno hacia Base de datos (`:8004/mcp`):** usa un JWT de servicio firmado con `sub=svc-marketing` y `rol=gerente`. Esa identidad interna **nunca** se expone ni eleva permisos al usuario que llama a Marketing.
* **Autorización en descubrimiento e invocación (`src/mcpServer.ts`):**
  * `cliente` y `farmaceutico`: **solo** ven y ejecutan `productos_relacionados` (`0` resources, `0` prompts; llamadas directas a capacidades gerenciales responden `isError` o `FORBIDDEN_ROLE`).
  * `gerente`: acceso completo a **8 tools, 5 resources/templates y 3 prompts**.

| Tipo | Capacidades | Roles |
| --- | --- | --- |
| Tools (8) | `evaluar_k`, `segmentar_clientes`, `describir_segmento`, `segmento_de_cliente`, `riesgo_abandono`, `clientes_en_riesgo`, `proponer_campana` | Solo `gerente` |
| Tool compartida | `productos_relacionados(producto, n=5)` | `cliente`, `farmaceutico`, `gerente` |
| Resources (5) | `marketing://variables`, `marketing://segmentacion/actual`, `marketing://segmentos/{id}`, `marketing://modelos/abandono`, `marketing://reglas-asociacion` | Solo `gerente` |
| Prompts (3) | `plan_de_campanas(mes)`, `explicar_segmentacion()`, `plan_de_retencion(segmento_id?)` | Solo `gerente` |

---

## 2. Segmentación K-means, artefactos y recomendaciones

* **Datos agregados sin duplicación:** consume `farmacia.vw_marketing_clientes_rfm` con paginación determinista (`ORDER BY cliente_id LIMIT ... OFFSET ...`) verificando la bandera `truncado`.
* **Escalado y selección dinámica de `k` (`src/clustering.ts`):** estandarización z-score, exclusión explícita de columnas constantes (`std == 0`), `ml-kmeans` (`kmeans++`, semilla reproducible), tabla de **inercia (codo)** y **silueta**, ajuste automático de `k_max` si `N <= k_max`, centroides en escala original y campañas concretas por perfil (`src/campaigns.ts`). **Nunca hay `k` fijo en código.**
* **Abandono ONNX (`src/artifacts.ts`):** carga `model.onnx` con `onnxruntime-node` (validando tensores contra `metrics.json` y leyendo `indice_probabilidad_positiva` dinámicamente), calcula las 11 variables al corte (`contracts/abandono-onnx.md`), mantiene paridad Python ↔ TypeScript `<= 1e-5` (incluyendo `NaN` imputado en `SimpleImputer`), y devuelve `version_modelo`, `run_id`, `fecha_corte`, `es_fixture` y factores sin jerga.
* **Recomendaciones (`src/recommendations.ts`):** usa solo reglas `simple` (`antecedentes.length === 1`, `lift > 1.0`), consulta receta y stock real vigente en Base de datos y excluye para `cliente` cualquier producto con receta, sin stock o sin disponibilidad confirmada **antes** de recortar a `n`.
* **Tolerancia a artefactos inválidos:** archivos faltantes, corruptos o incompatibles reportan `MODEL_UNAVAILABLE` / `RULES_UNAVAILABLE` sin tumbar el servidor.

---

`clientes_en_riesgo` evalúa los clientes con compras identificadas hasta el corte del modelo. Devuelve `total_evaluados` para esa población, `total_en_riesgo` después del filtro opcional por segmento y `total_devueltos` para la lista limitada a `n`. La lectura paginada reutiliza una sesión MCP por consulta. El tamaño predeterminado es 500 filas. En un despliegue existente, comprueba `MARKETING_DB_PAGE_SIZE` en el archivo de entorno, ya que un valor explícito prevalece sobre el predeterminado.

## 3. Levantar en PC2 con Docker Compose

Con `servers/basedatos` ya levantado en `:8004/mcp`:

```bash
cp servers/marketing/.env.example servers/marketing/.env
# Completar ROBOTIN_JWT_SECRET y URLs locales; nunca subir .env a Git.

docker compose -f servers/marketing/compose.yaml --env-file servers/marketing/.env up -d --build --wait
curl -sS http://127.0.0.1:8003/healthz
```

> **Imagen Docker:** usa `node:22-bookworm-slim` (glibc), requerido por los binarios nativos de `onnxruntime-node`.

### Cómo validar, activar y revertir artefactos reales (`#20`)

Estructura canónica esperada de una misma corrida del pipeline (`contracts/pipeline.md`, p. ej. `fase2/docs/evidencias/corrida-pc2/paquete/models/`):

```text
<paquete>/models/
├── manifest.json             # schema_version 1.x, run_id, fecha_corte, es_fixture, artefactos + SHA-256
├── abandono/
│   ├── model.onnx            # Pipeline scikit-learn exportado con skl2onnx (zipmap=False)
│   └── metrics.json          # version_modelo/modelo_version, run_id, fecha_corte, tensores y paridad_python
└── reglas/
    ├── reglas.json           # reglas_version, run_id, fecha_corte, reglas (soporte, confianza, lift)
    └── metrics.json          # reglas_version, run_id, fecha_corte, evaluacion_top_5, propuestas_comerciales
```

1. **Validar antes de activar** (sin tocar la versión vigente ni el contenedor):
   ```bash
   cd servers/marketing
   npm run build
   npm run validate-package -- ../../fase2/docs/evidencias/corrida-pc2/paquete/models
   ```
   Verifica `manifest.json` canónico, `schema_version` (`1.x`), rutas sin path traversal, hashes **SHA-256** de los 4 archivos, consistencia de `run_id`, `fecha_corte`, `es_fixture`, `modelo_version` y `reglas_version`, rangos de `reglas.json`, apertura real de `model.onnx` en `onnxruntime-node` y paridad `<= 1e-5` (completo y con `NaN`).

2. **Activar una corrida validada** (conservando siempre la versión anterior en `models-activos/releases/`):
   ```bash
   bash servers/marketing/scripts/activar-paquete.sh \
     --paquete fase2/docs/evidencias/corrida-pc2/paquete/models \
     --restart
   ```
   El script valida el candidato, lo copia a `servers/marketing/models-activos/releases/<run_id>/models` (gitignored), respalda `servers/marketing/.env` en `models-activos/.env.prev`, fija `MARKETING_REQUIRE_RUN_MATCH=true`, reinicia **únicamente `marketing-mcp`** y comprueba que `/healthz` reporte el nuevo `manifest_run_id`, `manifest_fecha_corte` y `sha256_verified: true`. Si `/healthz` falla, revierte automáticamente.

3. **Verificar cambio de versión como `gerente`:**
   * `GET http://<HOST>:8003/healthz` (revisar `manifest_run_id`, `manifest_fecha_corte`, `es_fixture: false`, `sha256_verified: true`).
   * Recursos `marketing://modelos/abandono` y `marketing://reglas-asociacion` (como `gerente`).
   * Tools `riesgo_abandono(cliente_id)`, `clientes_en_riesgo(n)` y `productos_relacionados(producto, n)` contrastando roles `gerente` vs `cliente`.

4. **Procedimiento de reversión (rollback) en un solo paso:**
   ```bash
   bash servers/marketing/scripts/activar-paquete.sh --rollback --restart
   ```
   Restaura `servers/marketing/.env` desde `models-activos/.env.prev`, recupera `active_run_id` anterior y recrea únicamente `marketing-mcp`, dejando intacta la carpeta `releases/<run_id>/` fallida para diagnóstico.

5. **Nota sobre `paquete/reportes/indice.json` (`#22`):** el formato publicado por Bruce (`run_id`, `origen` sin secretos y `archivos` con SHA-256) es consistente y mantiene `paquete/models/` separado para montaje directo en Marketing.

---

## 4. Pruebas automatizadas (Vitest)

```bash
cd servers/marketing
npm ci
npm run build
npm test   # Unitarias, paridad ONNX (completo + NaN), errores, roles y MCP con mock DB

# Integración real contra Base de datos MCP (:8004) + PostgreSQL 16:
MARKETING_TEST_BASE_DATOS_URL="http://127.0.0.1:8004/mcp" \
MARKETING_TEST_JWT_SECRET="<tu-secreto-local>" \
npm test
```

---

## 5. MCP Inspector (CLI y GUI, sin exponer tokens)

```bash
cd servers/marketing
export TOK_CLI="$(ROBOTIN_JWT_SECRET="<tu-secreto>" node dist/tokenPrueba.js --sub cliente15 --rol cliente --cliente-id 15)"
export TOK_GER="$(ROBOTIN_JWT_SECRET="<tu-secreto>" node dist/tokenPrueba.js --sub gerente --rol gerente)"

npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8003/mcp \
  --transport http --header "Authorization: Bearer $TOK_CLI" --method tools/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8003/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method tools/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8003/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method resources/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8003/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method resources/templates/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8003/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method prompts/list
```

Para la **captura visual GUI**, ejecutar `npx -y @modelcontextprotocol/inspector`, elegir transporte **Streamable HTTP** (`http://127.0.0.1:8003/mcp`) y ocultar el header `Authorization` antes de capturar.

### Evidencias generadas (reales, sin tokens ni secretos)
* [evidencias/kmeans-reporte.json](evidencias/kmeans-reporte.json) — evaluación de `k` (`2..8`), segmentación y campañas propuestas sobre los `120` clientes reales de `base_datos_p2`.
* [evidencias/inspector-roles-verificacion.json](evidencias/inspector-roles-verificacion.json) — respuestas reales por rol (`cliente`, `farmaceutico`, `gerente`), filtros de receta en `productos_relacionados`, `riesgo_abandono`, `clientes_en_riesgo` y recursos.
* [evidencias/inspector-cli-salida.txt](evidencias/inspector-cli-salida.txt) — salida real de `npx @modelcontextprotocol/inspector --cli`.
* [evidencias/activacion-pc2-final-002.json](evidencias/activacion-pc2-final-002.json) — comparación antes (`fixture-dev-001`) vs después (`pc2-final-002`), reporte completo del validador con SHA-256 y recursos de `gerente`.
* [evidencias/integracion-robotin-pc2-final-002.json](evidencias/integracion-robotin-pc2-final-002.json) — consultas reales contra `:8003/mcp` con contraste Python ONNX vs Marketing vivo (`diff <= 3.94e-7`), roles `gerente` vs `cliente` y rechazo `401`.
* [evidencias/rollback-y-rechazos-verificacion.json](evidencias/rollback-y-rechazos-verificacion.json) — rechazo controlado de paquetes incompletos, corridas mezcladas, `schema_version` incompatible y SHA-256 alterado, más reversión (`--rollback`).
