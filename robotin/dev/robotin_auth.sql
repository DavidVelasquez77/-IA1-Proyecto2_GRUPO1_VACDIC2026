\set ON_ERROR_STOP on
\if :{?auth_password}
\else
  \echo 'Falta definir auth_password con psql -v auth_password=...'
  \quit 3
\endif

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'robotin_auth') THEN
    CREATE ROLE robotin_auth LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
  END IF;
END
$$;
ALTER ROLE robotin_auth PASSWORD :'auth_password';
GRANT CONNECT ON DATABASE farmacia TO robotin_auth;
GRANT USAGE ON SCHEMA farmacia TO robotin_auth;
CREATE OR REPLACE VIEW farmacia.vw_auth_usuarios AS
SELECT usuario_id, usuario, hash_contrasena, rol, cliente_id, sucursal_id
FROM farmacia.usuario_app;
REVOKE SELECT (usuario_id, usuario, hash_contrasena, rol, cliente_id, sucursal_id)
  ON TABLE farmacia.usuario_app FROM robotin_auth;
GRANT SELECT ON farmacia.vw_auth_usuarios TO robotin_auth;
