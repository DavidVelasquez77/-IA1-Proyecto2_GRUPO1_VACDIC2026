-- Proyecto 2 · Robotín · Issue #7 (RBT-M2-01)
-- Vista mínima de inventario vigente y rol de solo lectura para Medicina / Base de datos.
-- Sin contraseñas en el archivo: pasar -v farmaceutico_password='...' al ejecutar con psql.
-- Ejemplo:
--   psql -v ON_ERROR_STOP=1 -U postgres -d farmacia \
--     -v farmaceutico_password="$FARMACIA_FARMACEUTICO_PASSWORD" \
--     -f db/farmacia/inventario_minimo.sql
--
-- Nota: en el issue #8 (db/roles.sql) se completarán robotin_cliente, robotin_gerente,
-- robotin_auth y el resto de vistas autorizadas por rol.

\set ON_ERROR_STOP on
\if :{?farmaceutico_password}
\else
  \echo 'Falta definir farmaceutico_password con psql -v farmaceutico_password=...'
  \quit 3
\endif

BEGIN;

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

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'robotin_farmaceutico') THEN
        CREATE ROLE robotin_farmaceutico LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

ALTER ROLE robotin_farmaceutico
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    PASSWORD :'farmaceutico_password';

ALTER ROLE robotin_farmaceutico SET default_transaction_read_only = on;
ALTER ROLE robotin_farmaceutico SET search_path = farmacia;

REVOKE ALL ON SCHEMA farmacia FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA farmacia FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA farmacia FROM PUBLIC;

REVOKE ALL ON SCHEMA farmacia FROM robotin_farmaceutico;
REVOKE ALL ON ALL TABLES IN SCHEMA farmacia FROM robotin_farmaceutico;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA farmacia FROM robotin_farmaceutico;

GRANT USAGE ON SCHEMA farmacia TO robotin_farmaceutico;
GRANT SELECT ON farmacia.vw_inventario_vigente TO robotin_farmaceutico;

SELECT format('GRANT CONNECT ON DATABASE %I TO robotin_farmaceutico', current_database()) \gexec

COMMIT;
