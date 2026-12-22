-- Seguridad y reglas de agenda para PostgreSQL Citas (#11).
-- Se aplica DESPUÉS de los scripts del paquete (citas/00 a 03) con la cuenta
-- administradora, sobre la base `citas`. Es idempotente: puede repetirse tras
-- recargar el paquete. No contiene contraseñas: la de robotin_citas se fija
-- fuera del repositorio con ALTER ROLE robotin_citas PASSWORD '...'.

CREATE EXTENSION IF NOT EXISTS btree_gist;

-- 1. Usuario de aplicación sin privilegios elevados ni propiedad de tablas.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'robotin_citas') THEN
        CREATE ROLE robotin_citas LOGIN;
    END IF;
END
$$;
ALTER ROLE robotin_citas NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

-- Rol del comando de reconciliación: ve todas las citas (BYPASSRLS) para cerrar
-- casos de cualquier cliente, pero solo puede cambiar el estado y resolver casos.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'robotin_citas_reconciliador') THEN
        CREATE ROLE robotin_citas_reconciliador LOGIN;
    END IF;
END
$$;
ALTER ROLE robotin_citas_reconciliador NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS;

-- 2. Integridad de la cita.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'cita_intervalo_valido') THEN
        ALTER TABLE agenda.cita ADD CONSTRAINT cita_intervalo_valido CHECK (fin > inicio);
    END IF;
    -- El paquete oficial fija estado IN ('activa', 'cancelada') y guarda la asistencia en
    -- asistio. El MCP expone confirmada/atendida/no_asistio a partir de esas dos columnas.
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'cita_estado_valido') THEN
        ALTER TABLE agenda.cita DROP CONSTRAINT cita_estado_valido;
    END IF;
    -- Dos citas activas de la misma sucursal no comparten ningún instante de [inicio, fin).
    -- Una cita cancelada deja de contar y libera el intervalo.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'cita_sin_traslape') THEN
        ALTER TABLE agenda.cita ADD CONSTRAINT cita_sin_traslape
            EXCLUDE USING gist (sucursal_id WITH =, tstzrange(inicio, fin, '[)') WITH &&)
            WHERE (estado <> 'cancelada');
    END IF;
END
$$;

-- 3. Casos pendientes de conciliar entre la base y Google Calendar.
CREATE TABLE IF NOT EXISTS agenda.reconciliacion_calendar (
    reconciliacion_id bigserial PRIMARY KEY,
    cita_id bigint,
    google_event_id text,
    operacion text NOT NULL CHECK (operacion IN ('alta', 'cancelacion', 'asistencia')),
    detalle text NOT NULL,
    creada_en timestamptz NOT NULL DEFAULT now(),
    resuelta_en timestamptz
);
-- Calendario del evento: permite resolver un alta revertida, que ya no tiene fila de cita.
ALTER TABLE agenda.reconciliacion_calendar ADD COLUMN IF NOT EXISTS calendario_google text;
-- Invitaciones por OAuth (#31): una invitación no confirmada queda como caso propio.
ALTER TABLE agenda.reconciliacion_calendar DROP CONSTRAINT IF EXISTS reconciliacion_calendar_operacion_check;
ALTER TABLE agenda.reconciliacion_calendar ADD CONSTRAINT reconciliacion_calendar_operacion_check
    CHECK (operacion IN ('alta', 'cancelacion', 'asistencia', 'invitacion'));

-- 4. Claims de la transacción. El servidor los fija con set_config(..., true)
--    a partir del JWT verificado; fuera de una transacción quedan vacíos.
CREATE OR REPLACE FUNCTION agenda.claim_rol() RETURNS text
    LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('robotin.rol', true), '') $$;
CREATE OR REPLACE FUNCTION agenda.claim_cliente_id() RETURNS integer
    LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('robotin.cliente_id', true), '')::integer $$;
CREATE OR REPLACE FUNCTION agenda.claim_sucursal_id() RETURNS integer
    LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('robotin.sucursal_id', true), '')::integer $$;

-- 5. Ocupación anónima de una sucursal. La disponibilidad necesita conocer los
--    intervalos ocupados por citas ajenas sin ver de quién son: la función
--    devuelve solo inicio y fin, y corre con los permisos de su dueño.
CREATE OR REPLACE FUNCTION agenda.ocupacion_sucursal(p_sucursal_id integer, p_desde timestamptz, p_hasta timestamptz)
    RETURNS TABLE (inicio timestamptz, fin timestamptz)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, agenda AS $$
    SELECT c.inicio, c.fin
    FROM agenda.cita c
    WHERE c.sucursal_id = p_sucursal_id
      AND c.estado <> 'cancelada'
      AND tstzrange(c.inicio, c.fin, '[)') && tstzrange(p_desde, p_hasta, '[)')
    ORDER BY c.inicio
$$;
REVOKE ALL ON FUNCTION agenda.ocupacion_sucursal(integer, timestamptz, timestamptz) FROM PUBLIC;

-- 6. Permisos mínimos.
REVOKE ALL ON SCHEMA agenda FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA agenda FROM PUBLIC, robotin_citas, robotin_citas_reconciliador;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA agenda FROM PUBLIC, robotin_citas, robotin_citas_reconciliador;
GRANT USAGE ON SCHEMA agenda TO robotin_citas;
GRANT SELECT ON agenda.servicio, agenda.horario_atencion TO robotin_citas;
GRANT SELECT, INSERT ON agenda.cita TO robotin_citas;
GRANT UPDATE (estado, asistio, google_event_id) ON agenda.cita TO robotin_citas;
GRANT INSERT ON agenda.reconciliacion_calendar TO robotin_citas;
GRANT EXECUTE ON FUNCTION agenda.claim_rol(), agenda.claim_cliente_id(), agenda.claim_sucursal_id() TO robotin_citas;
GRANT EXECUTE ON FUNCTION agenda.ocupacion_sucursal(integer, timestamptz, timestamptz) TO robotin_citas;
GRANT USAGE ON SCHEMA agenda TO robotin_citas_reconciliador;
GRANT SELECT ON agenda.servicio, agenda.horario_atencion, agenda.cita TO robotin_citas_reconciliador;
GRANT UPDATE (estado) ON agenda.cita TO robotin_citas_reconciliador;
GRANT SELECT ON agenda.reconciliacion_calendar TO robotin_citas_reconciliador;
GRANT UPDATE (resuelta_en, detalle) ON agenda.reconciliacion_calendar TO robotin_citas_reconciliador;
DO $$
BEGIN
    EXECUTE format('GRANT USAGE ON SEQUENCE %s TO robotin_citas', pg_get_serial_sequence('agenda.cita', 'cita_id'));
    EXECUTE format('GRANT USAGE ON SEQUENCE %s TO robotin_citas',
                   pg_get_serial_sequence('agenda.reconciliacion_calendar', 'reconciliacion_id'));
END
$$;

-- 7. Seguridad por fila. Cliente: sus citas. Farmacéutico: su sucursal.
--    Gerente: lectura de cualquier sucursal, sin INSERT ni UPDATE.
ALTER TABLE agenda.cita ENABLE ROW LEVEL SECURITY;
ALTER TABLE agenda.cita FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS cita_lectura ON agenda.cita;
CREATE POLICY cita_lectura ON agenda.cita FOR SELECT TO robotin_citas USING (
    (agenda.claim_rol() = 'cliente' AND cliente_id = agenda.claim_cliente_id())
    OR (agenda.claim_rol() = 'farmaceutico' AND sucursal_id = agenda.claim_sucursal_id())
    OR agenda.claim_rol() = 'gerente'
);

DROP POLICY IF EXISTS cita_alta ON agenda.cita;
CREATE POLICY cita_alta ON agenda.cita FOR INSERT TO robotin_citas WITH CHECK (
    (agenda.claim_rol() = 'cliente' AND cliente_id = agenda.claim_cliente_id())
    OR (agenda.claim_rol() = 'farmaceutico' AND sucursal_id = agenda.claim_sucursal_id())
);

DROP POLICY IF EXISTS cita_cambio ON agenda.cita;
CREATE POLICY cita_cambio ON agenda.cita FOR UPDATE TO robotin_citas
    USING (
        (agenda.claim_rol() = 'cliente' AND cliente_id = agenda.claim_cliente_id())
        OR (agenda.claim_rol() = 'farmaceutico' AND sucursal_id = agenda.claim_sucursal_id())
    )
    WITH CHECK (
        -- Un cliente solo puede cancelar su cita; la asistencia es del farmacéutico.
        (agenda.claim_rol() = 'cliente' AND cliente_id = agenda.claim_cliente_id()
            AND estado = 'cancelada' AND asistio IS NULL)
        OR (agenda.claim_rol() = 'farmaceutico' AND sucursal_id = agenda.claim_sucursal_id())
    );
