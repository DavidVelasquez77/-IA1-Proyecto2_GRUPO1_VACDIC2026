# Farmacia y MCP Base de datos · PC2 (Issues #7 y #8)

Despliegue completo de **PostgreSQL 16 (`farmacia`)** con **`db/roles.sql`** y servidor MCP **Base de datos** en **Go (`:8004/mcp`, Streamable HTTP)** usando el SDK oficial `github.com/modelcontextprotocol/go-sdk v1.9.1`, `pgx/v5` y validación JWT HS256 (`golang-jwt/jwt/v5`).

---

## 1. Arquitectura de seguridad (3 capas)

1. **Capa 1 (Robotín):** filtra las capacidades visibles por rol (`contracts/roles.yaml`).
2. **Capa 2 (MCP Base de datos):** valida `Authorization: Bearer <JWT>` (`HS256`, `iss=robotin`, `exp`, `rol` y claims de alcance), valida `Origin` y **expone `explicar_consulta` únicamente a `gerente`** (dos instancias `mcp.Server` separadas: 3 tools para `cliente`/`farmaceutico`, 4 tools para `gerente`).
3. **Capa 3 (PostgreSQL · `db/roles.sql`):** selecciona el pool por rol verificado (`robotin_cliente`, `robotin_farmaceutico`, `robotin_gerente`) con `default_transaction_read_only = on`, transacción `BEGIN READ ONLY`, `statement_timeout` (`5000 ms`) y tope de filas (`500`, default `100`). **Ninguna identidad es superusuario ni dueña de tablas/vistas.** `robotin_auth` queda estrictamente **fuera** de los pools del MCP.

---

## 2. Catálogo de roles y vistas (`db/roles.sql`)

| Rol PostgreSQL | Vistas permitidas (`SELECT`) | Bloqueado explícitamente |
| --- | --- | --- |
| `robotin_cliente` | `vw_catalogo_publico`, `vw_sucursales_publicas` (2) | `costo`, `existencias` numéricas, ventas, clientes, inventario, `usuario_app`. |
| `robotin_farmaceutico` | Anteriores + `vw_catalogo_farmaceutico`, `vw_inventario_vigente`, `vw_medicamentos_indicaciones` (5) | Ventas, detalles, clientes, `usuario_app`, tablas base. |
| `robotin_gerente` | Anteriores + `vw_producto_costo`, `vw_inventario_historico`, `vw_ventas_resumen`, `vw_detalle_ventas`, `vw_clientes_analisis`, `vw_marketing_clientes_rfm`, `vw_promociones`, `vw_abastecimiento`, `vw_eventos_sucursal`, `vw_reporte_epidemiologico` (15) | `usuario_app`, `vw_auth_usuarios` y toda escritura. |
| `robotin_auth` | `vw_auth_usuarios` (1, exclusivo para login de Robotín) | Todas las tablas base y vistas de negocio. Fuera de los pools MCP. |

> **Verificación de `vw_marketing_clientes_rfm` en `base_datos_p2`:** `120` filas = `120` clientes con ventas; suma de `frecuencia_ventas` = `3,808` = ventas identificadas; suma de `monto_total` = `280,833.80` = neto de `detalle_venta` (sin duplicar `venta.total` ni exponer `nombre`/`correo`).

---

## 3. Instalación limpia y despliegue en PC2 con Docker Compose

Desde la raíz del repositorio:

```bash
cp servers/basedatos/.env.example servers/basedatos/.env
# Completar claves locales y ROBOTIN_JWT_SECRET (>= 16 chars; recomendado 32+ bytes). Nunca subir .env a Git.

docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env up -d --build --wait
docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env logs farmacia | tail -n 25
```

Al arrancar un volumen nuevo, `initdb/10_paquete_y_inventario.sh` ejecuta en orden:
1. `01_esquema.sql` (desde `FARMACIA_PAQUETE_DIR`, por defecto `../../db/farmacia/paquete`).
2. `02_datos_ejemplo.sql`.
3. `db/roles.sql` (con las 4 claves desde variables de entorno).
4. `03_verificar.sql` (debe mostrar 10 filas `OK`).

### Reaplicar sobre una instalación nueva o en la calificación
```bash
# Opción A (Docker): cambiar FARMACIA_PAQUETE_DIR=/ruta/al/nuevo/farmacia en .env y recrear volumen
docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env down -v
docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env up -d --build --wait

# Opción B (PostgreSQL existente): reaplicar db/roles.sql sin recrear volumen
psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 5433 -U postgres -d farmacia \
  -v cliente_password="$FARMACIA_CLIENTE_PASSWORD" \
  -v farmaceutico_password="$FARMACIA_FARMACEUTICO_PASSWORD" \
  -v gerente_password="$FARMACIA_GERENTE_PASSWORD" \
  -v auth_password="$FARMACIA_AUTH_PASSWORD" \
  -f db/roles.sql
```

> **Login de Robotín (`robotin_auth`):** consultar `SELECT usuario_id, usuario, hash_contrasena, rol, cliente_id, sucursal_id FROM farmacia.vw_auth_usuarios WHERE usuario = $1`. (Nota: los datos clínicos de contraindicaciones/interacciones/dosis que no están en `base_datos_p2` no se alteran en los SQL originales del auxiliar; el equipo los gestiona en Medicina `#5` en archivos separados con origen documentado.)

---

## 4. Capacidades MCP (`:8004/mcp`)

* **Tools:** `listar_vistas()`, `describir_vista(nombre)`, `consultar(sql, limite=100)` (los 3 roles); `explicar_consulta(sql)` (**solo `gerente`**, `EXPLAIN` sin `ANALYZE`).
* **Resources:** `bd://vistas` y plantilla `bd://vistas/{nombre}` (los 3 roles).
* **Prompt:** `pregunta_a_sql(pregunta)` (los 3 roles).

---

## 5. Pruebas automatizadas (`go test`)

```bash
cd servers/basedatos
BASEDATOS_TEST_ADMIN_URL="postgresql://postgres:<clave_admin>@127.0.0.1:5433/farmacia?sslmode=disable" \
BASEDATOS_TEST_CLIENTE_URL="postgresql://robotin_cliente:<clave_cli>@127.0.0.1:5433/farmacia?sslmode=disable" \
BASEDATOS_TEST_FARMACEUTICO_URL="postgresql://robotin_farmaceutico:<clave_farm>@127.0.0.1:5433/farmacia?sslmode=disable" \
BASEDATOS_TEST_GERENTE_URL="postgresql://robotin_gerente:<clave_ger>@127.0.0.1:5433/farmacia?sslmode=disable" \
BASEDATOS_TEST_AUTH_URL="postgresql://robotin_auth:<clave_auth>@127.0.0.1:5433/farmacia?sslmode=disable" \
go test -count=1 -v ./...
```

Cubre:
* `auth`: JWT válido para los 3 roles y tokens de servicio, rechazo `401` (ausente, alterado, expirado, HS384, sin `cliente_id`, rol desconocido) y `403` (`Origin` inválido o faltante con `REQUIRE_ORIGIN=true`).
* `sqlguard`: `SELECT`/`WITH`, palabras clave dentro de literales, rechazo de DDL/DML/multi-sentencia/comentarios/`$`, `EXPLAIN` sin `ANALYZE` y `NormalizeViewName`.
* `mcpserver` (PostgreSQL real + cliente MCP sin LLM): 0 superusuarios/dueños, `robotin_auth` acotado, permisos/denegaciones directas `42501` y vía MCP para los 3 roles, contrato `#7` preservado para Gahel, `vw_marketing_clientes_rfm` sin PII (`120` filas), `explicar_consulta` solo gerente, `truncado=true` con tope `500`, rechazo de `limite=501`, timeout `200ms` (`pg_sleep(5)`) y recuperación limpia.

---

## 6. MCP Inspector (CLI y GUI, sin exponer tokens)

### Comando reproducible CLI (verificado)
```bash
# Generar un JWT temporal (5 min) usando la variable del entorno
cd servers/basedatos
export TOK_GER="$(ROBOTIN_JWT_SECRET="<tu-secreto>" go run ./cmd/token_prueba -sub gerente -rol gerente)"

npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8004/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method tools/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8004/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method resources/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8004/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method resources/templates/list
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8004/mcp \
  --transport http --header "Authorization: Bearer $TOK_GER" --method prompts/list
```

### Abrir GUI para tomar captura (ocultar el encabezado `Authorization` antes de capturar)
```bash
npx -y @modelcontextprotocol/inspector
# Transporte: Streamable HTTP · URL: http://127.0.0.1:8004/mcp
# Header: Authorization = Bearer <token generado con cmd/token_prueba>
```

### Evidencias guardadas (sin tokens ni secretos)
* [evidencias/inspector-roles-verificacion.json](evidencias/inspector-roles-verificacion.json) — inventario, llamada válida, llamada inválida, lectura de recurso `bd://vistas` y prompt `pregunta_a_sql` para `cliente`, `farmaceutico` y `gerente`.
* [evidencias/inspector-cli-salida.txt](evidencias/inspector-cli-salida.txt) — salida real de `npx @modelcontextprotocol/inspector --cli` (`cliente` con 3 tools vs. `gerente` con 4 tools, resources, templates y prompts).
* [evidencias/inventario-p2-verificacion.json](evidencias/inventario-p2-verificacion.json) — evidencia del contrato de inventario de `#7` (`base_datos_p2`).
