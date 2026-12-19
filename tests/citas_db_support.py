"""Base PostgreSQL de prueba para Citas.

Las pruebas que la usan se omiten si no existe CITAS_TEST_ADMIN_URL, por ejemplo
postgresql://postgres:clave@127.0.0.1:55434/postgres. Cada clase crea una base
nueva, carga el esquema sustituto del paquete y aplica db/citas.sql.
"""

from __future__ import annotations

import os
import secrets
import unittest
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "tests" / "fixtures" / "citas_db" / "esquema_prueba.sql"
CITAS_SQL = ROOT / "db" / "citas.sql"
ADMIN_URL = os.environ.get("CITAS_TEST_ADMIN_URL")


def _with_db(url: str, dbname: str, user: str | None = None, password: str | None = None) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)[-1]
    if user:
        netloc = f"{user}:{password}@{netloc}"
    else:
        netloc = parts.netloc
    return urlunsplit((parts.scheme, netloc, f"/{dbname}", parts.query, parts.fragment))


class CitasDatabase:
    """Crea y elimina una base de prueba aislada."""

    def __init__(self) -> None:
        import psycopg

        self.psycopg = psycopg
        self.name = f"citas_test_{secrets.token_hex(4)}"
        self.app_password = secrets.token_urlsafe(12)
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{self.name}"')
        self.admin_url = _with_db(ADMIN_URL, self.name)
        with psycopg.connect(self.admin_url, autocommit=True) as conn:
            conn.execute(SCHEMA.read_text(encoding="utf-8"))
            conn.execute(CITAS_SQL.read_text(encoding="utf-8"))
            conn.execute(f"ALTER ROLE robotin_citas PASSWORD '{self.app_password}'")
            conn.execute(f'GRANT CONNECT ON DATABASE "{self.name}" TO robotin_citas')
            conn.execute(f"ALTER ROLE robotin_citas_reconciliador PASSWORD '{self.app_password}'")
            conn.execute(f'GRANT CONNECT ON DATABASE "{self.name}" TO robotin_citas_reconciliador')
        self.app_url = _with_db(ADMIN_URL, self.name, "robotin_citas", self.app_password)
        self.reconciliador_url = _with_db(ADMIN_URL, self.name, "robotin_citas_reconciliador", self.app_password)

    def admin(self):
        return self.psycopg.connect(self.admin_url, autocommit=True)

    def app(self):
        return self.psycopg.connect(self.app_url)

    def reset_citas(self) -> None:
        with self.admin() as conn:
            conn.execute("TRUNCATE agenda.cita, agenda.reconciliacion_calendar RESTART IDENTITY")

    def drop(self) -> None:
        with self.psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{self.name}" WITH (FORCE)')


def requires_database(cls):
    return unittest.skipUnless(ADMIN_URL, "Defina CITAS_TEST_ADMIN_URL para las pruebas con PostgreSQL")(cls)
