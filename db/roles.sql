-- Proyecto 2 · Robotín · Issue #8 (RBT-M2-04)
-- Roles, vistas y privilegios de solo lectura para la base de datos `farmacia`.
-- Reaplicable después de cargar 01_esquema.sql y 02_datos_ejemplo.sql (también sobre bases nuevas).
--
-- Sin contraseñas en el archivo versionado. Pasar las cuatro claves vía psql -v:
--   psql -v ON_ERROR_STOP=1 -U postgres -d farmacia \
--     -v cliente_password="$FARMACIA_CLIENTE_PASSWORD" \
--     -v farmaceutico_password="$FARMACIA_FARMACEUTICO_PASSWORD" \
--     -v gerente_password="$FARMACIA_GERENTE_PASSWORD" \
--     -v auth_password="$FARMACIA_AUTH_PASSWORD" \
--     -f db/roles.sql

\set ON_ERROR_STOP on
\if :{?cliente_password}
\else
  \echo 'Falta definir cliente_password con psql -v cliente_password=...'
  \quit 3
\endif
\if :{?farmaceutico_password}
\else
  \echo 'Falta definir farmaceutico_password con psql -v farmaceutico_password=...'
  \quit 3
\endif
\if :{?gerente_password}
\else
  \echo 'Falta definir gerente_password con psql -v gerente_password=...'
  \quit 3
\endif
\if :{?auth_password}
\else
  \echo 'Falta definir auth_password con psql -v auth_password=...'
  \quit 3
\endif

BEGIN;

-- =============================================================================
-- 1. Vistas autorizadas del esquema farmacia
-- =============================================================================

CREATE OR REPLACE VIEW farmacia.vw_inventario_vigente AS
SELECT DISTINCT ON (i.producto_id, i.sucursal_id)
    i.producto_id,
    p.nombre AS producto,
    p.principio_activo,
    p.presentacion,
    p.requiere_receta,
    i.sucursal_id,
    s.nombre AS sucursal,
    s.region,
    s.estado AS estado_sucursal,
    i.fecha AS fecha_vigencia,
    i.existencias
FROM farmacia.inventario i
JOIN farmacia.producto p ON p.producto_id = i.producto_id
JOIN farmacia.sucursal s ON s.sucursal_id = i.sucursal_id
ORDER BY i.producto_id, i.sucursal_id, i.fecha DESC, i.inventario_id DESC;

COMMENT ON VIEW farmacia.vw_inventario_vigente IS
  'Último registro vigente de existencias por (producto_id, sucursal_id), sin sumar histórico.';

CREATE OR REPLACE VIEW farmacia.vw_catalogo_publico AS
SELECT
    p.producto_id,
    p.nombre,
    p.principio_activo,
    p.presentacion,
    p.categoria,
    l.nombre AS laboratorio,
    l.tipo AS tipo_laboratorio,
    p.precio_venta,
    p.requiere_receta,
    (COALESCE(inv.total_abiertas, 0) > 0) AS disponible
FROM farmacia.producto p
JOIN farmacia.laboratorio l ON l.laboratorio_id = p.laboratorio_id
LEFT JOIN (
    SELECT
        producto_id,
        SUM(existencias) FILTER (WHERE estado_sucursal = 'abierta') AS total_abiertas
    FROM farmacia.vw_inventario_vigente
    GROUP BY producto_id
) inv ON inv.producto_id = p.producto_id;

COMMENT ON VIEW farmacia.vw_catalogo_publico IS
  'Catálogo público con disponibilidad booleana (sin costo ni existencias exactas).';

CREATE OR REPLACE VIEW farmacia.vw_sucursales_publicas AS
SELECT
    s.sucursal_id,
    s.nombre,
    s.region,
    s.estado
FROM farmacia.sucursal s;

COMMENT ON VIEW farmacia.vw_sucursales_publicas IS
  'Sucursales registradas con región y estado actual.';

CREATE OR REPLACE VIEW farmacia.vw_catalogo_farmaceutico AS
SELECT
    p.producto_id,
    p.nombre,
    p.principio_activo,
    p.presentacion,
    p.categoria,
    p.laboratorio_id,
    l.nombre AS laboratorio,
    l.tipo AS tipo_laboratorio,
    p.precio_venta,
    p.requiere_receta
FROM farmacia.producto p
JOIN farmacia.laboratorio l ON l.laboratorio_id = p.laboratorio_id;

COMMENT ON VIEW farmacia.vw_catalogo_farmaceutico IS
  'Catálogo farmacéutico completo sin costo, ventas ni datos de clientes.';

CREATE OR REPLACE VIEW farmacia.vw_producto_costo AS
SELECT
    p.producto_id,
    p.costo
FROM farmacia.producto p;

COMMENT ON VIEW farmacia.vw_producto_costo IS
  'Costo unitario por producto para análisis gerencial y margen en Reglas (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_medicamentos_indicaciones AS
SELECT
    e.enfermedad_id,
    e.nombre AS enfermedad,
    e.origen,
    e.sintomas,
    e.gravedad,
    p.producto_id,
    p.nombre AS producto,
    p.principio_activo,
    p.presentacion,
    p.requiere_receta
FROM farmacia.enfermedad e
JOIN farmacia.producto_enfermedad pe ON pe.enfermedad_id = e.enfermedad_id
JOIN farmacia.producto p ON p.producto_id = pe.producto_id;

COMMENT ON VIEW farmacia.vw_medicamentos_indicaciones IS
  'Relación de enfermedades y medicamentos indicados según el esquema base de Farmacia.';

CREATE OR REPLACE VIEW farmacia.vw_inventario_historico AS
SELECT
    i.inventario_id,
    i.producto_id,
    p.nombre AS producto,
    i.sucursal_id,
    s.nombre AS sucursal,
    i.fecha,
    i.existencias
FROM farmacia.inventario i
JOIN farmacia.producto p ON p.producto_id = i.producto_id
JOIN farmacia.sucursal s ON s.sucursal_id = i.sucursal_id;

COMMENT ON VIEW farmacia.vw_inventario_historico IS
  'Serie temporal completa de fotos de inventario (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_ventas_resumen AS
SELECT
    v.venta_id,
    v.fecha,
    v.sucursal_id,
    s.nombre AS sucursal,
    s.region,
    v.cliente_id,
    v.total
FROM farmacia.venta v
JOIN farmacia.sucursal s ON s.sucursal_id = v.sucursal_id;

COMMENT ON VIEW farmacia.vw_ventas_resumen IS
  'Encabezados de venta con sucursal y región, sin PII directa de clientes (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_detalle_ventas AS
SELECT
    dv.detalle_id,
    dv.venta_id,
    v.fecha,
    v.sucursal_id,
    v.cliente_id,
    dv.producto_id,
    p.nombre AS producto,
    p.categoria,
    dv.cantidad,
    dv.precio_unitario,
    dv.descuento,
    ROUND(dv.cantidad * dv.precio_unitario * (1 - dv.descuento / 100.0), 2) AS subtotal_linea,
    v.total AS total_venta
FROM farmacia.detalle_venta dv
JOIN farmacia.venta v ON v.venta_id = dv.venta_id
JOIN farmacia.producto p ON p.producto_id = dv.producto_id;

COMMENT ON VIEW farmacia.vw_detalle_ventas IS
  'Líneas de detalle de venta con subtotal neto por línea (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_clientes_analisis AS
SELECT
    c.cliente_id,
    c.genero,
    c.fecha_nacimiento,
    c.municipio,
    c.afiliado_lealtad,
    c.fecha_registro
FROM farmacia.cliente c;

COMMENT ON VIEW farmacia.vw_clientes_analisis IS
  'Atributos analíticos de clientes sin nombre ni correo (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_marketing_clientes_rfm AS
WITH lineas_cli AS (
    SELECT
        v.cliente_id,
        v.venta_id,
        v.fecha,
        v.sucursal_id,
        p.categoria,
        dv.cantidad,
        (dv.cantidad * dv.precio_unitario * (1 - dv.descuento / 100.0)) AS importe_neto,
        (dv.descuento > 0) AS con_descuento
    FROM farmacia.venta v
    JOIN farmacia.detalle_venta dv ON dv.venta_id = v.venta_id
    JOIN farmacia.producto p ON p.producto_id = dv.producto_id
    WHERE v.cliente_id IS NOT NULL
),
agg_cli AS (
    SELECT
        cliente_id,
        MAX(fecha)::date AS ultima_compra,
        COUNT(DISTINCT venta_id) AS frecuencia_ventas,
        ROUND(SUM(importe_neto), 2) AS monto_total,
        COUNT(*) FILTER (WHERE con_descuento) AS lineas_con_descuento,
        COUNT(*) AS total_lineas
    FROM lineas_cli
    GROUP BY cliente_id
),
cat_pref AS (
    SELECT DISTINCT ON (cliente_id)
        cliente_id,
        categoria AS categoria_preferida
    FROM (
        SELECT
            cliente_id,
            categoria,
            SUM(cantidad) AS unidades,
            MAX(fecha) AS ultima_fecha_cat
        FROM lineas_cli
        GROUP BY cliente_id, categoria
    ) t
    ORDER BY cliente_id, unidades DESC, ultima_fecha_cat DESC, categoria ASC
),
suc_pref AS (
    SELECT DISTINCT ON (cliente_id)
        cliente_id,
        sucursal_id AS sucursal_habitual_id
    FROM (
        SELECT
            cliente_id,
            sucursal_id,
            COUNT(DISTINCT venta_id) AS visitas,
            MAX(fecha) AS ultima_fecha_suc
        FROM lineas_cli
        GROUP BY cliente_id, sucursal_id
    ) t
    ORDER BY cliente_id, visitas DESC, ultima_fecha_suc DESC, sucursal_id ASC
)
SELECT
    a.cliente_id,
    a.ultima_compra,
    a.frecuencia_ventas,
    a.monto_total,
    ROUND(a.monto_total / NULLIF(a.frecuencia_ventas, 0), 2) AS ticket_promedio,
    cp.categoria_preferida,
    sp.sucursal_habitual_id,
    s.nombre AS sucursal_habitual,
    a.lineas_con_descuento,
    a.total_lineas,
    ROUND(a.lineas_con_descuento::numeric / NULLIF(a.total_lineas, 0), 4) AS pct_uso_promocion,
    c.afiliado_lealtad,
    c.fecha_registro
FROM agg_cli a
JOIN farmacia.cliente c ON c.cliente_id = a.cliente_id
LEFT JOIN cat_pref cp ON cp.cliente_id = a.cliente_id
LEFT JOIN suc_pref sp ON sp.cliente_id = a.cliente_id
LEFT JOIN farmacia.sucursal s ON s.sucursal_id = sp.sucursal_habitual_id;

COMMENT ON VIEW farmacia.vw_marketing_clientes_rfm IS
  'Agregados RFM por cliente identificado sin PII ni duplicación de venta.total (solo gerente/Marketing).';

CREATE OR REPLACE VIEW farmacia.vw_promociones AS
SELECT
    promocion_id,
    nombre,
    producto_id,
    categoria,
    sucursal_id,
    fecha_inicio,
    fecha_fin,
    descuento_pct
FROM farmacia.promocion;

COMMENT ON VIEW farmacia.vw_promociones IS
  'Promociones configuradas por producto, categoría y sucursal (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_abastecimiento AS
SELECT
    a.abastecimiento_id,
    a.laboratorio_id,
    l.nombre AS laboratorio,
    a.producto_id,
    p.nombre AS producto,
    a.sucursal_id,
    s.nombre AS sucursal,
    a.fecha_pedido,
    a.fecha_entrega,
    a.cantidad_pedida,
    a.cantidad_entregada,
    a.estado
FROM farmacia.abastecimiento a
JOIN farmacia.laboratorio l ON l.laboratorio_id = a.laboratorio_id
JOIN farmacia.producto p ON p.producto_id = a.producto_id
JOIN farmacia.sucursal s ON s.sucursal_id = a.sucursal_id;

COMMENT ON VIEW farmacia.vw_abastecimiento IS
  'Pedidos y entregas de abastecimiento por laboratorio y sucursal (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_eventos_sucursal AS
SELECT
    es.evento_id,
    es.sucursal_id,
    s.nombre AS sucursal,
    es.tipo,
    es.fecha_inicio,
    es.fecha_fin,
    es.descripcion
FROM farmacia.evento_sucursal es
JOIN farmacia.sucursal s ON s.sucursal_id = es.sucursal_id;

COMMENT ON VIEW farmacia.vw_eventos_sucursal IS
  'Eventos operativos de sucursales (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_reporte_epidemiologico AS
SELECT
    reporte_id,
    region,
    semana_inicio,
    casos_ira
FROM farmacia.reporte_epidemiologico;

COMMENT ON VIEW farmacia.vw_reporte_epidemiologico IS
  'Casos semanales de infecciones respiratorias agudas por región (solo gerente).';

CREATE OR REPLACE VIEW farmacia.vw_auth_usuarios AS
SELECT
    usuario_id,
    usuario,
    hash_contrasena,
    rol,
    cliente_id,
    sucursal_id
FROM farmacia.usuario_app;

COMMENT ON VIEW farmacia.vw_auth_usuarios IS
  'Vista exclusiva para login de Robotín con robotin_auth; fuera de los pools del MCP.';

-- =============================================================================
-- 2. Creación / actualización de las 4 identidades (mínimo privilegio)
-- =============================================================================

DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['robotin_cliente', 'robotin_farmaceutico', 'robotin_gerente', 'robotin_auth']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', r);
        END IF;
    END LOOP;
END
$$;

ALTER ROLE robotin_cliente
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    PASSWORD :'cliente_password';
ALTER ROLE robotin_cliente SET default_transaction_read_only = on;
ALTER ROLE robotin_cliente SET search_path = farmacia;

ALTER ROLE robotin_farmaceutico
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    PASSWORD :'farmaceutico_password';
ALTER ROLE robotin_farmaceutico SET default_transaction_read_only = on;
ALTER ROLE robotin_farmaceutico SET search_path = farmacia;

ALTER ROLE robotin_gerente
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    PASSWORD :'gerente_password';
ALTER ROLE robotin_gerente SET default_transaction_read_only = on;
ALTER ROLE robotin_gerente SET search_path = farmacia;

ALTER ROLE robotin_auth
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    PASSWORD :'auth_password';
ALTER ROLE robotin_auth SET default_transaction_read_only = on;
ALTER ROLE robotin_auth SET search_path = farmacia;

-- =============================================================================
-- 3. Limpieza de privilegios previos y permisos explícitos por vista
-- =============================================================================

REVOKE ALL ON SCHEMA farmacia FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA farmacia FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA farmacia FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA farmacia FROM PUBLIC;

REVOKE CREATE ON SCHEMA public FROM robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;

REVOKE ALL ON SCHEMA farmacia FROM robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;
REVOKE ALL ON ALL TABLES IN SCHEMA farmacia FROM robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA farmacia FROM robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA farmacia FROM robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;

SELECT format('GRANT CONNECT ON DATABASE %I TO robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth', current_database()) \gexec

GRANT USAGE ON SCHEMA farmacia TO robotin_cliente, robotin_farmaceutico, robotin_gerente, robotin_auth;

-- robotin_cliente: únicamente catálogo público (disponibilidad booleana) y sucursales
GRANT SELECT ON
    farmacia.vw_catalogo_publico,
    farmacia.vw_sucursales_publicas
TO robotin_cliente;

-- robotin_farmaceutico: catálogo farmacéutico, medicamentos e inventario vigente
GRANT SELECT ON
    farmacia.vw_catalogo_publico,
    farmacia.vw_sucursales_publicas,
    farmacia.vw_catalogo_farmaceutico,
    farmacia.vw_inventario_vigente,
    farmacia.vw_medicamentos_indicaciones
TO robotin_farmaceutico;

-- robotin_gerente: todas las vistas operativas y analíticas (sin usuario_app / vw_auth_usuarios)
GRANT SELECT ON
    farmacia.vw_catalogo_publico,
    farmacia.vw_sucursales_publicas,
    farmacia.vw_catalogo_farmaceutico,
    farmacia.vw_producto_costo,
    farmacia.vw_inventario_vigente,
    farmacia.vw_medicamentos_indicaciones,
    farmacia.vw_inventario_historico,
    farmacia.vw_ventas_resumen,
    farmacia.vw_detalle_ventas,
    farmacia.vw_clientes_analisis,
    farmacia.vw_marketing_clientes_rfm,
    farmacia.vw_promociones,
    farmacia.vw_abastecimiento,
    farmacia.vw_eventos_sucursal,
    farmacia.vw_reporte_epidemiologico
TO robotin_gerente;

-- robotin_auth: exclusivamente login de Robotín
GRANT SELECT ON farmacia.vw_auth_usuarios TO robotin_auth;

COMMIT;
