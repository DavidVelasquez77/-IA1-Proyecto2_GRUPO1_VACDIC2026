-- Sustituto de prueba de citas/01_esquema.sql y 02_datos_ejemplo.sql del paquete
-- base_datos_robotin_Calificación, fiel al modelo entidad-relación de
-- docs/diagramas/06-modelo-entidad-relacion.png. Solo para pruebas y CI:
-- en PC3 se cargan los scripts del paquete y después db/citas.sql.
DROP SCHEMA IF EXISTS agenda CASCADE;
CREATE SCHEMA agenda;

CREATE TABLE agenda.servicio (
    servicio_id text PRIMARY KEY,
    nombre text NOT NULL,
    duracion_min integer NOT NULL CHECK (duracion_min > 0),
    plazo_cancelacion_horas integer NOT NULL CHECK (plazo_cancelacion_horas >= 0)
);

CREATE TABLE agenda.horario_atencion (
    servicio_id text NOT NULL REFERENCES agenda.servicio (servicio_id),
    sucursal_id integer NOT NULL,
    sucursal_nombre text NOT NULL,
    dia_semana integer NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    hora_inicio time NOT NULL,
    hora_fin time NOT NULL,
    calendario_google text NOT NULL,
    PRIMARY KEY (servicio_id, sucursal_id, dia_semana, hora_inicio)
);

CREATE TABLE agenda.cita (
    cita_id bigserial PRIMARY KEY,
    cliente_id integer NOT NULL,
    sucursal_id integer NOT NULL,
    servicio_id text NOT NULL REFERENCES agenda.servicio (servicio_id),
    inicio timestamptz NOT NULL,
    fin timestamptz NOT NULL,
    estado text NOT NULL DEFAULT 'activa' CHECK (estado IN ('activa', 'cancelada')),
    asistio boolean,
    google_event_id text UNIQUE,
    creada_en timestamptz NOT NULL DEFAULT now(),
    creada_por text NOT NULL CHECK (creada_por IN ('cliente', 'farmaceutico')),
    CHECK (fin > inicio)
);

INSERT INTO agenda.servicio VALUES
    ('toma_presion', 'Toma de presión arterial', 15, 2),
    ('consulta_nutricion', 'Consulta de nutrición', 30, 24);

-- Sucursal 1: lunes a sábado, 08:00-12:00 y 14:00-17:00. Sucursal 2: solo toma de presión, 09:00-13:00.
INSERT INTO agenda.horario_atencion
SELECT s.servicio_id, 1, 'Sucursal Demo Centro', d, h.inicio, h.fin, 'calendario-simulado-sucursal-1'
FROM agenda.servicio s, generate_series(1, 6) d,
     (VALUES (time '08:00', time '12:00'), (time '14:00', time '17:00')) h(inicio, fin);
INSERT INTO agenda.horario_atencion
SELECT 'toma_presion', 2, 'Sucursal Demo Norte', d, time '09:00', time '13:00', 'calendario-simulado-sucursal-2'
FROM generate_series(1, 6) d;
