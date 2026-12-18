# Contrato de Farmacia: carga, esquema y matriz de acceso

Documento de diseño del issue **#2 (`RBT-M1-03`)**, alineado con `PR2.pdf`, [el contrato de identidad y capacidades](jwt-y-capacidades.md) y [la arquitectura distribuida](../docs/arquitectura-distribuida.md).

> **Alcance de este documento:** En `#2` se define el esquema, el orden de carga local y la matriz rol → vista → operación. Los archivos reproducibles de carga (`docker-compose.yml` y guía operativa de paquete) se incorporan al repositorio en el issue **#7 (`RBT-M2-01`)**, y la implementación ejecutable de `db/roles.sql` en el issue **#8 (`RBT-M2-04`)**.

---

## 1. Despliegue en PC2 (Diego)

PC2 aloja la base de datos `farmacia` (PostgreSQL 16 en Docker) y los dos servidores MCP asignados al Integrante 2, conectados a la red privada Tailscale del grupo:

```mermaid
flowchart LR
    subgraph PC4["PC4 · David"]
        R["Robotín Streamlit (:8501)"]
    end

    subgraph PC1["PC1 · Gahel"]
        MED["MCP Medicina (:8001/mcp)"]
    end

    subgraph PC2["PC2 · Diego"]
        MKT["MCP Marketing · TypeScript (:8003/mcp)"]
        BD["MCP Base de datos · Go + pgx (:8004/mcp)"]
        PG[("PostgreSQL 16 · farmacia\nhost :5433 -> container :5432")]
    end

    R -->|"Login directo (robotin_auth)"| PG
    R -->|"Streamable HTTP + JWT sesión"| MKT
    R -->|"Streamable HTTP + JWT sesión"| BD
    MED -->|"Streamable HTTP + JWT servicio (farmaceutico)"| BD
    MKT -->|"Streamable HTTP + JWT servicio (gerente)"| BD
    BD -->|"Pool robotin_cliente / farmaceutico / gerente"| PG
```

| Servicio en PC2 | Tecnología | Puerto host | Puerto contenedor | Endpoint / Acceso |
| --- | --- | --- | --- | --- |
| PostgreSQL Farmacia | PostgreSQL 16 (`pgcrypto`) | `5433` | `5432` | Solo TCP interno/tailnet autorizado; nunca como `postgres` desde apps |
| MCP Base de datos | Go + SDK oficial MCP + `pgx` | `8004` | `8004` | `POST/GET/DELETE /mcp` (Streamable HTTP) |
| MCP Marketing | TypeScript (Node.js) + `ml-kmeans` + `onnxruntime-node` | `8003` | `8003` | `POST/GET/DELETE /mcp` (Streamable HTTP) |

---

## 2. Paquete de datos y guía inicial de carga

El grupo acordó usar **`base_datos_robotin_Calificación`** (actualmente verificado en desarrollo con el paquete inicial **`base_datos_robotin_estudiantes_1`**). Cuando el auxiliar publique la actualización con los datos de práctica y soporte completos, se validará el diff del esquema antes de actualizar `db/roles.sql`.

### Archivos del auxiliar vs. archivos del grupo

| Origen | Carpeta / Archivo | Responsable | Uso |
| --- | --- | --- | --- |
| Auxiliar | `farmacia/00_crear_base.sql` | Diego (ejecución) | Elimina y recrea la base `farmacia` con codificación UTF-8. |
| Auxiliar | `farmacia/01_esquema.sql` | Diego (ejecución) | Habilita `pgcrypto` en `public`, crea esquema `farmacia`, 14 tablas e índices. |
| Auxiliar | `farmacia/02_datos_ejemplo.sql` | Diego (ejecución) | Carga datos ficticios mediante `COPY ... FROM stdin` (requiere `psql`, no pgAdmin). |
| Auxiliar | `farmacia/03_verificar.sql` | Diego (ejecución) | Ejecuta 10 comprobaciones (`OK`/`FALLA`) de conteos, acentos y hashes bcrypt. |
| Grupo | `db/roles.sql` | Diego (#8) | Crea roles de aplicación sin privilegios de dueño, vistas por rol, `GRANT` y `REVOKE`. |

> **Regla de no acoplamiento:** Los valores observados en `02_datos_ejemplo.sql` (6,100 ventas, 8,862 detalles, 120 clientes, 19 productos, 12 enfermedades, rango `2025-06-01` a `2026-11-30`) sirven únicamente como referencia de verificación del paquete actual. Ningún servidor, vista ni modelo puede quemar conteos, fechas, nombres o IDs del ejemplo.

### Orden de carga local (instancia de prueba en puerto 5433)

1. Levantar un contenedor limpio de PostgreSQL 16 con volumen propio (para no sobrescribir una instancia estable):
   ```bash
   docker run -d --name farmacia-local \
     -e POSTGRES_PASSWORD=postgres \
     -p 5433:5432 \
     postgres:16
   ```
2. Ejecutar los scripts del auxiliar en orden estricto (desde la carpeta `farmacia/` del paquete):
   ```bash
   docker exec -i farmacia-local psql -U postgres < 00_crear_base.sql
   docker exec -i farmacia-local psql -U postgres -d farmacia < 01_esquema.sql
   docker exec -i farmacia-local psql -U postgres -d farmacia < 02_datos_ejemplo.sql
   docker exec -i farmacia-local psql -U postgres -d farmacia < 03_verificar.sql
   ```
3. Verificar que las 10 filas de `03_verificar.sql` devuelvan `resultado = OK` (`ventas`, `detalle_venta`, `clientes`, `productos`, `enfermedades`, `cliente 15`, `cliente 27`, `acentos`, `cuentas que inician sesión`, `contraseña incorrecta`).
4. A partir del issue **#8**, aplicar inmediatamente después `db/roles.sql` (y volver a aplicarlo cada vez que se recargue la base con un script nuevo del tutor en defensa).

---

## 3. Esquema `farmacia` (tablas y uso por módulo)

Todas las tablas pertenecen al esquema `farmacia` (creado por `01_esquema.sql`):

| Tabla | Llave primaria / claves | Columnas relevantes | Quién la consume (directa o por vista) |
| --- | --- | --- | --- |
| `laboratorio` | `laboratorio_id` | `nombre` (UNIQUE), `tipo` (`marca` \| `generico`) | Catálogo público/farmacéutico, BI/ML |
| `producto` | `producto_id` | `nombre`, `principio_activo`, `laboratorio_id` (FK), `presentacion`, `categoria`, `precio_venta`, `costo`, `requiere_receta` | Catálogo público (`sin costo`), farmacéutico, Medicina, Marketing, Fase 2 |
| `sucursal` | `sucursal_id` | `nombre` (UNIQUE), `region`, `fecha_apertura`, `estado` (`abierta` \| `cerrada`) | Todos los roles vía vistas, Citas (ID lógico), Fase 2 |
| `inventario` | `inventario_id` | `producto_id` (FK), `sucursal_id` (FK), `fecha`, `existencias` (`>= 0`), `UNIQUE (producto_id, sucursal_id, fecha)` | Base de datos (`vw_inventario_vigente` para Medicina/Marketing), Fase 2 |
| `cliente` | `cliente_id` | `nombre`, `genero`, `fecha_nacimiento`, `correo` (UNIQUE), `municipio`, `afiliado_lealtad`, `fecha_registro` | Gerente (solo análisis/vistas autorizadas), Fase 2 (`#19`) |
| `venta` | `venta_id` | `fecha`, `sucursal_id` (FK), `cliente_id` (FK nullable), `total` | Gerente, Marketing (RFM vía vista agregada), Fase 2 |
| `detalle_venta` | `detalle_id` | `venta_id` (FK), `producto_id` (FK), `cantidad`, `precio_unitario`, `descuento` | Gerente, Marketing (cálculo de montos sin duplicar), Reglas (`#18`) |
| `evento_sucursal` | `evento_id` | `sucursal_id` (FK), `tipo`, `fecha_inicio`, `fecha_fin`, `descripcion` | Gerente (solo lectura BI), Fase 2 (`#23`) |
| `abastecimiento` | `abastecimiento_id` | `laboratorio_id` (FK), `producto_id` (FK), `sucursal_id` (FK), `fecha_pedido`, `fecha_entrega`, `cantidad_pedida`, `cantidad_entregada`, `estado` | Gerente (solo lectura BI), Fase 2 (`#23`, `#32`) |
| `promocion` | `promocion_id` | `nombre`, `producto_id` (FK nullable), `categoria` (nullable), `sucursal_id` (FK nullable), `fecha_inicio`, `fecha_fin`, `descuento_pct` | Gerente, Marketing, Fase 2 |
| `reporte_epidemiologico` | `reporte_id` | `region`, `semana_inicio`, `casos_ira`, `UNIQUE (region, semana_inicio)` | Gerente (solo lectura BI), Fase 2 (`#23`) |
| `enfermedad` | `enfermedad_id` | `nombre` (UNIQUE), `origen` (`comun` \| `ficticia`), `sintomas`, `gravedad` | Farmacéutico y Gerente (referencia en Base de datos) |
| `producto_enfermedad` | `(producto_id, enfermedad_id)` | `producto_id` (FK), `enfermedad_id` (FK) | Farmacéutico y Gerente (referencia en Base de datos) |
| `usuario_app` | `usuario_id` | `usuario` (UNIQUE), `hash_contrasena`, `rol`, `cliente_id` (FK nullable), `sucursal_id` (FK nullable) | **Exclusivamente `robotin_auth`** vía `vw_auth_usuarios` para login |

> **Nota sobre `inventario`:** la tabla guarda fotos históricas semanales (no un único saldo actual). Consultar existencias sin filtrar el registro más reciente por `(producto_id, sucursal_id)` duplica las unidades. Base de datos resuelve esto en la vista `farmacia.vw_inventario_vigente`.

---

## 4. Matriz de identidades PostgreSQL y permisos (`db/roles.sql`)

### Principios de seguridad (Capa 3)

1. **Sin privilegios elevados:** ninguna identidad (`robotin_cliente`, `robotin_farmaceutico`, `robotin_gerente`, `robotin_auth`) es superusuario, creadora de roles/bases, ni propietaria (`OWNER`) de esquema o tablas.
2. **Sin acceso directo a tablas base:** se ejecuta `REVOKE ALL ON ALL TABLES IN SCHEMA farmacia FROM PUBLIC` y se otorgan permisos **`SELECT` únicamente sobre vistas explícitas** (`GRANT USAGE ON SCHEMA farmacia` + `GRANT SELECT ON farmacia.vw_*`).
3. **Solo lectura:** ninguna identidad tiene `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES` ni `TRIGGER`.
4. **Sin credenciales en SQL versionado:** `db/roles.sql` crea o actualiza los privilegios asumiendo que los usuarios/contraseñas se provisionan mediante variables o script de inicialización fuera del historial de Git.

### Identidades y alcance exacto

| Identidad PostgreSQL | Quién la usa | Vistas permitidas (`SELECT`) | Datos estrictamente bloqueados |
| --- | --- | --- | --- |
| `robotin_cliente` | MCP Base de datos cuando `rol=cliente` | `vw_catalogo_publico`, `vw_sucursales_publicas` | `costo`, `existencias` numéricas, `cliente`, `venta`, `detalle_venta`, `abastecimiento`, `promocion`, `reporte_epidemiologico`, `evento_sucursal`, `enfermedad`, `producto_enfermedad`, `usuario_app`. |
| `robotin_farmaceutico` | MCP Base de datos cuando `rol=farmaceutico` (incluye servicio Medicina) | `vw_catalogo_publico`, `vw_sucursales_publicas`, `vw_catalogo_farmaceutico`, `vw_inventario_vigente`, `vw_medicamentos_indicaciones` | `costo`, `cliente`, `venta`, `detalle_venta`, `abastecimiento`, `evento_sucursal`, `reporte_epidemiologico`, `usuario_app`. |
| `robotin_gerente` | MCP Base de datos cuando `rol=gerente` (incluye servicio Marketing) | Todas las anteriores + `vw_inventario_historico`, `vw_ventas_resumen`, `vw_detalle_ventas`, `vw_clientes_analisis`, `vw_marketing_clientes_rfm`, `vw_promociones`, `vw_abastecimiento`, `vw_eventos_sucursal`, `vw_reporte_epidemiologico` | `usuario_app` (nunca expone `hash_contrasena`) y cualquier escritura. |
| `robotin_auth` | Backend de Robotín **únicamente** en el inicio de sesión | `vw_auth_usuarios` | Todas las demás tablas y vistas de negocio. **Fuera** de los pools del MCP Base de datos. |

### Definición de vistas acordadas

| Vista | Columnas expuestas | Regla de negocio / privacidad |
| --- | --- | --- |
| `farmacia.vw_catalogo_publico` | `producto_id`, `nombre`, `principio_activo`, `presentacion`, `categoria`, `laboratorio`, `tipo_laboratorio`, `precio_venta`, `requiere_receta`, `disponible` (`boolean`) | `disponible = true` si la suma de `existencias` vigentes en sucursales abiertas es `> 0`; oculta `costo` y unidades exactas. |
| `farmacia.vw_sucursales_publicas` | `sucursal_id`, `nombre`, `region`, `estado` | Lista sucursales registradas sin datos operativos internos. |
| `farmacia.vw_catalogo_farmaceutico` | `producto_id`, `nombre`, `principio_activo`, `presentacion`, `categoria`, `laboratorio_id`, `laboratorio`, `tipo_laboratorio`, `precio_venta`, `requiere_receta` | Catálogo completo para consulta clínica/operativa sin `costo`, ventas ni clientes. |
| `farmacia.vw_inventario_vigente` | `producto_id`, `producto`, `principio_activo`, `presentacion`, `requiere_receta`, `sucursal_id`, `sucursal`, `region`, `estado_sucursal`, `fecha_vigencia`, `existencias` | Última fila por `(producto_id, sucursal_id)` usando `DISTINCT ON (i.producto_id, i.sucursal_id) ... ORDER BY i.producto_id, i.sucursal_id, i.fecha DESC`. |
| `farmacia.vw_medicamentos_indicaciones` | `enfermedad_id`, `enfermedad`, `origen`, `sintomas`, `gravedad`, `producto_id`, `producto`, `principio_activo`, `presentacion`, `requiere_receta` | Cruce `enfermedad` + `producto_enfermedad` + `producto`. |
| `farmacia.vw_inventario_historico` | `inventario_id`, `producto_id`, `producto`, `sucursal_id`, `sucursal`, `fecha`, `existencias` | Serie temporal completa de inventario (solo gerente). |
| `farmacia.vw_ventas_resumen` | `venta_id`, `fecha`, `sucursal_id`, `sucursal`, `region`, `cliente_id`, `total` | Encabezado de ventas sin PII directa del cliente. |
| `farmacia.vw_detalle_ventas` | `detalle_id`, `venta_id`, `fecha`, `sucursal_id`, `cliente_id`, `producto_id`, `producto`, `categoria`, `cantidad`, `precio_unitario`, `descuento`, `subtotal_linea`, `total_venta` | Línea de venta con `subtotal_linea = ROUND(cantidad * precio_unitario * (1 - descuento / 100.0), 2)`. |
| `farmacia.vw_clientes_analisis` | `cliente_id`, `genero`, `fecha_nacimiento`, `municipio`, `afiliado_lealtad`, `fecha_registro` | Excluye `nombre` y `correo` para que el clustering/ML no reciba PII. |
| `farmacia.vw_marketing_clientes_rfm` | `cliente_id`, `ultima_compra`, `frecuencia_ventas`, `monto_total`, `ticket_promedio`, `categoria_preferida`, `sucursal_habitual_id`, `sucursal_habitual`, `lineas_con_descuento`, `total_lineas`, `pct_uso_promocion`, `afiliado_lealtad`, `fecha_registro` | Una fila por `cliente_id` con compras identificadas (`cliente_id IS NOT NULL`). Evita duplicar `venta.total` al calcular montos sobre subconsultas agregadas y `COUNT(DISTINCT venta_id)`. |
| `farmacia.vw_promociones` | `promocion_id`, `nombre`, `producto_id`, `categoria`, `sucursal_id`, `fecha_inicio`, `fecha_fin`, `descuento_pct` | Promociones configuradas (solo gerente). |
| `farmacia.vw_abastecimiento` | `abastecimiento_id`, `laboratorio_id`, `laboratorio`, `producto_id`, `producto`, `sucursal_id`, `sucursal`, `fecha_pedido`, `fecha_entrega`, `cantidad_pedida`, `cantidad_entregada`, `estado` | Pedidos y entregas por laboratorio/sucursal (solo gerente). |
| `farmacia.vw_eventos_sucursal` | `evento_id`, `sucursal_id`, `sucursal`, `tipo`, `fecha_inicio`, `fecha_fin`, `descripcion` | Eventos operativos de sucursales (solo gerente). |
| `farmacia.vw_reporte_epidemiologico` | `reporte_id`, `region`, `semana_inicio`, `casos_ira` | Casos semanales de IRA por región (solo gerente). |
| `farmacia.vw_auth_usuarios` | `usuario_id`, `usuario`, `hash_contrasena`, `rol`, `cliente_id`, `sucursal_id` | Solo lectura para `robotin_auth`. No visible para ningún pool de MCP. |

---

## 5. Interfaz de inicio de sesión para Robotín (David)

1. **Conexión:** Robotín usa la cadena de conexión de `robotin_auth` desde entorno (`FARMACIA_AUTH_DATABASE_URL`, fuera de Git) apuntando al host Tailscale de PC2 y puerto `5433`.
2. **Consulta parametrizada:**
   ```sql
   SELECT usuario_id, usuario, hash_contrasena, rol, cliente_id, sucursal_id
   FROM farmacia.vw_auth_usuarios
   WHERE usuario = $1;
   ```
3. **Verificación en aplicación:** Robotín valida la contraseña ingresada contra `hash_contrasena` usando `bcrypt` en Python (compatible con los hashes `$2a$06$...` generados por `pgcrypto` `gen_salt('bf')`).
4. **Emisión de JWT:** Si coincide, Robotín firma el JWT HS256 (`iss = "robotin"`, expiración 5 min) con `sub = usuario`, `rol = rol`, y solo el claim de alcance correspondiente (`cliente_id` si `rol = 'cliente'`, `sucursal_id` si `rol = 'farmaceutico'`). Ante fallo de contraseña o usuario inexistente, devuelve el mismo mensaje genérico de autenticación fallida.
