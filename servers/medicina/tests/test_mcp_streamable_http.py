"""Pruebas reales de servidor MCP Streamable HTTP sin LLM usando cliente oficial MCP."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from servers.medicina.config import MedicinaConfig
from servers.medicina.server import create_app

TEST_SECRET = "secreto-medicina-prueba-issue5-hs256-valido-56-bytes-ok"
ALLOWED_ORIGIN = "http://localhost:8501"
BASE_DIR = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _mint_jwt(
    *,
    rol: str,
    sub: str,
    secret: str = TEST_SECRET,
    algorithm: str = "HS256",
    ttl_seconds: int = 300,
    sucursal_id: int | None = 2,
    cliente_id: int | None = 15,
) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "robotin",
        "sub": sub,
        "rol": rol,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    if rol == "farmaceutico" and not sub.startswith("svc-") and sucursal_id is not None:
        claims["sucursal_id"] = sucursal_id
    if rol == "cliente" and cliente_id is not None:
        claims["cliente_id"] = cliente_id
    return jwt.encode(claims, secret, algorithm=algorithm)


@contextmanager
def _running_server() -> Iterator[str]:
    port = _free_port()
    config = MedicinaConfig(
        host="127.0.0.1",
        port=port,
        jwt_secret=TEST_SECRET,
        jwt_issuer="robotin",
        allowed_origins=(ALLOWED_ORIGIN, "http://127.0.0.1:8501"),
        require_origin=False,
        inventory_mode="fixture",
        inventory_fixture_path=BASE_DIR / "fixtures" / "inventario_simulado.json",
        base_datos_mcp_url="http://127.0.0.1:8004/mcp",
        service_sub="svc-medicina",
        service_origin="http://127.0.0.1:8001",
        inventory_timeout_seconds=5.0,
        inventory_max_pages=5,
        inventory_page_limit=100,
        prolog_dir=BASE_DIR / "prolog",
    )
    app = create_app(config)
    uv_config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(uv_config)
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
        raise RuntimeError("No arrancó el servidor HTTP de Medicina en pruebas")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.mark.anyio
async def test_http_security_auth_origin_y_forbidden_cliente() -> None:
    with _running_server() as base_url:
        mcp_url = f"{base_url}/mcp"
        async with httpx.AsyncClient() as client:
            health = await client.get(f"{base_url}/healthz")
            assert health.status_code == 200
            assert health.json()["prolog_loaded"] is True

            # Sin token -> 401
            r_no_tok = await client.post(mcp_url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert r_no_tok.status_code == 401

            # Token expirado -> 401
            exp_tok = _mint_jwt(rol="farmaceutico", sub="2", ttl_seconds=-60)
            r_exp = await client.post(
                mcp_url,
                headers={"Authorization": f"Bearer {exp_tok}"},
                json={},
            )
            assert r_exp.status_code == 401

            # Firma alterada -> 401
            valid_tok = _mint_jwt(rol="farmaceutico", sub="2")
            r_tampered = await client.post(
                mcp_url,
                headers={"Authorization": f"Bearer {valid_tok}x"},
                json={},
            )
            assert r_tampered.status_code == 401

            # Algoritmo distinto (HS384) -> 401
            hs384_tok = _mint_jwt(rol="farmaceutico", sub="2", algorithm="HS384")
            r_alg = await client.post(
                mcp_url,
                headers={"Authorization": f"Bearer {hs384_tok}"},
                json={},
            )
            assert r_alg.status_code == 401

            # Origin no permitido -> 403
            r_origin = await client.post(
                mcp_url,
                headers={
                    "Authorization": f"Bearer {valid_tok}",
                    "Origin": "http://evil.example",
                },
                json={},
            )
            assert r_origin.status_code == 403

            # Rol cliente -> 403 FORBIDDEN_ROLE sin datos
            client_tok = _mint_jwt(rol="cliente", sub="15", cliente_id=15)
            r_cliente = await client.post(
                mcp_url,
                headers={
                    "Authorization": f"Bearer {client_tok}",
                    "Origin": ALLOWED_ORIGIN,
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert r_cliente.status_code == 403
            body = r_cliente.json()
            assert body["error_code"] == "FORBIDDEN_ROLE"
            assert body["data_returned"] is False


@pytest.mark.anyio
async def test_mcp_streamable_http_capacidades_completas_farmaceutico_y_gerente() -> None:
    with _running_server() as base_url:
        mcp_url = f"{base_url}/mcp"
        farm_tok = _mint_jwt(rol="farmaceutico", sub="2", sucursal_id=2)
        ger_tok = _mint_jwt(rol="gerente", sub="1")

        # Farmacéutico: descubrimiento + tools + resources + prompts
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {farm_tok}", "Origin": ALLOWED_ORIGIN}
        ) as http_client:
            async with streamable_http_client(mcp_url, http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    tools_resp = await session.list_tools()
                    assert {t.name for t in tools_resp.tools} == {
                        "diagnosticar",
                        "recomendar_medicamento",
                        "verificar_interacciones",
                        "revisar_existencias",
                        "sugerir_alternativa",
                    }

                    res_resp = await session.list_resources()
                    tmpl_resp = await session.list_resource_templates()
                    uris = {str(r.uri) for r in res_resp.resources}
                    tmpls = {str(t.uri_template) for t in tmpl_resp.resource_templates}
                    assert uris == {"medicina://enfermedades", "medicina://signos-alarma"}
                    assert tmpls == {"medicina://medicamentos/{principio_activo}"}

                    prompts_resp = await session.list_prompts()
                    assert {p.name for p in prompts_resp.prompts} == {
                        "consulta_paciente",
                        "revisar_tratamiento",
                    }

                    # Llamada válida: diagnosticar
                    diag = await session.call_tool(
                        "diagnosticar",
                        {
                            "sintomas": ["fiebre_alta", "odinofagia", "exudado_amigdalar"],
                            "edad": 28,
                            "peso_kg": 70.0,
                            "embarazo": False,
                            "alergias": ["penicilina"],
                            "medicamentos_actuales": [],
                        },
                    )
                    assert diag.is_error is False
                    diag_data = json.loads(diag.content[0].text)
                    assert diag_data["estado"] == "resultado_valido"
                    assert diag_data["diagnosticos_compatibles"][0]["enfermedad_id"] == "faringitis_demo"

                    # Llamada inválida: VALIDATION_ERROR
                    bad = await session.call_tool(
                        "diagnosticar",
                        {
                            "sintomas": ["fiebre"],
                            "edad": -1,
                            "peso_kg": 0,
                            "embarazo": False,
                            "alergias": [],
                            "medicamentos_actuales": [],
                        },
                    )
                    assert bad.is_error is True
                    bad_data = json.loads(bad.content[0].text)
                    assert bad_data["error_code"] == "VALIDATION_ERROR"

                    # Encadenamiento existencias=0 -> alternativa segura con stock
                    alt = await session.call_tool(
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
                    assert alt.is_error is False
                    alt_data = json.loads(alt.content[0].text)
                    assert alt_data["estado"] == "resultado_valido"
                    assert any(a["inventario"]["producto"] == "Acetaminofén" for a in alt_data["alternativas_disponibles"])

                    # Lectura de los 3 resources
                    r_enf = await session.read_resource("medicina://enfermedades")
                    assert "enfermedades" in json.loads(r_enf.contents[0].text)
                    r_al = await session.read_resource("medicina://signos-alarma")
                    assert "signos_alarma" in json.loads(r_al.contents[0].text)
                    r_med = await session.read_resource("medicina://medicamentos/paracetamol")
                    med_payload = json.loads(r_med.contents[0].text)
                    assert med_payload["encontrado"] is True
                    assert med_payload["dosis_referencia"]["disponible"] is True
                    assert med_payload["dosis_referencia"]["fuente_oficial"]
                    assert med_payload["dosis_referencia"]["url_fuente"].startswith("https://")

                    r_vit = await session.read_resource("medicina://medicamentos/vitamina_c")
                    vit_payload = json.loads(r_vit.contents[0].text)
                    assert vit_payload["encontrado"] is True
                    assert vit_payload["principio_activo"] == "acido_ascorbico"
                    assert vit_payload["dosis_referencia"]["disponible"] is False

                    with pytest.raises(Exception):
                        await session.read_resource("medicina://medicamentos/no_existe_xyz")

                    # Obtención de los 2 prompts
                    p1 = await session.get_prompt(
                        "consulta_paciente",
                        {"sintomas": "fiebre", "edad": "28", "sucursal": "Zona 10"},
                    )
                    assert "revisar_existencias" in p1.messages[0].content.text
                    p2 = await session.get_prompt(
                        "revisar_tratamiento",
                        {"medicamentos_actuales": "warfarina, ibuprofeno"},
                    )
                    assert "verificar_interacciones" in p2.messages[0].content.text

        # Gerente también tiene acceso completo
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {ger_tok}", "Origin": ALLOWED_ORIGIN}
        ) as http_client_g:
            async with streamable_http_client(mcp_url, http_client=http_client_g) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    inter = await session.call_tool(
                        "verificar_interacciones",
                        {"medicamentos": ["warfarina", "ibuprofeno"]},
                    )
                    assert inter.is_error is False
                    assert json.loads(inter.content[0].text)["estado"] == "resultado_valido"
