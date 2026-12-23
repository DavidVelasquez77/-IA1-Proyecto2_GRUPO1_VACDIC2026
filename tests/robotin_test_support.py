from __future__ import annotations

import socket
import threading
import time
from typing import Any

import httpx
import uvicorn

from robotin.mocks.server import AuthOriginMiddleware, create_server


TEST_SECRET = "robotin-test-secret-with-at-least-32-bytes"
TEST_ORIGIN = "http://localhost:8501"


class RunningMockMCP:
    """Serve one repository FastMCP simulator over real local HTTP."""

    def __init__(
        self,
        card: str,
        secret: str = TEST_SECRET,
        origin: str = TEST_ORIGIN,
        denied_role: str | None = None,
        role_error_code: str = "FORBIDDEN_ROLE",
        role_error_format: str = "top_level",
    ):
        self.card = card
        self.secret = secret
        self.origin = origin
        self.denied_role = denied_role
        self.role_error_code = role_error_code
        self.role_error_format = role_error_format
        self.socket: socket.socket | None = None
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> RunningMockMCP:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        self.socket = sock
        self.port = int(sock.getsockname()[1])

        server = create_server(self.card)
        app = server.http_app(
            path="/mcp",
            transport="http",
            stateless_http=True,
            host_origin_protection=None,
        )
        secured = AuthOriginMiddleware(
            app,
            self.secret,
            self.origin,
            denied_role=self.denied_role,
            role_error_code=self.role_error_code,
            role_error_format=self.role_error_format,
        )
        config = uvicorn.Config(secured, log_level="critical", access_log=False)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.server.run,
            kwargs={"sockets": [sock]},
            name=f"mcp-{self.card}-test",
            daemon=True,
        )
        self.thread.start()

        url = f"http://127.0.0.1:{self.port}/mcp"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                response = httpx.get(url, headers={"Origin": "http://wrong.test"}, timeout=0.5)
                if response.status_code == 403:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        self.stop()
        raise RuntimeError(f"El simulador {self.card} no inició en {url}")

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=10)
            if self.thread.is_alive() and self.server is not None:
                self.server.force_exit = True
                self.thread.join(timeout=2)
        if self.socket is not None:
            try:
                self.socket.close()
            except OSError:
                pass

    def __enter__(self) -> RunningMockMCP:
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"
