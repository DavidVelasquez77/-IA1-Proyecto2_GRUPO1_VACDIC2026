# QA · Matriz de permisos PostgreSQL, JWT y MCP (`#25` · `RBT-M5-02`)

**Fecha:** 22 de diciembre de 2026  
**Evidencia JSON completa:** [`evidencias/matriz-permisos-psql-y-mcp.json`](evidencias/matriz-permisos-psql-y-mcp.json)

---

## 1. Identidades de aplicación (mínimo privilegio)

Verificado directamente en `pg_roles` y `pg_class` sobre `farmacia-qa2`:
* `robotin_cliente`, `robotin_farmaceutico`, `robotin_gerente`, `robotin_auth`:
  * `superuser = false`, `createdb = false`, `createrole = false`, `bypassrls = false`.
  * **Objetos propiedad de roles de aplicación en `farmacia`: `0`.**

---

## 2. Resumen de matriz `psql` directa (33/33 checks `OK`)

| Rol | Permitido (verificado) | Denegado (verificado) |
| --- | --- | --- |
| `robotin_cliente` | `vw_catalogo_publico` (`19` filas, `disponible` `boolean`), `vw_sucursales_publicas` (`4` filas) | Columnas `costo` / `existencias`, `vw_ventas_resumen`, `vw_producto_costo`, `vw_inventario_vigente`, `vw_clientes_analisis`, `vw_auth_usuarios`, tabla `venta`, `DELETE` (`read-only`) |
| `robotin_farmaceutico` | `vw_catalogo_farmaceutico` (`19`), `vw_inventario_vigente` (`76`), `vw_medicamentos_indicaciones` (`17`) | Columna `costo`, `vw_producto_costo`, `vw_ventas_resumen`, `vw_clientes_analisis`, `vw_auth_usuarios`, `INSERT` (`read-only`) |
| `robotin_gerente` | `vw_producto_costo` (`19`), `vw_ventas_resumen` (`6100`), `vw_marketing_clientes_rfm` (`120`), `EXPLAIN` sin `ANALYZE` | `vw_auth_usuarios`, `usuario_app`, `DELETE` (`read-only`) |
| `robotin_auth` | `vw_auth_usuarios` (`5` cuentas para login) | `vw_catalogo_publico`, `vw_ventas_resumen`, `vw_producto_costo`, `usuario_app` |

---

## 3. Seguridad HTTP JWT y `Origin` (`:8004/mcp` y `:8003/mcp`)

| Prueba HTTP `POST /mcp` | Base de datos `:8004` | Marketing `:8003` |
| --- | ---: | ---: |
| Sin `Authorization` | `401` | `401` |
| Token alterado | `401` | `401` |
| Token expirado | `401` | `401` |
| Algoritmo inválido (`HS384`) | `401` | `401` |
| Emisor (`iss`) inválido | `401` | `401` |
| `Origin` no permitido (`http://evil.example`) | `403` | `403` |

---

## 4. Capacidades MCP verificadas por rol y QA cruzado de `productos_relacionados`

* **Base de datos MCP (`:8004/mcp`):**
  * `cliente`: `2` vistas visibles; denegado en `vw_ventas_resumen`, `vw_producto_costo` y `explicar_consulta` (`MCP error -32602: unknown tool`).
  * `farmaceutico`: `5` vistas visibles; lectura OK de `vw_inventario_vigente`; denegado en `vw_producto_costo` y `vw_clientes_analisis`.
  * `gerente`: `15` vistas visibles; `vw_producto_costo` devuelve `19` filas; `explicar_consulta` OK; `vw_auth_usuarios` denegado.
* **Marketing MCP (`:8003/mcp`):**
  * `cliente` y `farmaceutico`: únicamente `productos_relacionados` visible; `riesgo_abandono` y `evaluar_k` denegados.
  * `gerente`: `8` tools, `5` resources/templates y `3` prompts.
  * **QA de filtrado de recomendaciones (`#24`):**
    * En vivo con `cliente 15` (`pc2-final-002`, `2026-11-29`): `Multiversina` devuelve `["Suero oral"]` (OTC, disponible, sin `costo` ni `margen`, con `run_id` y `fecha_corte` visibles y nota comercial sin indicación médica).
    * En suite automatizada ([`package.validation.test.ts`](../../servers/marketing/tests/package.validation.test.ts)): `Antigripal` con `Pañuelos` (stock `0`) y `Jarabe` (`requiere_receta: true`) excluye ambos para `cliente` (`recomendaciones: []`, `filtrados_omitidos: 2`) antes de recortar a `n`, mientras `gerente` sí ve ambas reglas históricas.
