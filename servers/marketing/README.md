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

## 3. Levantar en PC2 con Docker Compose

Con `servers/basedatos` ya levantado en `:8004/mcp`:

```bash
cp servers/marketing/.env.example servers/marketing/.env
# Completar ROBOTIN_JWT_SECRET y URLs locales; nunca subir .env a Git.

docker compose -f servers/marketing/compose.yaml --env-file servers/marketing/.env up -d --build --wait
curl -sS http://127.0.0.1:8003/healthz
```

> **Imagen Docker:** usa `node:22-bookworm-slim` (glibc), requerido por los binarios nativos de `onnxruntime-node`.

### Cómo actualizar artefactos (traspaso con Bruce en `#20`)
1. Copiar o montar la carpeta de corrida versionada (`manifest.json`, `abandono/model.onnx`, `abandono/metrics.json`, `reglas/reglas.json`, `reglas/metrics.json`).
2. Actualizar `MARKETING_MODELS_DIR_HOST=/ruta/a/corrida` y `MARKETING_REQUIRE_RUN_MATCH=true` en `servers/marketing/.env`.
3. Recrear únicamente el servicio de Marketing (`up -d --force-recreate marketing-mcp`) y verificar `/healthz`, `marketing://modelos/abandono` y `marketing://reglas-asociacion`.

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
