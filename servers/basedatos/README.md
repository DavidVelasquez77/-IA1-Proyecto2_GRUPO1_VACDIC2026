# Farmacia y MCP Base de datos · PC2 (Issue #7 · RBT-M2-01)

Despliegue reproducible de **PostgreSQL 16 (`farmacia`)** con el paquete **`base_datos_p2`** y primer endpoint MCP mínimo en **Go (`:8004/mcp`, Streamable HTTP)** que expone la vista de solo lectura **`farmacia.vw_inventario_vigente`** para desbloquear la integración de Medicina (Gahel · `#9`).

> **Alcance de `#7` vs. `#8`:** este issue habilita la carga reproducible de Farmacia, el rol `robotin_farmaceutico`, la vista `farmacia.vw_inventario_vigente` y la tool `consultar(sql, limite=100)` bajo JWT de rol farmacéutico. En el issue **`#8` (`RBT-M2-04`)** se completarán `db/roles.sql` (los cuatro usuarios), los tres pools por rol y todas las capacidades (`listar_vistas`, `describir_vista`, `consultar`, `explicar_consulta`, 2 resources y 1 prompt).

---

## 1. Paquete de datos cargado y verificación

Se versionaron en [db/farmacia/paquete/](../../db/farmacia/paquete/) los 4 scripts de `farmacia/` provenientes de `base_datos_p2`:

| Script | Orden | Propósito |
| --- | ---: | --- |
| `00_crear_base.sql` | 1 (manual) | Recrea la base `farmacia` en UTF-8 si se instala fuera de Docker. |
| `01_esquema.sql` | 1 (Docker) | Crea `pgcrypto`, esquema `farmacia`, 14 tablas e índices. |
| `02_datos_ejemplo.sql` | 2 | Carga datos ficticios con `COPY ... FROM stdin` (requiere `psql`). |
| `db/farmacia/inventario_minimo.sql` | 3 | Crea `farmacia.vw_inventario_vigente` y el rol `robotin_farmaceutico` (solo lectura, clave desde entorno). |
| `03_verificar.sql` | 4 | Ejecuta 10 comprobaciones `OK` (`ventas`, `detalle_venta`, `clientes`, `productos`, `enfermedades`, acentos y bcrypt). |

**Resultado observado en carga limpia (`base_datos_p2`):**
* `03_verificar.sql`: **10 / 10 filas `OK`** (referencia observada del paquete: 6,100 ventas, 8,862 detalles, 120 clientes, 19 productos, 12 enfermedades; nunca hardcodear estos números).
* `farmacia.inventario` (histórico): **3,040 filas** (`2025-06-02` a `2026-11-30`).
* `farmacia.vw_inventario_vigente` (última foto por par producto/sucursal): **76 filas** (`19 productos × 4 sucursales`).

---

## 2. Levantar Farmacia y el endpoint `:8004/mcp` con Docker Compose

Desde la raíz del repositorio:

```bash
cp servers/basedatos/.env.example servers/basedatos/.env
# Editar servers/basedatos/.env con claves locales y secreto HS256 propio (nunca subir .env a Git)

docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env up -d --build --wait
docker compose -f servers/basedatos/compose.yaml --env-file servers/basedatos/.env logs farmacia | tail -n 25
```

* **Cambiar el paquete de datos (ej. en calificación):** basta modificar `FARMACIA_PAQUETE_DIR=/ruta/a/nuevo_paquete/farmacia` en `.env`, borrar el volumen (`down -v`) y volver a ejecutar `up -d --build --wait`. No se edita código.
* **Comprobación rápida de salud y rechazo `401`:**
  ```bash
  curl -sS http://127.0.0.1:8004/healthz
  curl -i -X POST http://127.0.0.1:8004/mcp -H "Content-Type: application/json" -d '{}'   # HTTP 401
  ```

---

## 3. Pruebas automatizadas y token de prueba

```bash
# Generar un JWT temporal (5 min) sin guardar secretos en el repo
cd servers/basedatos
ROBOTIN_JWT_SECRET="<tu-secreto-local>" go run ./cmd/token_prueba -sub svc-medicina -rol farmaceutico

# Ejecutar pruebas unitarias e integración real contra PostgreSQL (requiere Go 1.25+ por pgx v5.13)
BASEDATOS_TEST_ADMIN_URL="postgresql://postgres:<clave_admin>@127.0.0.1:5433/farmacia?sslmode=disable" \
BASEDATOS_TEST_FARMACEUTICO_URL="postgresql://robotin_farmaceutico:<clave_farm>@127.0.0.1:5433/farmacia?sslmode=disable" \
go test -count=1 -v ./...
```

---

## 4. Contrato entregado a Medicina (Gahel · `#9`)

* **URL:** `http://<host-pc2-tailscale>:8004/mcp` (en local: `http://127.0.0.1:8004/mcp`).
* **Transporte:** Streamable HTTP (`Authorization: Bearer <JWT>` HS256 con `iss=robotin`, `sub=svc-medicina`, `rol=farmaceutico`).
* **Nota sobre `Origin`:** si el encabezado `Origin` está presente, debe coincidir exactamente con `ALLOWED_ORIGINS` (`403` si no está permitido). Clientes no navegador sin `Origin` se permiten por defecto (`REQUIRE_ORIGIN=false`, configurable).
* **Tool disponible:** `consultar(sql: string, limite?: int = 100)` (`limite` en `1..500`; devuelve `columnas`, `filas`, `total_filas`, `limite_aplicado`, `truncado`, `sql_ejecutado`).
* **Vista autorizada:** `farmacia.vw_inventario_vigente` con **11 columnas**:
  `producto_id`, `producto`, `principio_activo`, `presentacion`, `requiere_receta`, `sucursal_id`, `sucursal`, `region`, `estado_sucursal`, `fecha_vigencia` (`YYYY-MM-DD`), `existencias`.
* **Evidencia real verificada (sin secretos):** [evidencias/inventario-p2-verificacion.json](evidencias/inventario-p2-verificacion.json).
  * **1 sucursal** (`Acetaminofén` en `Zona 10`): `1` fila, `existencias = 78`, `fecha_vigencia = "2026-11-30"` (sin sumar el histórico).
  * **Varias sucursales** (`ácido acetilsalicílico`): `8` filas (productos `1` y `2` separados × 4 sucursales).
  * **Producto no encontrado** (`MedicamentoInexistente`): `total_filas = 0`, `filas = []`.
  * **Cero unidades:** verificado en `TestIntegration_InventarioMinimoYPermisos` con un producto temporal cuya última foto vigente es `0` (distinto de `total_filas = 0`, y se limpia al finalizar la prueba).
  * **Truncado:** `limite = 5` devuelve `total_filas = 5` y `truncado = true`.
  * **Permisos:** `farmacia.venta`, `cliente`, `inventario`, `usuario_app` y cualquier escritura son rechazados por `robotin_farmaceutico` (`42501` en PostgreSQL y error sanitizado en MCP).
