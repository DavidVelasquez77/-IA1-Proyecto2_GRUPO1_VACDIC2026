"""Comando de reconciliación (contracts/citas.md §8): deja coherentes la base y Calendar.

Usa el rol robotin_citas_reconciliador (CITAS_RECONCILIACION_DATABASE_URL), que ve todas
las citas pero solo puede cambiar su estado y resolver casos. Ejemplo en PC3:
  python -m servers.citas.reconciliar            # procesa los casos abiertos
  python -m servers.citas.reconciliar --listar   # solo muestra los casos abiertos

Por caso abierto, según la operación:
  alta        cita activa con evento: resuelto. Cita activa sin evento: se vuelve a crear.
              Sin cita activa (alta revertida): se elimina el evento si apareció.
  cancelacion evento ausente y cita confirmada: se termina la cancelación local.
              Evento presente: la cancelación no ocurrió; la cita sigue confirmada.
  asistencia  se copia al evento el estado de asistencia guardado en la base.
  invitacion  cita confirmada con evento: se invita al cliente si aún no figura como asistente.
              Cita cancelada o sin evento: no se envía nada.
Un caso que no se puede resolver (Calendar caído) queda abierto para la siguiente corrida.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .calendario import Calendario, CalendarioError
from .correos import DirectorioCorreos
from .repositorio import ESTADO_API


@dataclass
class Resumen:
    resueltos: int = 0
    abiertos: int = 0


class Reconciliador:
    def __init__(self, url: str, calendario: Calendario, correos: DirectorioCorreos | None = None,
                 recordatorio_min: int = 60) -> None:
        self.url = url
        self.calendario = calendario
        self.correos = correos
        self.recordatorio_min = recordatorio_min

    def casos(self) -> list[dict[str, Any]]:
        with psycopg.connect(self.url, row_factory=dict_row) as conn:
            return conn.execute(
                "SELECT reconciliacion_id, cita_id, google_event_id, operacion, calendario_google, creada_en"
                " FROM agenda.reconciliacion_calendar WHERE resuelta_en IS NULL ORDER BY reconciliacion_id"
            ).fetchall()

    def ejecutar(self) -> Resumen:
        resumen = Resumen()
        for caso in self.casos():
            try:
                with psycopg.connect(self.url, row_factory=dict_row) as conn:
                    with conn.transaction():
                        detalle = self._resolver(conn, caso)
                        conn.execute(
                            "UPDATE agenda.reconciliacion_calendar SET resuelta_en = now(), detalle = detalle || ' | ' || %s"
                            " WHERE reconciliacion_id = %s",
                            (detalle, caso["reconciliacion_id"]),
                        )
                resumen.resueltos += 1
            except CalendarioError:
                resumen.abiertos += 1
        return resumen

    def _resolver(self, conn: psycopg.Connection, caso: dict[str, Any]) -> str:
        cita = None
        if caso["cita_id"] is not None:
            cita = conn.execute(
                "SELECT c.cita_id, c.cliente_id, c.servicio_id, c.sucursal_id, c.inicio, c.fin, " + ESTADO_API + ", c.google_event_id, s.nombre"
                " FROM agenda.cita c JOIN agenda.servicio s USING (servicio_id) WHERE c.cita_id = %s FOR UPDATE OF c",
                (caso["cita_id"],),
            ).fetchone()
        calendario = caso["calendario_google"] or (cita and self._calendario_de(conn, cita))
        evento = caso["google_event_id"] or (cita and cita["google_event_id"])
        if not calendario or not evento:
            return "sin calendario o evento: nada que comprobar"
        existe = self.calendario.obtener(calendario, evento) is not None

        if caso["operacion"] == "alta":
            if cita is None or cita["estado"] == "cancelada":
                if existe:
                    self.calendario.eliminar(calendario, evento)
                    return "evento huérfano eliminado"
                return "sin cita ni evento: coherente"
            if not existe:
                privado = {"cita_id": str(cita["cita_id"]), "servicio_id": cita["servicio_id"], "sucursal_id": str(cita["sucursal_id"])}
                self.calendario.insertar(calendario, evento, cita["inicio"], cita["fin"], f"Cita Robotín: {cita['nombre']}", privado)
                if cita["estado"] == "confirmada" and self.correos is not None:
                    return "evento recreado para la cita activa; " + self._invitar(calendario, evento, cita["cliente_id"])
                return "evento recreado para la cita activa"
            return "cita y evento coherentes"

        if caso["operacion"] == "cancelacion":
            if cita is not None and cita["estado"] == "confirmada" and not existe:
                conn.execute("UPDATE agenda.cita SET estado = 'cancelada' WHERE cita_id = %s", (cita["cita_id"],))
                return "cancelación local completada"
            if cita is not None and cita["estado"] == "cancelada" and existe:
                self.calendario.eliminar(calendario, evento)
                return "evento de cita cancelada eliminado"
            return "cita y evento coherentes"

        if caso["operacion"] == "asistencia" and cita is not None and existe:
            if cita["estado"] in ("atendida", "no_asistio"):
                self.calendario.actualizar_privado(calendario, evento, {"asistencia": cita["estado"]})
                return f"asistencia {cita['estado']} copiada al evento"
        if caso["operacion"] == "invitacion":
            if cita is None or cita["estado"] != "confirmada" or not existe:
                return "cita no activa o sin evento: no se invita"
            return self._invitar(calendario, evento, cita["cliente_id"])
        return "sin cambios necesarios"

    def _invitar(self, calendario: str, evento: str, cliente_id: int) -> str:
        """Invita sin duplicar; el texto devuelto nunca incluye el correo."""
        if self.correos is None:
            return "invitaciones desactivadas: sin cambios"
        correo = self.correos.correo_de(cliente_id)
        if not correo:
            return "cliente sin correo válido: no se invita"
        if correo.lower() in (self.calendario.invitados(calendario, evento) or []):
            return "invitación ya presente"
        self.calendario.invitar(calendario, evento, correo, self.recordatorio_min)
        return "invitación enviada"

    @staticmethod
    def _calendario_de(conn: psycopg.Connection, cita: dict[str, Any]) -> str | None:
        fila = conn.execute(
            "SELECT min(calendario_google) AS calendario FROM agenda.horario_atencion WHERE servicio_id = %s AND sucursal_id = %s",
            (cita["servicio_id"], cita["sucursal_id"]),
        ).fetchone()
        return fila["calendario"] if fila else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m servers.citas.reconciliar", description=__doc__.splitlines()[0])
    parser.add_argument("--listar", action="store_true", help="Solo lista los casos abiertos")
    args = parser.parse_args(argv)
    url = os.environ.get("CITAS_RECONCILIACION_DATABASE_URL")
    if not url:
        print("Defina CITAS_RECONCILIACION_DATABASE_URL (rol robotin_citas_reconciliador)", file=sys.stderr)
        return 2
    from .config import ConfigError, load_config
    from .server import crear_calendario, crear_directorio

    try:
        config = load_config({**os.environ, "CITAS_DATABASE_URL": url, "ROBOTIN_JWT_SECRET": "no-se-usa", "ALLOWED_ORIGINS": "-"})
    except ConfigError as error:
        print(f"Configuración incompleta: {error}", file=sys.stderr)
        return 2
    try:
        reconciliador = Reconciliador(url, crear_calendario(config), crear_directorio(config), config.recordatorio_min)
    except (OSError, ValueError) as error:
        print(f"No se pudo preparar la reconciliación: {error}", file=sys.stderr)
        return 2
    if args.listar:
        for caso in reconciliador.casos():
            print(f"{caso['reconciliacion_id']}\t{caso['operacion']}\tcita {caso['cita_id']}\t{caso['creada_en']:%Y-%m-%d %H:%M}")
        return 0
    resumen = reconciliador.ejecutar()
    print(f"Casos resueltos: {resumen.resueltos}. Siguen abiertos: {resumen.abiertos}.")
    return 0 if resumen.abiertos == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
