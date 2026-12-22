# Servidor MCP: Soporte al Cliente (`servers/soporte/`)

Servidor MCP de la tarjeta **Soporte** (PC1 · Issue `#6`, `RBT-M2-03`) escrito en **Go** usando el SDK oficial de MCP para Go (`Streamable HTTP` en `/mcp`, puerto `8002`), embeddings de **Ollama** (`nomic-embed-text`) e índice vectorial persistente en archivos (`chromem-go`, Go puro sin CGO). **No se conecta a PostgreSQL ni a ninguna base de datos.**

---

## 1. Arquitectura RAG vs. *fine-tuning*

Soporte utiliza **RAG (*Retrieval-Augmented Generation*)** y **no** entrena ni modifica los pesos de ningún modelo de lenguaje:
- Al indexar, lee `catalogo.csv` (6 columnas sin `producto_id`: `producto,presentacion,categoria,laboratorio,precio_q,requiere_receta`) y las políticas Markdown (`*.md`), vectoriza cada fila/sección y guarda el índice en archivos locales (`SOPORTE_INDEX_DIR`) junto con `index_state.json`.
- Cuando llega una nueva versión de documentos (por ejemplo en calificación al recibir `soporte_documentos/`), **basta reindexar** mediante CLI o `reindexar_catalogo` (rol `gerente`) sin reentrenar modelos.
- Las búsquedas `buscar_producto` y `consultar_politica` exigen superar `SOPORTE_SIMILARITY_THRESHOLD` (por defecto `0.55`).
- `consultar_precio` **nunca** estima ni usa vecinos semánticos: exige coincidencia exacta normalizada (minúsculas, sin diacríticos, espacios colapsados), cita `archivo` y `fila` **1-based** (encabezado = fila 1), separa presentaciones ambiguas (`requiere_precision: true`) y descarta filas incompletas sin importe.

> **Nota sobre documentos en disco:** al implementar `#6`, la carpeta `soporte_documentos/` del paquete de calificación todavía no estaba en el repositorio; por ello se incluyen únicamente fixtures ficticios en `testdata/` y `testdata/alternativo/`, manteniendo `SOPORTE_DOCS_DIR` / `SOPORTE_HOST_DOCS_DIR` 100 % configurables para montar los documentos oficiales en runtime.

---

## 2. Requisitos previos con Ollama (runtime real en PC1)

```bash
# Instalar o iniciar Ollama en el host y descargar el modelo de embeddings configurado
ollama pull nomic-embed-text
```

En Docker (`compose.yaml`), el contenedor alcanza Ollama del host mediante `http://host.docker.internal:11434`. Para pruebas automatizadas y CI sin demonio Ollama externo está disponible `SOPORTE_EMBEDDER_PROVIDER=local-hash`.

---

## 3. Levantar Soporte con Docker Compose y reindexar otra carpeta

### Levantar el servidor en puerto `8002`

```bash
cp servers/soporte/.env.example servers/soporte/.env
# Editar servers/soporte/.env definiendo ROBOTIN_JWT_SECRET (>= 16 caracteres)

docker compose -f servers/soporte/compose.yaml --env-file servers/soporte/.env up -d --build --wait
curl -sS http://127.0.0.1:8002/healthz
```

### Reindexar de forma atómica otra carpeta autorizada (CLI y Docker)

```bash
# Desde Go local (con SOPORTE_ALLOWED_ROOT conteniendo ambas carpetas)
cd servers/soporte
go run ./cmd/reindexar \
  -docs-dir ./testdata \
  -allowed-root ./testdata \
  -index-dir /tmp/soporte-index \
  -embedder local-hash \
  -ruta alternativo

# O dentro de la imagen Docker ya construida
docker run --rm robotin-soporte \
  soporte-reindexar -docs-dir /app/testdata -allowed-root /app/testdata -index-dir /tmp/idx -embedder local-hash -ruta alternativo
```

La reindexación valida la ruta canónica (`filepath.Abs` + `filepath.EvalSymlinks` dentro de `SOPORTE_ALLOWED_ROOT`), construye el índice en un directorio temporal hermano y solo sustituye el activo al terminar sin errores; ante cualquier falla conserva intacto el índice anterior.

---

## 4. Pruebas Go y apertura en MCP Inspector

```bash
cd servers/soporte
go vet ./...
go test -race -count=1 -v ./...
```

### Token temporal e Inspector MCP (sin guardar secretos en Git)

```bash
# 1) Emitir JWT temporal de 5 min con el mismo secreto configurado en Soporte
cd servers/soporte
ROBOTIN_JWT_SECRET="<tu-secreto-local>" go run ./cmd/token_prueba -sub 1 -rol gerente

# Para probar rechazo de reindexación con cliente o farmacéutico:
ROBOTIN_JWT_SECRET="<tu-secreto-local>" go run ./cmd/token_prueba -sub 15 -rol cliente -cliente-id 15
ROBOTIN_JWT_SECRET="<tu-secreto-local>" go run ./cmd/token_prueba -sub 2 -rol farmaceutico -sucursal-id 2

# 2) Abrir MCP Inspector (Streamable HTTP -> http://127.0.0.1:8002/mcp)
npx @modelcontextprotocol/inspector
```

En MCP Inspector:
- **Transport Type:** `Streamable HTTP`
- **URL:** `http://127.0.0.1:8002/mcp`
- **Authentication / Header:** `Authorization: Bearer <token-temporal>`

Evidencias sin secretos generadas desde ejecuciones reales del servidor y pruebas automatizadas:
- [evidencias/reporte-preguntas-trampa.json](evidencias/reporte-preguntas-trampa.json) (`0/10` precios inventados)
- [evidencias/verificacion-mcp-local.json](evidencias/verificacion-mcp-local.json) (recorrido Streamable HTTP completo)
