"""Servicio y servidor MCP de Citas para pruebas, con reloj fijo y calendario simulado."""

from __future__ import annotations

import socket
import threading
import time
from datetime import datetime

import httpx
import jwt
import uvicorn

from servers.citas.calendario import CalendarioSimulado
from servers.citas.config import Config
from servers.citas.repositorio import Repositorio
from servers.citas.servicio import CitasService

TEST_SECRET = "citas-test-secret-with-at-least-32-bytes"
TEST_ORIGIN = "http://localhost:8501"
AHORA = datetime.fromisoformat("2026-12-21T08:00:00-06:00")


class Reloj:
    def __init__(self, valor: datetime = AHORA) -> None:
        self.valor = valor

    def __call__(self) -> datetime:
        return self.valor


def crear_servicio(app_url: str, reloj: Reloj | None = None) -> tuple[CitasService, CalendarioSimulado, Reloj]:
    config = Config(database_url=app_url, jwt_secret=TEST_SECRET, allowed_origins=(TEST_ORIGIN,))
    calendario = CalendarioSimulado()
    reloj = reloj or Reloj()
    return CitasService(config, Repositorio(app_url), calendario, reloj), calendario, reloj


def token(rol: str, sub: str = "usuario-demo", vida_s: int = 300, **claims: object) -> str:
    ahora = int(time.time())
    datos = {"iss": "robotin", "sub": sub, "rol": rol, "iat": ahora, "exp": ahora + vida_s, **claims}
    return jwt.encode(datos, TEST_SECRET, algorithm="HS256")


def insertar_cita(db, cita_id: int, cliente_id: int, sucursal_id: int, servicio_id: str, inicio: str, fin: str,
                  estado: str = "confirmada") -> None:
    with db.admin() as conn:
        conn.execute(
            "INSERT INTO agenda.cita (cita_id, cliente_id, sucursal_id, servicio_id, inicio, fin, estado,"
            " google_event_id, creada_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'prueba')",
            (cita_id, cliente_id, sucursal_id, servicio_id, inicio, fin, estado, f"evento{cita_id}"),
        )


class ServidorCitas:
    """Levanta la app ASGI de Citas en un puerto libre de 127.0.0.1."""

    def __init__(self, servicio: CitasService) -> None:
        from servers.citas.server import crear_app

        self.app = crear_app(servicio.config, servicio)
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.sock: socket.socket | None = None

    def start(self) -> ServidorCitas:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}/mcp"
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="critical", access_log=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        limite = time.monotonic() + 10
        while time.monotonic() < limite:
            try:
                if httpx.get(self.url, headers={"Origin": "http://otro.test"}, timeout=0.5).status_code == 403:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        self.stop()
        raise RuntimeError("El servidor de Citas no inició")

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=10)
        if self.sock is not None:
            self.sock.close()
