# Contrato MCP: Base de datos (`servers/basedatos/`)

Contrato de diseño del issue **#2 (`RBT-M1-03`)** para el servidor MCP **Base de datos** en **PC2** (Go + SDK oficial de MCP para Go + `pgx`). Alineado con `PR2.pdf` (Módulo 5, págs. 17–18), [farmacia.md](farmacia.md), [jwt-y-capacidades.md](jwt-y-capacidades.md) y [roles.yaml](roles.yaml).

---

## 1. Transporte, autenticación y reglas de ejecución

* **Ubicación:** `servers/basedatos/` (PC2 · Diego).
* **Transporte y endpoint:** Streamable HTTP en `/mcp`, puerto `8004` (`BASE_DATOS_MCP_URL`).
* **Capa 2 (JWT y `Origin`):**
  * Exige `Authorization: Bearer <JWT>` firmado con **HS256** (`ROBOTIN_JWT_SECRET`), emisor `iss = "robotin"`, `exp` vigente y `rol` en `{"cliente", "farmaceutico", "gerente"}`.
  * Claims de alcance obligatorios según rol de usuario: `cliente` exige `cliente_id` entero positivo; `farmaceutico` exige `sucursal_id` entero positivo (o token de servicio autorizado).
  * Tokens ausentes, vencidos, alterados, con algoritmo distinto a HS256 o con `rol` desconocido se rechazan con **HTTP `401`**.
  * Valida el encabezado `Origin` contra la lista configurada (`ALLOWED_ORIGINS`: origen de Robotín, servicio Medicina y servicio Marketing).
* **Tokens de servicio aceptados:**
  * **Medicina (`#9`):** `sub = "svc-medicina"`, `rol = "farmaceutico"` -> usa el pool `robotin_farmaceutico` para consultar `farmacia.vw_inventario_vigente` en una o todas las sucursales.
  * **Marketing (`#10`):** `sub = "svc-marketing"`, `rol = "gerente"` -> usa el pool `robotin_gerente` para leer vistas agregadas y catálogo/inventario.
* **Capa 3 (Pools PostgreSQL y solo lectura):**
  * El servidor mantiene tres pools independientes (`robotin_cliente`, `robotin_farmaceutico`, `robotin_gerente`). El servidor **no** decide qué tablas/vistas existen por rol en código; selecciona el pool según el `rol` del token verificado y PostgreSQL (`db/roles.sql`) aplica los permisos reales.
  * Toda consulta de datos corre dentro de una transacción `BEGIN READ ONLY` con `SET LOCAL statement_timeout = '5000ms'` (configurable vía `DB_QUERY_TIMEOUT_MS`, por defecto `5000`).
  * **Una sola sentencia `SELECT` por llamada** (o `WITH ... SELECT` de solo lectura). Se rechazan múltiples sentencias separadas por `;`, comentarios sospechosos con comandos DDL/DML, y palabras clave de escritura o control (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `COPY`, `GRANT`, `REVOKE`, `CALL`, `DO`, `SET`, `VACUUM`).
  * **Tope de filas:** `limite` por defecto `100`, rango permitido `1..500` (`DB_MAX_ROWS = 500`). Si la consulta produce más filas que `limite`, el servidor retorna exactamente `limite` filas y marca `truncado: true`.
  * **Sanitización de errores:** nunca expone cadena de conexión, credenciales, JWT ni nombres de tablas/columnas ajenas al rol.

---

## 2. Catálogo de capacidades MCP (4 tools, 2 resources, 1 prompt)

| Tipo | Nombre | Roles permitidos | Resumen |
| --- | --- | --- | --- |
| Tool | `listar_vistas()` | `cliente`, `farmaceutico`, `gerente` | Lista vistas legibles por el usuario PostgreSQL del rol. |
| Tool | `describir_vista(nombre)` | `cliente`, `farmaceutico`, `gerente` | Columnas, tipos, nulabilidad y descripción de una vista visible. |
| Tool | `consultar(sql, limite=100)` | `cliente`, `farmaceutico`, `gerente` | Ejecuta un `SELECT` de solo lectura y devuelve columnas, filas, conteo y SQL. |
| Tool | `explicar_consulta(sql)` | `gerente` | Ejecuta `EXPLAIN` (sin `ANALYZE`) sobre un `SELECT` permitido. |
| Resource | `bd://vistas` | `cliente`, `farmaceutico`, `gerente` | Catálogo resumido de vistas del rol. |
| Resource (plantilla) | `bd://vistas/{nombre}` | `cliente`, `farmaceutico`, `gerente` | Definición de columnas, tipos y ejemplo `SELECT` de una vista visible. |
| Prompt | `pregunta_a_sql(pregunta)` | `cliente`, `farmaceutico`, `gerente` | Guía al modelo a inspeccionar la vista antes de construir el `SELECT` y mostrar el SQL. |

### 2.1 `listar_vistas()`
* **Entrada:** sin argumentos (`{}`).
* **Salida:**
  ```json
  {
    "rol": "cliente",
    "vistas": [
      {
        "nombre": "farmacia.vw_catalogo_publico",
        "descripcion": "Catálogo público con producto, presentación, precio de venta, receta y disponibilidad booleana."
      },
      {
        "nombre": "farmacia.vw_sucursales_publicas",
        "descripcion": "Sucursales disponibles con región y estado."
      }
    ]
  }
  ```
* **Regla:** consulta `information_schema.views` / `pg_catalog` filtrando por `table_schema = 'farmacia'` y `has_table_privilege(current_user, quote_ident(table_schema) || '.' || quote_ident(table_name), 'SELECT')`.

### 2.2 `describir_vista(nombre: string)`
* **Entrada:** `nombre` (ej. `"farmacia.vw_inventario_vigente"` o `"vw_inventario_vigente"`, normalizado al esquema `farmacia`).
* **Validación:** rechaza si el nombre no corresponde a una vista visible para `current_user`. Nunca revela columnas de una vista restringida.
* **Salida:**
  ```json
  {
    "vista": "farmacia.vw_catalogo_publico",
    "descripcion": "Catálogo público sin costos ni stock numérico.",
    "columnas": [
      { "nombre": "producto_id", "tipo": "integer", "nullable": false },
      { "nombre": "nombre", "tipo": "text", "nullable": false },
      { "nombre": "principio_activo", "tipo": "text", "nullable": false },
      { "nombre": "presentacion", "tipo": "text", "nullable": false },
      { "nombre": "categoria", "tipo": "text", "nullable": false },
      { "nombre": "laboratorio", "tipo": "text", "nullable": false },
      { "nombre": "tipo_laboratorio", "tipo": "text", "nullable": false },
      { "nombre": "precio_venta", "tipo": "numeric", "nullable": false },
      { "nombre": "requiere_receta", "tipo": "boolean", "nullable": false },
      { "nombre": "disponible", "tipo": "boolean", "nullable": false }
    ]
  }
  ```

### 2.3 `consultar(sql: string, limite: integer = 100)`
* **Entrada:**
  * `sql` (requerido, texto no vacío): sentencia única `SELECT` sobre vistas autorizadas.
  * `limite` (opcional, entero `1..500`, default `100`). Valores fuera de rango se rechazan con error de validación claro (sin truncar silenciosamente ni elevar sobre `500`).
* **Salida:**
  ```json
  {
    "columnas": ["producto_id", "nombre", "presentacion", "precio_venta", "disponible"],
    "filas": [
      [3, "Acetaminofén", "tabletas 500 mg x 24", 10.00, true]
    ],
    "total_filas": 1,
    "limite_aplicado": 100,
    "truncado": false,
    "sql_ejecutado": "SELECT producto_id, nombre, presentacion, precio_venta, disponible FROM farmacia.vw_catalogo_publico WHERE nombre ILIKE '%Acetaminofén%' LIMIT 100"
  }
  ```
* **Nota para consumidores (Marketing `#10`):** si `truncado === true`, el consumidor no debe asumir que recibió todos los registros; debe paginar con `ORDER BY` determinista e `OFFSET`/`WHERE id > ultimo_id`.

### 2.4 `explicar_consulta(sql: string)`
* **Roles:** **solo `gerente`**. Para `cliente` o `farmaceutico` devuelve error de permiso denegado sin invocar PostgreSQL.
* **Comportamiento:** ejecuta `EXPLAIN (FORMAT TEXT)` (prohibido `ANALYZE`) sobre una única sentencia `SELECT` validada en transacción `READ ONLY`.
* **Salida:**
  ```json
  {
    "sql_analizado": "SELECT sucursal_id, COUNT(*) FROM farmacia.vw_ventas_resumen GROUP BY sucursal_id",
    "plan": [
      "HashAggregate  (cost=145.50..145.55 rows=4 width=12)",
      "  Group Key: v.sucursal_id",
      "  ->  Seq Scan on venta v  (cost=0.00..115.00 rows=6100 width=4)"
    ]
  }
  ```

### 2.5 Resources y Prompt
* **`bd://vistas`:** devuelve el listado en texto/JSON equivalente a `listar_vistas()`.
* **`bd://vistas/{nombre}`:** devuelve columnas, tipos y un ejemplo de consulta `SELECT ... LIMIT 20` para una vista visible. Si la vista no existe o pertenece a otro rol, devuelve recurso no encontrado/no autorizado sin detalles internos.
* **`pregunta_a_sql(pregunta)`:** prompt que instruye:
  1. Llamar `listar_vistas()` y `describir_vista(nombre)` antes de escribir SQL.
  2. Usar únicamente columnas y vistas permitidas para el rol actual.
  3. Ejecutar una única sentencia `SELECT` con `consultar(sql, limite)` y mostrar el `sql_ejecutado` en la explicación al usuario.

---

## 3. Interfaz mínima de inventario para Gahel (`#9` · Medicina)

Medicina (`rol = "farmaceutico"`, token de servicio `sub = "svc-medicina"`) consulta existencias a través de `consultar(sql, limite)` sobre la vista oficial **`farmacia.vw_inventario_vigente`**.

### ¿Por qué no consultar `farmacia.inventario` directamente?
En `farmacia.inventario` existen múltiples fotos históricas semanales por `(producto_id, sucursal_id, fecha)`. Un `SUM(existencias)` sin filtro de vigencia sumaría toda la historia. `vw_inventario_vigente` devuelve **exactamente un registro por par `(producto_id, sucursal_id)`** correspondiente a la fecha más reciente disponible (`MAX(fecha)` por par vía `DISTINCT ON`).

### Contrato de respuesta y casos borde

| Campo en `vw_inventario_vigente` | Tipo | Significado |
| --- | --- | --- |
| `producto_id` | `integer` | Identificador único del producto |
| `producto` | `text` | Nombre comercial del producto |
| `principio_activo` | `text` | Principio activo |
| `presentacion` | `text` | Presentación exacta (clave para evitar ambigüedad) |
| `requiere_receta` | `boolean` | Si exige receta médica |
| `sucursal_id` | `integer` | ID de sucursal |
| `sucursal` | `text` | Nombre de la sucursal (ej. `"Zona 10"`) |
| `region` | `text` | Región de la sucursal |
| `estado_sucursal` | `text` | `'abierta'` \| `'cerrada'` |
| `fecha_vigencia` | `date` (`YYYY-MM-DD`) | Fecha del último snapshot vigente |
| `existencias` | `integer` (`>= 0`) | Unidades vigentes en esa sucursal |

#### Reglas de consumo para Medicina (`#5` y `#9`)
1. **Una sucursal:** filtrar por `sucursal` (o `sucursal_id`) y medicamento (`producto`, `principio_activo` o `producto_id`). Devuelve 0 o N filas (si hay varias presentaciones).
2. **Todas las sucursales:** omitir filtro de sucursal y ordenar por `producto_id, sucursal_id`. Medicina decide si filtra `existencias > 0` en su consulta o al interpretar la respuesta.
3. **Presentaciones ambiguas:** si la búsqueda por principio activo o nombre parcial retorna más de un `producto_id` (ej. `ácido acetilsalicílico` corresponde a *Aspirina* de Bayer y *Ácido acetilsalicílico* de Genfar), Medicina **no fusiona unidades** entre productos distintos ni adivina presentación; presenta las opciones por separado o pide precisión.
4. **Cero unidades vs. producto no encontrado:**
   * **Cero unidades:** `total_filas >= 1` con `existencias: 0` y `fecha_vigencia` definida (el producto existe en catálogo, pero sin stock en esa fecha).
   * **No encontrado:** `total_filas: 0`, `filas: []` (el producto o sucursal no existe en la vista).
   * **Servicio no disponible / error de red:** Medicina debe distinguirlo de `existencias: 0`.
5. **Construcción segura de SQL en Medicina:** Gahel valida/normaliza los parámetros de entrada en Python y escapa literales simples (o usa listas blancas/expresiones exactas validadas) antes de armar el `SELECT`, prohibiendo pasar texto libre del usuario directo a SQL.

Ejemplo de consulta que usará Medicina (`#9`):
```sql
SELECT producto_id, producto, principio_activo, presentacion, requiere_receta,
       sucursal_id, sucursal, estado_sucursal, fecha_vigencia, existencias
FROM farmacia.vw_inventario_vigente
WHERE (LOWER(producto) = LOWER('acetaminofén') OR LOWER(principio_activo) = LOWER('paracetamol'))
  AND LOWER(sucursal) = LOWER('Zona 10')
ORDER BY producto_id, sucursal_id
```

### Fixtures de inventario y permisos disponibles

* Una sucursal: [inventario.una-sucursal.json](../tests/fixtures/basedatos/inventario.una-sucursal.json)
* Varias sucursales: [inventario.varias-sucursales.json](../tests/fixtures/basedatos/inventario.varias-sucursales.json)
* Cero unidades: [inventario.cero-unidades.json](../tests/fixtures/basedatos/inventario.cero-unidades.json)
* Producto no encontrado: [inventario.no-encontrado.json](../tests/fixtures/basedatos/inventario.no-encontrado.json)
* Consulta denegada a `cliente`: [consultar.cliente-denegado.json](../tests/fixtures/basedatos/consultar.cliente-denegado.json)
* Plan de consulta `gerente`: [explicar.gerente.json](../tests/fixtures/basedatos/explicar.gerente.json)

---

## 4. Escenarios válidos y denegados (resumen de pruebas esperadas)

| Escenario | Rol / Token | Resultado esperado |
| --- | --- | --- |
| `listar_vistas()` | `cliente` | Solo `vw_catalogo_publico` y `vw_sucursales_publicas`. |
| `consultar("SELECT * FROM farmacia.venta")` | `cliente` | Denegado por PostgreSQL (`permission denied for table venta`). |
| `consultar("SELECT * FROM farmacia.vw_ventas_resumen")` | `farmaceutico` | Denegado por PostgreSQL (`permission denied for view vw_ventas_resumen`). |
| `consultar("DELETE FROM farmacia.producto")` | `gerente` | Rechazado por validador de solo `SELECT` y por transacción `READ ONLY` / permisos. |
| `explicar_consulta("SELECT ...")` | `cliente` / `farmaceutico` | Denegado por Capa 2 (solo `gerente`). |
| `explicar_consulta("EXPLAIN ANALYZE ...")` | `gerente` | Rechazado (`explicar_consulta` solo acepta `SELECT`, nunca `ANALYZE`). |
| Cualquier llamada sin token o con JWT alterado | cualquiera | HTTP `401 Unauthorized` sin cuerpo sensible. |
