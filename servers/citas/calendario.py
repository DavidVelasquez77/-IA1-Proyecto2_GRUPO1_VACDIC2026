"""Adaptadores de Google Calendar. En CI y pruebas se usa el simulado."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from .tiempo import Intervalo

_BASE32HEX = "0123456789abcdefghijklmnopqrstuv"


class CalendarioError(Exception):
    """Google rechazó la operación o no respondió de forma definitiva."""


class CalendarioTimeout(CalendarioError):
    """Respuesta incierta: la operación pudo haberse aplicado en Google."""


def evento_id(cita_id: int) -> str:
    """ID determinista y válido para Google (solo 0-9 y a-v): robotincita + cita_id en base32hex."""
    digitos = ""
    valor = cita_id
    while True:
        valor, resto = divmod(valor, 32)
        digitos = _BASE32HEX[resto] + digitos
        if valor == 0:
            break
    return f"robotincita{digitos}"


class Calendario(Protocol):
    def freebusy(self, calendarios: list[str], desde: datetime, hasta: datetime) -> list[Intervalo]: ...

    def insertar(self, calendario: str, evento: str, inicio: datetime, fin: datetime, titulo: str,
                 privado: dict[str, str]) -> None: ...

    def obtener(self, calendario: str, evento: str) -> dict[str, Any] | None: ...

    def eliminar(self, calendario: str, evento: str) -> None:
        """Si el evento ya no existe (404/410) se considera eliminado."""

    def actualizar_privado(self, calendario: str, evento: str, privado: dict[str, str]) -> None: ...


class Invitador(Protocol):
    """Calendario capaz de invitar (OAuth de usuario o simulado)."""

    def invitar(self, calendario: str, evento: str, correo: str, recordatorio_min: int) -> None:
        """Deja al correo como único asistente con su recordatorio; repetirlo no duplica la invitación."""

    def invitados(self, calendario: str, evento: str) -> list[str] | None:
        """Correos invitados en minúsculas, o None si el evento no existe."""


class CalendarioSimulado:
    """Calendario en memoria con bloques manuales e inyección de fallos.

    `fallas` contiene operaciones que fallan de forma definitiva y `timeouts` las que
    responden de forma incierta. Con `aplicar_antes_de_timeout` la operación sí se aplica.
    """

    def __init__(self) -> None:
        self.bloques: dict[str, list[Intervalo]] = {}
        self.eventos: dict[tuple[str, str], dict[str, Any]] = {}
        self.fallas: set[str] = set()
        self.timeouts: set[str] = set()
        self.aplicar_antes_de_timeout = False
        self.llamadas: list[str] = []
        # Correos que Google habría enviado: (tipo, evento). Permite comprobar que no hay duplicados.
        self.correos_enviados: list[tuple[str, str]] = []

    def bloquear(self, calendario: str, inicio: datetime, fin: datetime) -> None:
        self.bloques.setdefault(calendario, []).append((inicio, fin))

    def _revisar(self, operacion: str) -> None:
        self.llamadas.append(operacion)
        if operacion in self.fallas:
            raise CalendarioError(f"fallo simulado en {operacion}")
        if operacion in self.timeouts and not self.aplicar_antes_de_timeout:
            raise CalendarioTimeout(f"timeout simulado en {operacion}")

    def _timeout_despues(self, operacion: str) -> None:
        if operacion in self.timeouts and self.aplicar_antes_de_timeout:
            raise CalendarioTimeout(f"timeout simulado en {operacion}")

    def freebusy(self, calendarios: list[str], desde: datetime, hasta: datetime) -> list[Intervalo]:
        self._revisar("freebusy")
        ocupados = [b for c in calendarios for b in self.bloques.get(c, [])]
        ocupados += [(e["inicio"], e["fin"]) for (c, _), e in self.eventos.items() if c in calendarios]
        return sorted(b for b in ocupados if b[0] < hasta and desde < b[1])

    def insertar(self, calendario: str, evento: str, inicio: datetime, fin: datetime, titulo: str,
                 privado: dict[str, str]) -> None:
        self._revisar("insertar")
        self.eventos[(calendario, evento)] = {"inicio": inicio, "fin": fin, "titulo": titulo, "privado": dict(privado)}
        self._timeout_despues("insertar")

    def obtener(self, calendario: str, evento: str) -> dict[str, Any] | None:
        self._revisar("obtener")
        return self.eventos.get((calendario, evento))

    def eliminar(self, calendario: str, evento: str) -> None:
        self._revisar("eliminar")
        anterior = self.eventos.pop((calendario, evento), None)
        if anterior and anterior.get("invitados"):
            self.correos_enviados.append(("cancelacion", evento))
        self._timeout_despues("eliminar")

    def actualizar_privado(self, calendario: str, evento: str, privado: dict[str, str]) -> None:
        self._revisar("actualizar")
        if (calendario, evento) not in self.eventos:
            raise CalendarioError("evento inexistente")
        self.eventos[(calendario, evento)]["privado"].update(privado)

    def invitar(self, calendario: str, evento: str, correo: str, recordatorio_min: int) -> None:
        self._revisar("invitar")
        datos = self.eventos.get((calendario, evento))
        if datos is None:
            raise CalendarioError("evento inexistente")
        correo = correo.lower()
        if correo not in datos.get("invitados", []):
            self.correos_enviados.append(("invitacion", evento))
        datos["invitados"] = [correo]
        datos["recordatorio_min"] = recordatorio_min
        self._timeout_despues("invitar")

    def invitados(self, calendario: str, evento: str) -> list[str] | None:
        self._revisar("invitados")
        datos = self.eventos.get((calendario, evento))
        return None if datos is None else list(datos.get("invitados", []))
