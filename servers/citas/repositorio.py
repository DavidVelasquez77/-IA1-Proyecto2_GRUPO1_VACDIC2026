"""Acceso a PostgreSQL Citas con el usuario robotin_citas y los claims en la sesión local."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .auth import Identidad
from .errores import CitasError
from .tiempo import Intervalo


# Estado del contrato MCP a partir de las columnas oficiales (estado activa/cancelada y asistio).
ESTADO_API = (
    "CASE WHEN c.estado = 'cancelada' THEN 'cancelada' WHEN c.asistio IS TRUE THEN 'atendida'"
    " WHEN c.asistio IS FALSE THEN 'no_asistio' ELSE 'confirmada' END AS estado"
)


def estado_db(estado: str) -> str:
    """confirmada, atendida y no_asistio se guardan como activa; cancelada se conserva."""
    return "cancelada" if estado == "cancelada" else "activa"


class Repositorio:
    def __init__(self, url: str, statement_timeout_ms: int = 15000, lock_timeout_ms: int = 5000) -> None:
        self.url = url
        self.statement_timeout_ms = statement_timeout_ms
        self.lock_timeout_ms = lock_timeout_ms

    @contextmanager
    def transaccion(self, identidad: Identidad) -> Iterator[Transaccion]:
        """Abre una transacción con los claims verificados; RLS los lee con current_setting."""
        try:
            conn = psycopg.connect(self.url, connect_timeout=5, row_factory=dict_row)
        except psycopg.OperationalError:
            raise CitasError("DB_UNAVAILABLE") from None
        try:
            with conn.transaction():
                conn.execute(
                    "SELECT set_config('robotin.rol', %s, true), set_config('robotin.cliente_id', %s, true),"
                    " set_config('robotin.sucursal_id', %s, true), set_config('statement_timeout', %s, true),"
                    " set_config('lock_timeout', %s, true)",
                    (
                        identidad.rol,
                        str(identidad.cliente_id or ""),
                        str(identidad.sucursal_id or ""),
                        f"{self.statement_timeout_ms}ms",
                        f"{self.lock_timeout_ms}ms",
                    ),
                )
                yield Transaccion(conn)
        except psycopg.errors.LockNotAvailable:
            raise CitasError("DB_UNAVAILABLE", "Hay otra reserva en curso para esa sucursal y día. Intente de nuevo.") from None
        except psycopg.OperationalError:
            raise CitasError("DB_UNAVAILABLE") from None
        finally:
            conn.close()


class Transaccion:
    def __init__(self, conn: psycopg.Connection) -> None:
        self.conn = conn

    def _todos(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return self.conn.execute(sql, params).fetchall()

    def _uno(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        return self.conn.execute(sql, params).fetchone()

    # Catálogo
    def servicios(self) -> list[dict[str, Any]]:
        return self._todos(
            "SELECT servicio_id, nombre, duracion_min, plazo_cancelacion_horas FROM agenda.servicio ORDER BY servicio_id"
        )

    def sucursales_de_servicios(self) -> list[dict[str, Any]]:
        return self._todos(
            "SELECT DISTINCT servicio_id, sucursal_id, sucursal_nombre FROM agenda.horario_atencion"
            " ORDER BY servicio_id, sucursal_id"
        )

    def horarios(self) -> list[dict[str, Any]]:
        return self._todos(
            "SELECT servicio_id, sucursal_id, sucursal_nombre, dia_semana, hora_inicio, hora_fin"
            " FROM agenda.horario_atencion ORDER BY servicio_id, sucursal_id, dia_semana, hora_inicio"
        )

    def resolver_servicio(self, texto: str) -> dict[str, Any] | None:
        return self._uno(
            "SELECT servicio_id, nombre, duracion_min, plazo_cancelacion_horas FROM agenda.servicio"
            " WHERE servicio_id = %s OR lower(nombre) = lower(%s) ORDER BY servicio_id <> %s LIMIT 1",
            (texto, texto, texto),
        )

    def resolver_sucursal(self, texto: str, servicio_id: str | None = None) -> dict[str, Any] | None:
        filtro = " AND servicio_id = %s" if servicio_id else ""
        extra: tuple[Any, ...] = (servicio_id,) if servicio_id else ()
        if texto.isdigit():
            return self._uno(
                "SELECT sucursal_id, min(sucursal_nombre) AS sucursal_nombre FROM agenda.horario_atencion"
                f" WHERE sucursal_id = %s{filtro} GROUP BY sucursal_id",
                (int(texto), *extra),
            )
        return self._uno(
            "SELECT sucursal_id, min(sucursal_nombre) AS sucursal_nombre FROM agenda.horario_atencion"
            f" WHERE lower(sucursal_nombre) = lower(%s){filtro} GROUP BY sucursal_id ORDER BY sucursal_id LIMIT 1",
            (texto, *extra),
        )

    def bloques(self, servicio_id: str, sucursal_id: int, dia_semana: int) -> list[tuple[time, time]]:
        filas = self._todos(
            "SELECT hora_inicio, hora_fin FROM agenda.horario_atencion"
            " WHERE servicio_id = %s AND sucursal_id = %s AND dia_semana = %s ORDER BY hora_inicio",
            (servicio_id, sucursal_id, dia_semana),
        )
        return [(f["hora_inicio"], f["hora_fin"]) for f in filas]

    def calendarios(self, sucursal_id: int) -> list[str]:
        filas = self._todos(
            "SELECT DISTINCT calendario_google FROM agenda.horario_atencion WHERE sucursal_id = %s ORDER BY 1",
            (sucursal_id,),
        )
        return [f["calendario_google"] for f in filas]

    # Citas
    def ocupacion(self, sucursal_id: int, desde: datetime, hasta: datetime) -> list[Intervalo]:
        """Intervalos activos de toda la sucursal, sin datos de clientes (función SECURITY DEFINER)."""
        filas = self._todos("SELECT inicio, fin FROM agenda.ocupacion_sucursal(%s, %s, %s)", (sucursal_id, desde, hasta))
        return [(f["inicio"], f["fin"]) for f in filas]

    def citas_futuras_propias(self, desde: datetime) -> list[dict[str, Any]]:
        """RLS limita la consulta al cliente_id del JWT."""
        return self._todos(
            "SELECT c.cita_id, c.servicio_id, c.sucursal_id, c.inicio, c.fin, " + ESTADO_API + ","
            " (SELECT min(h.sucursal_nombre) FROM agenda.horario_atencion h WHERE h.sucursal_id = c.sucursal_id)"
            " AS sucursal_nombre FROM agenda.cita c"
            " WHERE c.estado = 'activa' AND c.asistio IS NULL AND c.inicio >= %s ORDER BY c.inicio, c.cita_id",
            (desde,),
        )

    def agenda(self, sucursal_id: int, desde: datetime, hasta: datetime) -> list[dict[str, Any]]:
        """RLS limita al farmacéutico a su sucursal; el gerente lee todas."""
        return self._todos(
            "SELECT c.cita_id, c.cliente_id, c.servicio_id, c.inicio, c.fin, " + ESTADO_API + ", c.asistio"
            " FROM agenda.cita c WHERE c.sucursal_id = %s AND c.inicio >= %s AND c.inicio < %s"
            " ORDER BY c.inicio, c.cita_id",
            (sucursal_id, desde, hasta),
        )

    # Escrituras
    def bloquear_dia(self, sucursal_id: int, dia: date) -> None:
        """Serializa reservas de la misma sucursal y día; se libera al terminar la transacción."""
        self.conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (sucursal_id, dia.toordinal()))

    def siguiente_cita_id(self) -> int:
        fila = self._uno("SELECT nextval(pg_get_serial_sequence('agenda.cita', 'cita_id')) AS id")
        return int(fila["id"])

    def calendario_de(self, servicio_id: str, sucursal_id: int) -> str:
        fila = self._uno(
            "SELECT min(calendario_google) AS calendario FROM agenda.horario_atencion"
            " WHERE servicio_id = %s AND sucursal_id = %s",
            (servicio_id, sucursal_id),
        )
        return fila["calendario"]

    def insertar_cita(self, cita: dict[str, Any]) -> None:
        """La exclusión gist es la garantía final; un choque concurrente se informa como horario ocupado."""
        try:
            with self.conn.transaction():
                self.conn.execute(
                    "INSERT INTO agenda.cita (cita_id, cliente_id, sucursal_id, servicio_id, inicio, fin, estado,"
                    " google_event_id, creada_por) VALUES (%(cita_id)s, %(cliente_id)s, %(sucursal_id)s,"
                    " %(servicio_id)s, %(inicio)s, %(fin)s, 'activa', %(google_event_id)s, %(creada_por)s)",
                    cita,
                )
        except (psycopg.errors.ExclusionViolation, psycopg.errors.DeadlockDetected):
            raise CitasError("HORARIO_NO_DISPONIBLE", campo="inicio") from None

    def cita_para_cambio(self, cita_id: int) -> dict[str, Any] | None:
        """Bloquea la fila; RLS oculta citas ajenas o de otra sucursal."""
        return self._uno(
            "SELECT c.cita_id, c.cliente_id, c.sucursal_id, c.servicio_id, c.inicio, c.fin, " + ESTADO_API + ", c.asistio,"
            " c.google_event_id, s.plazo_cancelacion_horas FROM agenda.cita c"
            " JOIN agenda.servicio s USING (servicio_id) WHERE c.cita_id = %s FOR UPDATE OF c",
            (cita_id,),
        )

    def actualizar_cita(self, cita_id: int, estado: str, asistio: bool | None) -> None:
        self.conn.execute(
            "UPDATE agenda.cita SET estado = %s, asistio = %s WHERE cita_id = %s", (estado_db(estado), asistio, cita_id)
        )

    def registrar_reconciliacion(self, cita_id: int | None, evento: str | None, operacion: str, detalle: str,
                                 calendario: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO agenda.reconciliacion_calendar (cita_id, google_event_id, operacion, detalle, calendario_google)"
            " VALUES (%s, %s, %s, %s, %s)",
            (cita_id, evento, operacion, detalle, calendario),
        )

    def cita_visible(self, cita_id: int) -> bool:
        return self._uno("SELECT 1 AS existe FROM agenda.cita WHERE cita_id = %s", (cita_id,)) is not None
