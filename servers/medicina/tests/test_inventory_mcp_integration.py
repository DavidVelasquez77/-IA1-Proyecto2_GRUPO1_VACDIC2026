"""Pruebas de integración MCP de Medicina hacia Base de datos (:8004/mcp):
1) Suite activa en CI usando servidor Streamable HTTP local en puerto efímero (protocolo, paginación, JWT auto-renovado y fallos).
2) Suite de contrato compartida contra Base de datos real + PostgreSQL 16 cuando BASE_DATOS_TEST_MCP_URL está definido.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from servers.medicina.config import ConfigError, MedicinaConfig, load_config
from servers.medicina.inventory import (
    COLUMNAS_INVENTARIO,
    BaseDatosMCPInventoryProvider,
    InventoryUnavailableError,
    InventoryService,
)
from servers.medicina.server import MedicinaService, build_inventory_provider, create_app

BASE_DIR = Path(__file__).resolve().parent.parent
FIXTURE_PATH = BASE_DIR / "fixtures" / "inventario_simulado.json"
TEST_SECRET = "secreto-compartido-medicina-basedatos-issue9-ok-64-bytes"
ALLOWED_SERVICE_ORIGIN = "http://pc1-gahel.tailnet.example:8001"
ALLOWED_CLIENT_ORIGIN = "http://localhost:8501"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _mint_user_jwt(rol: str = "farmaceutico", sub: str = "2", sucursal_id: int = 2) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "robotin",
        "sub": sub,
        "rol": rol,
        "iat": now,
        "exp": now + 300,
    }
    if rol == "farmaceutico":
        claims["sucursal_id"] = sucursal_id
    return jwt.encode(claims, TEST_SECRET, algorithm="HS256")


@dataclass
class _MockDBState:
    rows: list[dict[str, Any]]
    mode: str = "normal"  # normal | slow | mcp_error | corrupt_json | missing_columns
    delay_seconds: float = 0.0
    expected_secret: str = TEST_SECRET
    allowed_origins: set[str] = field(default_factory=lambda: {ALLOWED_SERVICE_ORIGIN})
    recorded_queries: list[dict[str, Any]] = field(default_factory=list)
    recorded_claims: list[dict[str, Any]] = field(default_factory=list)
    recorded_origins: list[str] = field(default_factory=list)


class _MockAuthMiddleware:
    """Imita auth.Validator de servers/basedatos/internal/auth/jwt.go."""

    def __init__(self, app: Any, state: _MockDBState) -> None:
        self.app = app
        self.state = state

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("path", "").rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        origin = headers.get("origin", "").strip().rstrip("/")
        if origin and self.state.allowed_origins and origin not in self.state.allowed_origins:
            await self._json_error(send, 403, "ORIGIN_NOT_ALLOWED", "Origen no autorizado.")
            return

        auth_header = headers.get("authorization", "").strip()
        if not auth_header.startswith("Bearer "):
            await self._json_error(send, 401, "UNAUTHORIZED", "Token Bearer requerido.")
            return
        raw_token = auth_header.removeprefix("Bearer ").strip()
        try:
            claims = jwt.decode(
                raw_token,
                self.state.expected_secret,
                algorithms=["HS256"],
                issuer="robotin",
                options={"require": ["exp", "iss", "sub", "rol"]},
            )
        except jwt.PyJWTError:
            await self._json_error(send, 401, "UNAUTHORIZED", "Token inválido.")
            return

        rol = claims.get("rol")
        sub = str(claims.get("sub", ""))
        if rol == "farmaceutico" and not sub.startswith("svc-") and not claims.get("sucursal_id"):
            await self._json_error(send, 401, "UNAUTHORIZED", "sucursal_id requerido.")
            return

        self.state.recorded_claims.append(claims)
        self.state.recorded_origins.append(origin)
        await self.app(scope, receive, send)

    @staticmethod
    async def _json_error(send: Any, status: int, code: str, message: str) -> None:
        body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})


def _eval_mock_sql(rows: list[dict[str, Any]], sql: str, limite: int) -> dict[str, Any]:
    """Ejecuta el subconjunto SQL determinista generado por build_inventory_sql."""
    import re
    import unicodedata

    def norm(val: str) -> str:
        low = val.strip().lower()
        dec = unicodedata.normalize("NFD", low)
        return "".join(ch for ch in dec if unicodedata.category(ch) != "Mn")

    med_match = re.search(r"LOWER\(producto\)\s*=\s*LOWER\('([^']*)'\)", sql)
    suc_match = re.search(r"LOWER\(sucursal\)\s*=\s*LOWER\('([^']*)'\)", sql)
    cur_match = re.search(r"\(producto_id,\s*sucursal_id\)\s*>\s*\((\d+),\s*(\d+)\)", sql)

    med_term = norm(med_match.group(1).replace("''", "'")) if med_match else ""
    suc_term = norm(suc_match.group(1).replace("''", "'")) if suc_match else None
    cursor = (int(cur_match.group(1)), int(cur_match.group(2))) if cur_match else None

    filtered = []
    for row in sorted(rows, key=lambda r: (int(r["producto_id"]), int(r["sucursal_id"]))):
        if med_term and med_term not in {norm(row["producto"]), norm(row["principio_activo"])}:
            continue
        if suc_term is not None and norm(row["sucursal"]) != suc_term:
            continue
        if cursor is not None and (int(row["producto_id"]), int(row["sucursal_id"])) <= cursor:
            continue
        filtered.append(row)

    page = filtered[:limite]
    truncado = len(filtered) > limite
    cols = list(COLUMNAS_INVENTARIO)
    filas = [[row[c] for c in cols] for row in page]
    return {
        "columnas": cols,
        "filas": filas,
        "total_filas": len(filas),
        "limite_aplicado": limite,
        "truncado": truncado,
        "sql_ejecutado": f"SELECT * FROM ({sql}) AS _robotin_q LIMIT {limite}",
    }


@contextmanager
def _running_mock_basedatos(state: _MockDBState) -> Iterator[str]:
    mcp = MCPServer("mock-base-datos", log_level="WARNING")

    @mcp.tool()
    async def consultar(sql: str, limite: int = 100) -> CallToolResult:
        state.recorded_queries.append({"sql": sql, "limite": limite})
        if state.mode == "slow" and state.delay_seconds > 0:
            await asyncio.sleep(state.delay_seconds)
        if state.mode == "mcp_error":
            return CallToolResult(
                content=[TextContent(type="text", text="error interno simulado en Base de datos")],
                is_error=True,
            )
        if state.mode == "corrupt_json":
            return CallToolResult(
                content=[TextContent(type="text", text="{not-valid-json")],
                structured_content=None,
                is_error=False,
            )
        out = _eval_mock_sql(state.rows, sql, limite)
        if state.mode == "missing_columns":
            out["columnas"] = ["producto_id", "producto"]
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(out, ensure_ascii=False))],
            structured_content=out,
            is_error=False,
        )

    streamable = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        host="127.0.0.1",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    root = Starlette(
        routes=[
            Route("/healthz", endpoint=lambda _r: JSONResponse({"status": "ok"}), methods=["GET"]),
            Mount("/", app=streamable),
        ],
        lifespan=streamable.router.lifespan_context,
    )
    app = _MockAuthMiddleware(root, state)

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/healthz", timeout=0.5)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=3)
        raise RuntimeError("No arrancó el mock HTTP de Base de datos")

    try:
        yield f"{base_url}/mcp"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@contextmanager
def _running_medicina_server(base_datos_mcp_url: str, *, service_origin: str = ALLOWED_SERVICE_ORIGIN) -> Iterator[str]:
    port = _free_port()
    config = MedicinaConfig(
        host="127.0.0.1",
        port=port,
        jwt_secret=TEST_SECRET,
        jwt_issuer="robotin",
        allowed_origins=(ALLOWED_CLIENT_ORIGIN, "http://127.0.0.1:8501"),
        require_origin=False,
        inventory_mode="mcp",
        inventory_fixture_path=FIXTURE_PATH,
        base_datos_mcp_url=base_datos_mcp_url,
        service_sub="svc-medicina",
        service_origin=service_origin,
        inventory_timeout_seconds=3.0,
        inventory_max_pages=5,
        inventory_page_limit=100,
        prolog_dir=BASE_DIR / "prolog",
    )
    app = create_app(config)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/healthz", timeout=0.5)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        thread.join(timeout=3)
        raise RuntimeError("No arrancó el servidor Medicina en modo mcp")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_config_y_renovacion_automatica_de_jwt_servicio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROBOTIN_JWT_SECRET", TEST_SECRET)
    monkeypatch.setenv("INVENTORY_MODE", "mcp")
    monkeypatch.setenv("BASE_DATOS_MCP_URL", "http://127.0.0.1:8004/mcp")
    monkeypatch.setenv("BASE_DATOS_TIMEOUT_MS", "7000")
    monkeypatch.setenv("MEDICINA_SERVICE_SUB", "svc-medicina")
    monkeypatch.setenv("MEDICINA_SERVICE_ORIGIN", ALLOWED_SERVICE_ORIGIN)

    cfg = load_config()
    assert cfg.inventory_mode == "mcp"
    assert cfg.base_datos_timeout_ms == 7000
    assert cfg.inventory_timeout_seconds == pytest.approx(7.0)
    assert isinstance(build_inventory_provider(cfg), BaseDatosMCPInventoryProvider)

    # URL inválida o sub inválido debe rechazarse con ConfigError
    monkeypatch.setenv("BASE_DATOS_MCP_URL", "http://127.0.0.1:8004/otra-ruta")
    with pytest.raises(ConfigError):
        load_config()
    monkeypatch.setenv("BASE_DATOS_MCP_URL", "http://127.0.0.1:8004/mcp")
    monkeypatch.setenv("MEDICINA_SERVICE_SUB", "usuario-sin-prefijo")
    with pytest.raises(ConfigError):
        load_config()

    # Auto-renovación antes de los 5 minutos (sin vencer)
    fake_clock = [float(int(time.time()) - 280)]
    provider = BaseDatosMCPInventoryProvider(
        "http://127.0.0.1:8004/mcp",
        jwt_secret=TEST_SECRET,
        service_origin=ALLOWED_SERVICE_ORIGIN,
        token_ttl_seconds=300,
        renew_margin_seconds=30,
        clock=lambda: fake_clock[0],
    )
    tok1 = provider.get_service_token()
    claims1 = jwt.decode(tok1, TEST_SECRET, algorithms=["HS256"], issuer="robotin")
    assert claims1["sub"] == "svc-medicina"
    assert claims1["rol"] == "farmaceutico"
    assert "sucursal_id" not in claims1
    assert "cliente_id" not in claims1
    assert claims1["exp"] - claims1["iat"] == 300

    # A los 200s sigue reutilizando el token vigente
    fake_clock[0] += 200
    assert provider.get_service_token() == tok1

    # A los 280s (> 270s) renueva automáticamente antes de caducar a los 300s
    fake_clock[0] += 80
    tok2 = provider.get_service_token()
    assert tok2 != tok1
    claims2 = jwt.decode(tok2, TEST_SECRET, algorithms=["HS256"], issuer="robotin")
    assert claims2["exp"] > claims1["exp"]


@pytest.mark.anyio
async def test_mcp_inventory_transporte_paginacion_y_contrato_completo() -> None:
    fixture_data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    state = _MockDBState(rows=fixture_data["rows"])

    with _running_mock_basedatos(state) as mcp_url:
        provider = BaseDatosMCPInventoryProvider(
            mcp_url,
            jwt_secret=TEST_SECRET,
            service_origin=ALLOWED_SERVICE_ORIGIN,
            timeout_seconds=3.0,
        )
        svc = InventoryService(provider, page_limit=100, max_pages=5)

        # 1. Una sucursal con stock y fecha_vigencia
        ok = await svc.revisar_existencias("Acetaminofén", "Zona 10")
        assert ok["estado"] == "resultado_valido"
        assert ok["total_filas"] == 1
        assert ok["items"][0]["existencias"] == 42
        assert ok["items"][0]["fecha_vigencia"] == "2026-11-30"

        # Verifica headers JWT + Origin enviados
        assert state.recorded_origins[-1] == ALLOWED_SERVICE_ORIGIN
        last_claims = state.recorded_claims[-1]
        assert last_claims["iss"] == "robotin"
        assert last_claims["sub"] == "svc-medicina"
        assert last_claims["rol"] == "farmaceutico"
        assert "sucursal_id" not in last_claims

        # 2. Cero unidades en una sucursal
        cero = await svc.revisar_existencias("Aspirina", "Zona 10")
        assert cero["estado"] == "sin_resultados"
        assert cero["motivo"] == "existencias_cero"
        assert cero["total_filas"] == 1
        assert cero["sucursales_sin_existencias"][0]["existencias"] == 0

        # 3. Todas las sucursales + ambigüedad + conservación de existencias=0
        multi = await svc.revisar_existencias("ácido acetilsalicílico", None)
        assert multi["estado"] == "resultado_valido"
        assert multi["motivo"] == "multiples_productos_sin_fusionar"
        assert multi["requiere_precision"] is True
        assert multi["total_filas_consultadas"] == 4
        assert multi["total_filas"] == 3
        assert len(multi["sucursales_sin_existencias"]) == 1

        # 4. Producto inexistente -> no_encontrado
        nf = await svc.revisar_existencias("MedicamentoInexistente", "Zona 10")
        assert nf["estado"] == "sin_resultados"
        assert nf["motivo"] == "no_encontrado"
        assert nf["total_filas"] == 0

        # 5. Paginación real con cursor cuando truncado=True
        state.recorded_queries.clear()
        pag = await svc.revisar_existencias("principio_multipagina_demo", None, page_limit=2, max_pages=5)
        assert pag["estado"] == "resultado_valido"
        assert pag["paginas_consultadas"] == 2
        assert pag["truncado"] is False
        assert pag["total_filas"] == 3
        assert len(state.recorded_queries) == 2
        assert "(producto_id, sucursal_id) > (910, 2)" in state.recorded_queries[1]["sql"]

        # 6. Límite máximo de páginas alcanzado -> resultado_parcial=True
        pag_parcial = await svc.revisar_existencias("principio_multipagina_demo", None, page_limit=2, max_pages=1)
        assert pag_parcial["truncado"] is True
        assert pag_parcial["resultado_parcial"] is True
        assert pag_parcial["total_filas"] == 2

        # 7. Servidor Medicina completo expuesto sobre /mcp usando INVENTORY_MODE=mcp
        with _running_medicina_server(mcp_url) as med_base_url:
            med_tok = _mint_user_jwt(rol="farmaceutico", sub="2", sucursal_id=2)
            async with httpx.AsyncClient(
                headers={"Authorization": f"Bearer {med_tok}", "Origin": ALLOWED_CLIENT_ORIGIN}
            ) as http_client:
                async with streamable_http_client(f"{med_base_url}/mcp", http_client=http_client) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        stock_tool = await session.call_tool(
                            "revisar_existencias",
                            {"medicamento": "Acetaminofén", "sucursal": "Zona 10"},
                        )
                        assert stock_tool.is_error is False
                        stock_data = json.loads(stock_tool.content[0].text)
                        assert stock_data["items"][0]["existencias"] == 42

                        alt_tool = await session.call_tool(
                            "sugerir_alternativa",
                            {
                                "medicamento": "Aspirina",
                                "sucursal": "Zona 10",
                                "datos_del_paciente": {
                                    "diagnostico": "dolor_fiebre_demo",
                                    "edad": 34,
                                    "peso_kg": 72.0,
                                    "embarazo": False,
                                    "alergias": [],
                                    "medicamentos_actuales": [],
                                },
                            },
                        )
                        assert alt_tool.is_error is False
                        alt_data = json.loads(alt_tool.content[0].text)
                        assert alt_data["estado"] == "resultado_valido"
                        assert any(
                            a["inventario"]["producto"] == "Acetaminofén"
                            for a in alt_data["alternativas_disponibles"]
                        )


@pytest.mark.anyio
async def test_mcp_inventory_mapea_todos_los_fallos_a_inventory_unavailable() -> None:
    fixture_data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    # 1. Puerto cerrado / connection refused -> INVENTORY_UNAVAILABLE
    closed_port = _free_port()
    closed_provider = BaseDatosMCPInventoryProvider(
        f"http://127.0.0.1:{closed_port}/mcp",
        jwt_secret=TEST_SECRET,
        timeout_seconds=1.5,
    )
    closed_res = await InventoryService(closed_provider).revisar_existencias("Acetaminofén", "Zona 10")
    assert closed_res["estado"] == "servicio_indisponible"
    assert closed_res["error_code"] == "INVENTORY_UNAVAILABLE"
    assert closed_res["items"] == []

    # 2. Timeout excedido
    slow_state = _MockDBState(rows=fixture_data["rows"], mode="slow", delay_seconds=1.2)
    with _running_mock_basedatos(slow_state) as slow_url:
        slow_svc = InventoryService(
            BaseDatosMCPInventoryProvider(
                slow_url,
                jwt_secret=TEST_SECRET,
                service_origin=ALLOWED_SERVICE_ORIGIN,
                timeout_seconds=0.35,
            )
        )
        timeout_res = await slow_svc.revisar_existencias("Acetaminofén", "Zona 10")
        assert timeout_res["error_code"] == "INVENTORY_UNAVAILABLE"

    # 3. HTTP 401 (secreto incorrecto) y HTTP 403 (Origin rechazado)
    sec_state = _MockDBState(rows=fixture_data["rows"], allowed_origins={"https://solo-otro.example"})
    with _running_mock_basedatos(sec_state) as sec_url:
        bad_secret_svc = InventoryService(
            BaseDatosMCPInventoryProvider(
                sec_url,
                jwt_secret="otro-secreto-invalido-1234567890",
                service_origin="",
                timeout_seconds=2.0,
            )
        )
        assert (await bad_secret_svc.revisar_existencias("Acetaminofén", "Zona 10"))["error_code"] == "INVENTORY_UNAVAILABLE"

        bad_origin_svc = InventoryService(
            BaseDatosMCPInventoryProvider(
                sec_url,
                jwt_secret=TEST_SECRET,
                service_origin="http://origen-no-autorizado.example:8001",
                timeout_seconds=2.0,
            )
        )
        assert (await bad_origin_svc.revisar_existencias("Acetaminofén", "Zona 10"))["error_code"] == "INVENTORY_UNAVAILABLE"

    # 4. Tool isError=True, JSON corrupto y columnas faltantes
    for bad_mode in ("mcp_error", "corrupt_json", "missing_columns"):
        err_state = _MockDBState(rows=fixture_data["rows"], mode=bad_mode)
        with _running_mock_basedatos(err_state) as err_url:
            err_svc = InventoryService(
                BaseDatosMCPInventoryProvider(
                    err_url,
                    jwt_secret=TEST_SECRET,
                    service_origin=ALLOWED_SERVICE_ORIGIN,
                    timeout_seconds=2.0,
                )
            )
            res = await err_svc.revisar_existencias("Acetaminofén", "Zona 10")
            assert res["estado"] == "servicio_indisponible"
            assert res["error_code"] == "INVENTORY_UNAVAILABLE"


def _real_db_env() -> tuple[str, str, str] | None:
    url = os.getenv("BASE_DATOS_TEST_MCP_URL", "").strip()
    secret = os.getenv("BASE_DATOS_TEST_JWT_SECRET", "").strip()
    origin = os.getenv("BASE_DATOS_TEST_ORIGIN", "").strip()
    if not url or not secret:
        return None
    return url, secret, origin


@pytest.mark.skipif(
    not os.getenv("BASE_DATOS_TEST_MCP_URL", "").strip(),
    reason="Defina BASE_DATOS_TEST_MCP_URL y BASE_DATOS_TEST_JWT_SECRET para probar contra servers/basedatos real.",
)
@pytest.mark.anyio
async def test_contrato_compartido_contra_basedatos_real() -> None:
    env = _real_db_env()
    assert env is not None
    mcp_url, secret, origin = env

    provider = BaseDatosMCPInventoryProvider(
        mcp_url,
        jwt_secret=secret,
        service_origin=origin,
        timeout_seconds=7.0,
    )
    svc = InventoryService(provider, page_limit=100, max_pages=10)

    # 1. Una sucursal real (Acetaminofén en Zona 10 -> paquete p2 tiene 78 unidades al 2026-11-30)
    one = await svc.revisar_existencias("Acetaminofén", "Zona 10")
    assert one["estado"] == "resultado_valido"
    assert one["total_filas"] == 1
    assert one["items"][0]["producto"] == "Acetaminofén"
    assert one["items"][0]["sucursal"] == "Zona 10"
    assert one["items"][0]["fecha_vigencia"]
    assert isinstance(one["items"][0]["existencias"], int)

    # 2. Todas las sucursales reales (sin filtrar existencias > 0 en SQL)
    all_branches = await svc.revisar_existencias("Acetaminofén", None)
    assert all_branches["estado"] == "resultado_valido"
    assert all_branches["total_filas_consultadas"] == len(all_branches["items"]) + len(
        all_branches["sucursales_sin_existencias"]
    )
    assert all_branches["total_filas_consultadas"] >= 4

    # 3. Inexistente -> no_encontrado (total_filas == 0)
    nf = await svc.revisar_existencias("MedicamentoInexistenteDemoXYZ", "Zona 10")
    assert nf["estado"] == "sin_resultados"
    assert nf["motivo"] == "no_encontrado"
    assert nf["total_filas"] == 0

    # 4. Principio activo con múltiples producto_id -> requiere_precision=True sin fusionar
    amb = await svc.revisar_existencias("ácido acetilsalicílico", None)
    assert amb["estado"] == "resultado_valido"
    assert amb["motivo"] == "multiples_productos_sin_fusionar"
    assert amb["requiere_precision"] is True
    assert len({item["producto_id"] for item in amb["items"]}) >= 2

    # 5. Paginación real con límite pequeño (limite=2 sobre ácido acetilsalicílico -> 8 filas en 4 páginas)
    pag_full = await svc.revisar_existencias("ácido acetilsalicílico", None, page_limit=2, max_pages=10)
    assert pag_full["estado"] == "resultado_valido"
    assert pag_full["truncado"] is False
    assert pag_full["resultado_parcial"] is False
    assert pag_full["paginas_consultadas"] >= 4
    assert pag_full["total_filas_consultadas"] == amb["total_filas_consultadas"]

    pag_cut = await svc.revisar_existencias("ácido acetilsalicílico", None, page_limit=2, max_pages=1)
    assert pag_cut["truncado"] is True
    assert pag_cut["resultado_parcial"] is True
    assert pag_cut["total_filas_consultadas"] == 2

    # 6. Caso 0 unidades opcional si el entorno define producto/sucursal en 0 o paquete actualizado
    zero_prod = os.getenv("BASE_DATOS_TEST_ZERO_PRODUCT", "").strip()
    zero_branch = os.getenv("BASE_DATOS_TEST_ZERO_BRANCH", "").strip()
    if zero_prod and zero_branch:
        zero_res = await svc.revisar_existencias(zero_prod, zero_branch)
        assert zero_res["estado"] == "sin_resultados"
        assert zero_res["motivo"] == "existencias_cero"
        assert zero_res["sucursales_sin_existencias"][0]["existencias"] == 0

    # 7. Desconexión -> INVENTORY_UNAVAILABLE sin inventar stock
    down_svc = InventoryService(
        BaseDatosMCPInventoryProvider(f"http://127.0.0.1:{_free_port()}/mcp", jwt_secret=secret, timeout_seconds=1.5)
    )
    down_res = await down_svc.revisar_existencias("Acetaminofén", "Zona 10")
    assert down_res["estado"] == "servicio_indisponible"
    assert down_res["error_code"] == "INVENTORY_UNAVAILABLE"
    assert down_res["items"] == []

    # 8. Medicina completo (Streamable HTTP :puerto -> :8004/mcp real) llamando revisar_existencias y sugerir_alternativa
    port = _free_port()
    med_cfg = MedicinaConfig(
        host="127.0.0.1",
        port=port,
        jwt_secret=secret,
        jwt_issuer="robotin",
        allowed_origins=(ALLOWED_CLIENT_ORIGIN,),
        require_origin=False,
        inventory_mode="mcp",
        inventory_fixture_path=FIXTURE_PATH,
        base_datos_mcp_url=mcp_url,
        service_sub="svc-medicina",
        service_origin=origin,
        inventory_timeout_seconds=7.0,
        inventory_max_pages=10,
        inventory_page_limit=100,
        prolog_dir=BASE_DIR / "prolog",
    )
    app = create_app(med_cfg)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thr = threading.Thread(target=srv.run, daemon=True)
    thr.start()
    try:
        med_url = f"http://127.0.0.1:{port}"
        for _ in range(40):
            try:
                if httpx.get(f"{med_url}/healthz", timeout=0.5).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)
        now = int(time.time())
        user_tok = jwt.encode(
            {"iss": "robotin", "sub": "2", "rol": "farmaceutico", "sucursal_id": 2, "iat": now, "exp": now + 300},
            secret,
            algorithm="HS256",
        )
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {user_tok}", "Origin": ALLOWED_CLIENT_ORIGIN}
        ) as http_client:
            async with streamable_http_client(f"{med_url}/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    r_stock = await session.call_tool(
                        "revisar_existencias",
                        {"medicamento": "Acetaminofén", "sucursal": "Zona 10"},
                    )
                    assert r_stock.is_error is False
                    d_stock = json.loads(r_stock.content[0].text)
                    assert d_stock["items"][0]["existencias"] == one["items"][0]["existencias"]

                    r_alt = await session.call_tool(
                        "sugerir_alternativa",
                        {
                            "medicamento": "Aspirina",
                            "sucursal": "Zona 10",
                            "datos_del_paciente": {
                                "diagnostico": "dolor_fiebre_demo",
                                "edad": 34,
                                "peso_kg": 72.0,
                                "embarazo": False,
                                "alergias": [],
                                "medicamentos_actuales": [],
                            },
                        },
                    )
                    assert r_alt.is_error is False
                    d_alt = json.loads(r_alt.content[0].text)
                    assert d_alt["estado"] == "resultado_valido"
                    assert any(a["inventario"]["producto"] == "Acetaminofén" for a in d_alt["alternativas_disponibles"])
    finally:
        srv.should_exit = True
        thr.join(timeout=5)
