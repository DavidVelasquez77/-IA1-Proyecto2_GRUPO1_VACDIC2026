"""Adaptador de Google Calendar con OAuth de usuario (cuenta de prueba del grupo).

Una cuenta de servicio no puede invitar asistentes sin delegación de dominio; por eso
las invitaciones usan el token de una cuenta de prueba que autorizó la app una vez con
`python -m servers.citas.oauth_autorizar`. El archivo del token vive fuera del repositorio
(CITAS_OAUTH_TOKEN_FILE) y nunca se imprime.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

import httpx

from .calendario import CalendarioError
from .calendario_google import TOKEN_URL, CalendarioGoogle

# Mínimo acceso: eventos de los calendarios compartidos y consulta de ocupación.
ALCANCES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
)
MAX_RECORDATORIO_MIN = 40320  # límite de Google: 4 semanas


def cuerpo_invitacion(correo: str, recordatorio_min: int) -> dict[str, Any]:
    """Asistente único y recordatorio por correo y emergente con la misma anticipación."""
    return {
        "attendees": [{"email": correo}],
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "email", "minutes": recordatorio_min},
                {"method": "popup", "minutes": recordatorio_min},
            ],
        },
    }


class CalendarioGoogleOAuth(CalendarioGoogle):
    def __init__(self, credenciales: dict[str, Any], timeout_s: float, cliente: httpx.Client | None = None) -> None:
        for campo in ("client_id", "client_secret", "refresh_token"):
            if not credenciales.get(campo):
                raise ValueError(f"El archivo OAuth no tiene {campo}")
        self.credenciales = credenciales
        self.http = cliente or httpx.Client(timeout=timeout_s)
        self._token: str | None = None
        self._vence = 0.0
        self._candado = threading.Lock()

    @classmethod
    def desde_archivo(cls, ruta: str | None, timeout_s: float) -> CalendarioGoogleOAuth:
        if not ruta:
            raise ValueError("Falta CITAS_OAUTH_TOKEN_FILE")
        with open(ruta, encoding="utf-8") as archivo:
            return cls(json.load(archivo), timeout_s)

    def _acceso(self) -> str:
        with self._candado:
            if self._token and time.time() < self._vence - 60:
                return self._token
            datos = self._enviar(
                "POST", self.credenciales.get("token_uri") or TOKEN_URL, autenticar=False,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.credenciales["client_id"],
                    "client_secret": self.credenciales["client_secret"],
                    "refresh_token": self.credenciales["refresh_token"],
                },
            )
            if not datos.get("access_token"):
                raise CalendarioError("Google no devolvió un token de acceso")
            self._token = datos["access_token"]
            self._vence = time.time() + int(datos.get("expires_in", 3600))
            return self._token

    def eliminar(self, calendario: str, evento: str) -> None:
        # sendUpdates=all: el invitado recibe la cancelación y la invitación deja de estar activa.
        self._enviar("DELETE", self._evento_url(calendario, evento), ausente_ok=True, params={"sendUpdates": "all"})

    def invitar(self, calendario: str, evento: str, correo: str, recordatorio_min: int) -> None:
        self._enviar(
            "PATCH", self._evento_url(calendario, evento),
            params={"sendUpdates": "all"}, json=cuerpo_invitacion(correo, recordatorio_min),
        )

    def invitados(self, calendario: str, evento: str) -> list[str] | None:
        datos = self.obtener(calendario, evento)
        if datos is None:
            return None
        return [a["email"].lower() for a in datos.get("attendees", []) if a.get("email")]
