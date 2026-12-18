"""Adaptadores de Google Calendar. En CI y pruebas se usa el simulado."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from .tiempo import Intervalo


class CalendarioError(Exception):
    """Google rechazó la operación o no respondió de forma definitiva."""


class CalendarioTimeout(CalendarioError):
    """Respuesta incierta: la operación pudo haberse aplicado en Google."""


class Calendario(Protocol):
    def freebusy(self, calendarios: list[str], desde: datetime, hasta: datetime) -> list[Intervalo]: ...


class CalendarioSimulado:
    """Calendario en memoria con bloques manuales e inyección de fallos."""

    def __init__(self) -> None:
        self.bloques: dict[str, list[Intervalo]] = {}
        self.fallas: set[str] = set()

    def bloquear(self, calendario: str, inicio: datetime, fin: datetime) -> None:
        self.bloques.setdefault(calendario, []).append((inicio, fin))

    def _revisar(self, operacion: str) -> None:
        if operacion in self.fallas:
            raise CalendarioError(f"fallo simulado en {operacion}")

    def freebusy(self, calendarios: list[str], desde: datetime, hasta: datetime) -> list[Intervalo]:
        self._revisar("freebusy")
        ocupados = [b for c in calendarios for b in self.bloques.get(c, [])]
        return sorted(b for b in ocupados if b[0] < hasta and desde < b[1])
