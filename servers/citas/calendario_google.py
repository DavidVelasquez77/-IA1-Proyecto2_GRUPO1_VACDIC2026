"""Adaptador real de Google Calendar API v3 con cuenta de servicio (solo PC3).

El archivo de credenciales vive fuera del repositorio y se indica con
GOOGLE_APPLICATION_CREDENTIALS. Los calendarios de cada sucursal deben estar
compartidos con la cuenta de servicio con permiso para modificar eventos.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from .calendario import CalendarioError, CalendarioTimeout
from .tiempo import NOMBRE_ZONA, Intervalo, iso

API = "https://www.googleapis.com/calendar/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ALCANCE = "https://www.googleapis.com/auth/calendar"


class CalendarioGoogle:
    def __init__(self, cuenta: dict[str, Any], timeout_s: float, cliente: httpx.Client | None = None) -> None:
        for campo in ("client_email", "private_key"):
            if not cuenta.get(campo):
                raise ValueError(f"Las credenciales no tienen {campo}")
        self.cuenta = cuenta
        self.http = cliente or httpx.Client(timeout=timeout_s)
        self._token: str | None = None
        self._vence = 0.0
        self._candado = threading.Lock()

    @classmethod
    def desde_archivo(cls, ruta: str | None, timeout_s: float) -> CalendarioGoogle:
        if not ruta:
            raise ValueError("Falta GOOGLE_APPLICATION_CREDENTIALS")
        with open(ruta, encoding="utf-8") as archivo:
            return cls(json.load(archivo), timeout_s)

    def _acceso(self) -> str:
        with self._candado:
            if self._token and time.time() < self._vence - 60:
                return self._token
            ahora = int(time.time())
            asercion = jwt.encode(
                {"iss": self.cuenta["client_email"], "scope": ALCANCE, "aud": TOKEN_URL, "iat": ahora, "exp": ahora + 3600},
                self.cuenta["private_key"],
                algorithm="RS256",
            )
            datos = self._enviar("POST", TOKEN_URL, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": asercion}, autenticar=False)
            self._token = datos["access_token"]
            self._vence = time.time() + int(datos.get("expires_in", 3600))
            return self._token

    def _enviar(self, metodo: str, url: str, autenticar: bool = True, ausente_ok: bool = False, **kwargs: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._acceso()}"} if autenticar else {}
        try:
            respuesta = self.http.request(metodo, url, headers=headers, **kwargs)
        except httpx.TimeoutException:
            raise CalendarioTimeout("Google no respondió a tiempo") from None
        except httpx.HTTPError:
            raise CalendarioError("No se pudo conectar con Google") from None
        if ausente_ok and respuesta.status_code in (404, 410):
            return None
        if respuesta.status_code >= 500:
            raise CalendarioTimeout(f"Google respondió {respuesta.status_code}")
        if respuesta.status_code >= 400:
            # No se propaga el cuerpo: puede contener IDs de calendario.
            error = CalendarioError(f"Google rechazó la operación ({respuesta.status_code})")
            error.status = respuesta.status_code
            raise error
        return respuesta.json() if respuesta.content else {}

    @staticmethod
    def _evento_url(calendario: str, evento: str = "") -> str:
        base = f"{API}/calendars/{quote(calendario, safe='')}/events"
        return f"{base}/{quote(evento, safe='')}" if evento else base

    def freebusy(self, calendarios: list[str], desde: datetime, hasta: datetime) -> list[Intervalo]:
        if not calendarios:
            return []
        datos = self._enviar(
            "POST", f"{API}/freeBusy",
            json={"timeMin": iso(desde), "timeMax": iso(hasta), "timeZone": NOMBRE_ZONA, "items": [{"id": c} for c in calendarios]},
        )
        ocupados: list[Intervalo] = []
        for calendario in calendarios:
            info = datos.get("calendars", {}).get(calendario)
            if info is None or info.get("errors"):
                raise CalendarioError("freebusy devolvió errores para un calendario")
            for bloque in info.get("busy", []):
                ocupados.append((datetime.fromisoformat(bloque["start"].replace("Z", "+00:00")),
                                 datetime.fromisoformat(bloque["end"].replace("Z", "+00:00"))))
        return sorted(ocupados)

    def insertar(self, calendario: str, evento: str, inicio: datetime, fin: datetime, titulo: str,
                 privado: dict[str, str]) -> None:
        cuerpo = {
            "id": evento,
            "summary": titulo,
            "start": {"dateTime": iso(inicio), "timeZone": NOMBRE_ZONA},
            "end": {"dateTime": iso(fin), "timeZone": NOMBRE_ZONA},
            "extendedProperties": {"private": privado},
        }
        try:
            self._enviar("POST", self._evento_url(calendario), json=cuerpo)
        except CalendarioError as error:
            # 409: el ID determinista ya existe, así que el evento de esta cita ya fue creado.
            if getattr(error, "status", None) != 409:
                raise

    def obtener(self, calendario: str, evento: str) -> dict[str, Any] | None:
        datos = self._enviar("GET", self._evento_url(calendario, evento), ausente_ok=True)
        if datos is None or datos.get("status") == "cancelled":
            return None
        return datos

    def eliminar(self, calendario: str, evento: str) -> None:
        self._enviar("DELETE", self._evento_url(calendario, evento), ausente_ok=True)

    def actualizar_privado(self, calendario: str, evento: str, privado: dict[str, str]) -> None:
        self._enviar("PATCH", self._evento_url(calendario, evento), json={"extendedProperties": {"private": privado}})
