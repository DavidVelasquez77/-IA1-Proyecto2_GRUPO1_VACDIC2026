"""Permisos, RLS y exclusión de db/citas.sql probados con la identidad robotin_citas (#11)."""

import threading
import unittest

from citas_db_support import CITAS_SQL, CitasDatabase, requires_database

INSERT = """
INSERT INTO agenda.cita (cliente_id, sucursal_id, servicio_id, inicio, fin, estado, creada_por)
VALUES (%s, %s, %s, %s, %s, 'confirmada', 'prueba') RETURNING cita_id
"""


def claims(conn, rol, cliente_id=None, sucursal_id=None):
    conn.execute("SELECT set_config('robotin.rol', %s, true)", (rol,))
    conn.execute("SELECT set_config('robotin.cliente_id', %s, true)", (str(cliente_id or ""),))
    conn.execute("SELECT set_config('robotin.sucursal_id', %s, true)", (str(sucursal_id or ""),))


@requires_database
class CitasDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.errors = psycopg.errors
        cls.db = CitasDatabase()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.db.drop()

    def setUp(self) -> None:
        self.db.reset_citas()

    def seed(self, cliente_id, sucursal_id, inicio, fin, servicio="toma_presion", estado="confirmada"):
        with self.db.admin() as conn:
            return conn.execute(
                "INSERT INTO agenda.cita (cliente_id, sucursal_id, servicio_id, inicio, fin, estado, creada_por)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'semilla') RETURNING cita_id",
                (cliente_id, sucursal_id, servicio, inicio, fin, estado),
            ).fetchone()[0]

    def visible_ids(self, rol, cliente_id=None, sucursal_id=None):
        with self.db.app() as conn:
            claims(conn, rol, cliente_id, sucursal_id)
            return {row[0] for row in conn.execute("SELECT cita_id FROM agenda.cita")}

    def test_application_role_has_no_elevated_privileges(self) -> None:
        with self.db.admin() as conn:
            row = conn.execute(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname = 'robotin_citas'"
            ).fetchone()
            owners = {r[0] for r in conn.execute("SELECT tableowner FROM pg_tables WHERE schemaname = 'agenda'")}
        self.assertEqual(row, (False, False, False, False))
        self.assertNotIn("robotin_citas", owners)

    def test_reconciler_role_only_changes_state_and_cases(self) -> None:
        cita = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.db.admin() as conn:
            row = conn.execute(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname = 'robotin_citas_reconciliador'"
            ).fetchone()
        self.assertEqual(row, (False, False, False, True))
        with self.db.psycopg.connect(self.db.reconciliador_url) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM agenda.cita").fetchone()[0], 1)
            conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita,))
            conn.rollback()
            for sql in ("UPDATE agenda.cita SET cliente_id = 27", "DELETE FROM agenda.cita",
                        "INSERT INTO agenda.reconciliacion_calendar (operacion, detalle) VALUES ('alta', 'x')"):
                with self.assertRaises(self.db.psycopg.errors.InsufficientPrivilege, msg=sql):
                    conn.execute(sql)
                conn.rollback()

    def test_rls_scopes_rows_by_role(self) -> None:
        a = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        b = self.seed(27, 1, "2026-12-22 10:00-06", "2026-12-22 10:15-06")
        c = self.seed(27, 2, "2026-12-22 10:00-06", "2026-12-22 10:15-06")
        self.assertEqual(self.visible_ids("cliente", cliente_id=15), {a})
        self.assertEqual(self.visible_ids("farmaceutico", sucursal_id=1), {a, b})
        self.assertEqual(self.visible_ids("farmaceutico", sucursal_id=2), {c})
        self.assertEqual(self.visible_ids("gerente"), {a, b, c})
        self.assertEqual(self.visible_ids(""), set(), "Sin claims no se ve ninguna fila")

    def test_client_cannot_insert_for_another_client(self) -> None:
        with self.db.app() as conn:
            claims(conn, "cliente", cliente_id=15)
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute(INSERT, (27, 1, "toma_presion", "2026-12-22 11:00-06", "2026-12-22 11:15-06"))

    def test_pharmacist_and_manager_write_limits(self) -> None:
        with self.db.app() as conn:
            claims(conn, "farmaceutico", sucursal_id=2)
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute(INSERT, (27, 1, "toma_presion", "2026-12-22 11:00-06", "2026-12-22 11:15-06"))
        with self.db.app() as conn:
            claims(conn, "gerente")
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute(INSERT, (27, 1, "toma_presion", "2026-12-22 11:00-06", "2026-12-22 11:15-06"))
        cita = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.db.app() as conn:
            claims(conn, "gerente")
            updated = conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita,)).rowcount
        self.assertEqual(updated, 0, "Gerente no puede modificar citas")

    def test_client_can_only_cancel_own_appointment(self) -> None:
        cita = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.db.app() as conn:
            claims(conn, "cliente", cliente_id=27)
            self.assertEqual(conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita,)).rowcount, 0)
        with self.db.app() as conn:
            claims(conn, "cliente", cliente_id=15)
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute("UPDATE agenda.cita SET estado = 'atendida', asistio = true WHERE cita_id = %s", (cita,))
        with self.db.app() as conn:
            claims(conn, "cliente", cliente_id=15)
            self.assertEqual(conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita,)).rowcount, 1)

    def test_identity_columns_cannot_change_and_rows_cannot_be_deleted(self) -> None:
        cita = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.db.app() as conn:
            claims(conn, "farmaceutico", sucursal_id=1)
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute("UPDATE agenda.cita SET cliente_id = 27 WHERE cita_id = %s", (cita,))
        with self.db.app() as conn:
            claims(conn, "farmaceutico", sucursal_id=1)
            with self.assertRaises(self.errors.InsufficientPrivilege):
                conn.execute("DELETE FROM agenda.cita WHERE cita_id = %s", (cita,))

    def test_exclusion_allows_adjacent_and_rejects_overlap(self) -> None:
        self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        # Adyacente [09:15, 09:45): permitido. Otra sucursal a la misma hora: permitido.
        self.seed(27, 1, "2026-12-22 09:15-06", "2026-12-22 09:45-06", servicio="consulta_nutricion")
        self.seed(27, 2, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.assertRaises(self.errors.ExclusionViolation):
            # Otro servicio, misma sucursal e intervalo cruzado: rechazado.
            self.seed(30, 1, "2026-12-22 09:10-06", "2026-12-22 09:40-06", servicio="consulta_nutricion")

    def test_cancellation_frees_the_interval(self) -> None:
        cita = self.seed(15, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        with self.db.admin() as conn:
            conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita,))
        self.seed(27, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")

    def test_concurrent_overlapping_inserts_confirm_only_one(self) -> None:
        barrier = threading.Barrier(2)
        results: list[str] = []

        def book(cliente_id: int) -> None:
            with self.db.app() as conn:
                claims(conn, "cliente", cliente_id=cliente_id)
                barrier.wait()
                try:
                    conn.execute(INSERT, (cliente_id, 1, "toma_presion", "2026-12-22 09:00-06", "2026-12-22 09:15-06"))
                    conn.commit()
                    results.append("ok")
                except (self.errors.ExclusionViolation, self.errors.DeadlockDetected):
                    # Sin el lock del servidor, PostgreSQL puede resolver la carrera con
                    # un deadlock en el índice de exclusión. Igual se confirma una sola.
                    conn.rollback()
                    results.append("conflicto")
                except Exception as exc:  # noqa: BLE001 - se reporta en la aserción
                    results.append(f"inesperado: {type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=book, args=(cid,)) for cid in (15, 27)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(results), ["conflicto", "ok"])

    def test_anonymous_occupancy_for_availability(self) -> None:
        self.seed(27, 1, "2026-12-22 09:00-06", "2026-12-22 09:15-06")
        self.seed(27, 1, "2026-12-22 10:00-06", "2026-12-22 10:15-06", estado="cancelada")
        with self.db.app() as conn:
            claims(conn, "cliente", cliente_id=15)
            rows = conn.execute(
                "SELECT * FROM agenda.ocupacion_sucursal(1, '2026-12-22 00:00-06', '2026-12-23 00:00-06')"
            ).fetchall()
            self.assertEqual(conn.execute("SELECT count(*) FROM agenda.cita").fetchone()[0], 0)
        self.assertEqual(len(rows), 1, "Solo la cita activa ocupa; la cancelada no")
        self.assertEqual(len(rows[0]), 2, "Solo inicio y fin, sin identidad")

    def test_script_is_idempotent(self) -> None:
        with self.db.admin() as conn:
            conn.execute(CITAS_SQL.read_text(encoding="utf-8"))
            count = conn.execute(
                "SELECT count(*) FROM pg_constraint WHERE conname = 'cita_sin_traslape'"
            ).fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
