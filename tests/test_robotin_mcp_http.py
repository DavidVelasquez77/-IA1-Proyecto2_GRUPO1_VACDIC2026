from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import httpx
import yaml
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from langchain.mcp import MCPAdapter

from robotin.audit import AuditLogger
from robotin.auth import AuthenticatedSession, Identity, issue_jwt
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway, MCPGatewayError
from robotin.mocks.server import reset_write_counts, write_call_count
from robotin.permissions import CapabilityDenied
from robotin_test_support import RunningMockMCP, TEST_ORIGIN, TEST_SECRET


REPO_ROOT = Path(__file__).resolve().parents[1]
ROLES = yaml.safe_load((REPO_ROOT / "contracts" / "roles.yaml").read_text(encoding="utf-8"))


class StreamableHttpSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cards = ("medicina", "soporte", "marketing", "base_datos", "citas")
        cls.servers = {card: RunningMockMCP(card).start() for card in cards}
        cls.server = cls.servers["soporte"]

    @classmethod
    def tearDownClass(cls):
        for server in reversed(tuple(cls.servers.values())):
            server.stop()

    def _client(self, token: str) -> Client:
        return Client(StreamableHttpTransport(
            self.server.url,
            headers={"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN},
        ))

    def test_valid_jwt_discovers_and_calls_a_real_streamable_http_mock(self):
        token, _ = issue_jwt(
            Identity("27", "cliente27", "cliente", cliente_id=27),
            TEST_SECRET,
        )

        async def run():
            client = self._client(token)
            async with MCPAdapter(client) as adapter:
                tools = await adapter.list_tools()
            self.assertIn("buscar_producto", {tool.name for tool in tools})
            async with client:
                result = await client.call_tool(
                    "buscar_producto",
                    {"consulta": "fixture", "k": 5},
                    raise_on_error=True,
                )
            return result

        result = asyncio.run(run())
        self.assertFalse(result.is_error)
        self.assertEqual(write_call_count("soporte", "reindexar_catalogo"), 0)

    def test_each_mock_endpoint_accepts_a_role_token_and_a_permitted_call(self):
        cases = (
            ("medicina", Identity("28", "farmaceutico28", "farmaceutico", sucursal_id=1), "verificar_interacciones", {"medicamentos": ["demo-a", "demo-b"]}),
            ("soporte", Identity("27", "cliente27", "cliente", cliente_id=27), "buscar_producto", {"consulta": "producto demo", "k": 3}),
            ("marketing", Identity("27", "cliente27", "cliente", cliente_id=27), "productos_relacionados", {"producto": "producto demo", "n": 3}),
            ("base_datos", Identity("27", "cliente27", "cliente", cliente_id=27), "listar_vistas", {}),
            ("citas", Identity("27", "cliente27", "cliente", cliente_id=27), "listar_servicios", {}),
        )

        for card, identity, tool_name, arguments in cases:
            with self.subTest(card=card):
                token, _ = issue_jwt(identity, TEST_SECRET)
                client = Client(StreamableHttpTransport(
                    self.servers[card].url,
                    headers={"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN},
                ))

                async def run():
                    async with MCPAdapter(client) as adapter:
                        tools = await adapter.list_tools()
                    async with client:
                        return await client.call_tool(tool_name, arguments, raise_on_error=True), tools

                result, tools = asyncio.run(run())
                self.assertIn(tool_name, {tool.name for tool in tools})
                self.assertFalse(result.is_error)

    def test_every_mock_endpoint_rejects_an_invalid_jwt_and_origin(self):
        token, _ = issue_jwt(
            Identity("27", "cliente27", "cliente", cliente_id=27),
            TEST_SECRET,
        )
        for card, server in self.servers.items():
            with self.subTest(card=card):
                invalid_token = httpx.get(
                    server.url,
                    headers={"Authorization": "Bearer invalid.jwt.token", "Origin": TEST_ORIGIN},
                    timeout=5,
                )
                invalid_origin = httpx.get(
                    server.url,
                    headers={"Authorization": f"Bearer {token}", "Origin": "http://wrong.test"},
                    timeout=5,
                )
                self.assertEqual(invalid_token.status_code, 401)
                self.assertEqual(invalid_origin.status_code, 403)

    def test_configured_unavailable_card_does_not_fall_back_or_block_another(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = {
                "ROBOTIN_ENV_FILE": str(Path(directory) / "not-present.env"),
                "ROBOTIN_JWT_SECRET": TEST_SECRET,
                "ROBOTIN_ORIGIN": TEST_ORIGIN,
                "ROBOTIN_MCP_TIMEOUT_SECONDS": "3",
            }
            environment.update({
                f"{card.upper()}_MCP_URL": server.url
                for card, server in self.servers.items()
            })
            # Citas is configured to a closed port while its simulator stays live elsewhere.
            environment["CITAS_MCP_URL"] = "http://127.0.0.1:1/mcp"
            with patch.dict(os.environ, environment):
                settings = load_settings()
            self.assertNotEqual(settings.servers["citas"]["url"], self.servers["citas"].url)
            gateway = MCPGateway(settings, AuditLogger(Path(directory) / "audit.jsonl"))
            session = AuthenticatedSession(
                Identity("27", "cliente27", "cliente", cliente_id=27),
                session_id="integration-config-test",
                session_expires_at=time.time() + 600,
            )

            async def run():
                snapshots = await gateway.discover_all(session)
                result = await gateway.invoke_tool(session, "base_datos", "listar_vistas", {})
                return snapshots, result

            snapshots, result = asyncio.run(run())
            self.assertEqual(snapshots["citas"].status, "caído")
            self.assertEqual(snapshots["citas"].error_code, "tarjeta_indisponible")
            self.assertEqual(snapshots["base_datos"].status, "en línea")
            self.assertTrue(result)

    def test_gateway_keeps_http_401_and_403_and_other_card_stays_available(self):
        denied_secret = "x" * 48
        wrong_origin = "http://another-origin.test"
        unauthorized_server = RunningMockMCP("soporte", secret=denied_secret).start()
        origin_allowed_server = RunningMockMCP("base_datos", origin=wrong_origin).start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                unauthorized_settings = SimpleNamespace(
                    roles=ROLES,
                    servers={
                        "soporte": {"owner": "soporte-fixture", "url": unauthorized_server.url},
                        "base_datos": {"owner": "base-fixture", "url": self.servers["base_datos"].url},
                    },
                    jwt_secret=TEST_SECRET,
                    origin=TEST_ORIGIN,
                    mcp_timeout_seconds=3,
                )
                unauthorized_gateway = MCPGateway(
                    unauthorized_settings, AuditLogger(Path(directory) / "audit-401.jsonl")
                )
                unauthorized_session = AuthenticatedSession(
                    Identity("27", "cliente27", "cliente", cliente_id=27),
                    session_id="gateway-http-401",
                    session_expires_at=time.time() + 600,
                )

                async def check_unauthorized():
                    snapshots = await unauthorized_gateway.discover_all(unauthorized_session)
                    with self.assertRaises(MCPGatewayError) as raised:
                        await unauthorized_gateway.invoke_tool(
                            unauthorized_session, "soporte", "buscar_producto", {"consulta": "demo", "k": 2}
                        )
                    other_card_result = await unauthorized_gateway.invoke_tool(
                        unauthorized_session, "base_datos", "listar_vistas", {}
                    )
                    return snapshots, raised.exception, other_card_result

                snapshots, error, result = asyncio.run(check_unauthorized())
                self.assertEqual(snapshots["soporte"].http_status, 401)
                self.assertEqual(snapshots["soporte"].error_code, "rechazo_autenticacion")
                self.assertEqual((error.error_code, error.http_status), ("rechazo_autenticacion", 401))
                self.assertEqual(snapshots["base_datos"].status, "en línea")
                self.assertTrue(result)
                audit_401 = (Path(directory) / "audit-401.jsonl").read_text(encoding="utf-8")
                self.assertIn('"http_status":401', audit_401)
                self.assertNotIn(TEST_SECRET, audit_401)
                self.assertNotIn("Bearer", audit_401)

                origin_settings = SimpleNamespace(
                    roles=ROLES,
                    servers={
                        "soporte": {"owner": "soporte-fixture", "url": self.servers["soporte"].url},
                        "base_datos": {"owner": "base-fixture", "url": origin_allowed_server.url},
                    },
                    jwt_secret=TEST_SECRET,
                    origin=wrong_origin,
                    mcp_timeout_seconds=3,
                )
                origin_gateway = MCPGateway(
                    origin_settings, AuditLogger(Path(directory) / "audit-403.jsonl")
                )
                origin_session = AuthenticatedSession(
                    Identity("27", "cliente27", "cliente", cliente_id=27),
                    session_id="gateway-http-403",
                    session_expires_at=time.time() + 600,
                )

                async def check_origin():
                    snapshots = await origin_gateway.discover_all(origin_session)
                    with self.assertRaises(MCPGatewayError) as raised:
                        await origin_gateway.invoke_tool(
                            origin_session, "soporte", "buscar_producto", {"consulta": "demo", "k": 2}
                        )
                    other_card_result = await origin_gateway.invoke_tool(
                        origin_session, "base_datos", "listar_vistas", {}
                    )
                    return snapshots, raised.exception, other_card_result

                snapshots, error, result = asyncio.run(check_origin())
                self.assertEqual(snapshots["soporte"].http_status, 403)
                self.assertEqual(snapshots["soporte"].error_code, "origen_no_autorizado")
                self.assertEqual((error.error_code, error.http_status), ("origen_no_autorizado", 403))
                self.assertEqual(snapshots["base_datos"].status, "en línea")
                self.assertTrue(result)
                audit_403 = (Path(directory) / "audit-403.jsonl").read_text(encoding="utf-8")
                self.assertIn('"http_status":403', audit_403)
                self.assertNotIn(TEST_SECRET, audit_403)
                self.assertNotIn("Bearer", audit_403)
                self.assertNotIn("ORIGIN_NOT_ALLOWED", audit_403)
                self.assertNotIn("fixture origin rejection", audit_403)
        finally:
            origin_allowed_server.stop()
            unauthorized_server.stop()

    def test_gateway_distinguishes_forbidden_role_shapes_from_unknown_http_403(self):
        cases = (
            ("medicina", "top_level", "FORBIDDEN_ROLE", "rechazo_por_rol"),
            ("base_datos", "nested", "FORBIDDEN_ROLE", "rechazo_por_rol"),
            ("soporte", "nested", "UNRECOGNIZED_FIXTURE_CODE", "acceso_denegado"),
        )
        servers = []
        try:
            for card, error_format, error_code, expected_category in cases:
                server = RunningMockMCP(
                    card,
                    denied_role="cliente",
                    role_error_code=error_code,
                    role_error_format=error_format,
                ).start()
                servers.append((server, card, expected_category))

            with tempfile.TemporaryDirectory() as directory:
                for index, (server, card, expected_category) in enumerate(servers):
                    with self.subTest(card=card, category=expected_category):
                        settings = SimpleNamespace(
                            roles=ROLES,
                            servers={card: {"owner": card, "url": server.url}},
                            jwt_secret=TEST_SECRET,
                            origin=TEST_ORIGIN,
                            mcp_timeout_seconds=3,
                        )
                        audit_path = Path(directory) / f"audit-403-{index}.jsonl"
                        gateway = MCPGateway(settings, AuditLogger(audit_path))
                        session = AuthenticatedSession(
                            Identity("27", "cliente27", "cliente", cliente_id=27),
                            session_id=f"gateway-role-403-{index}",
                            session_expires_at=time.time() + 600,
                        )
                        tool, arguments = {
                            "medicina": ("verificar_interacciones", {"medicamentos": ["demo-a", "demo-b"]}),
                            "base_datos": ("consultar", {"sql": "SELECT 1"}),
                            "soporte": ("buscar_producto", {"consulta": "demo", "k": 2}),
                        }[card]

                        async def call_card():
                            if card == "medicina":
                                return await gateway._execute_tool(session, card, tool, arguments)
                            return await gateway.invoke_tool(session, card, tool, arguments)

                        with self.assertRaises(MCPGatewayError) as raised:
                            asyncio.run(call_card())
                        self.assertEqual(raised.exception.error_code, expected_category)
                        self.assertEqual(raised.exception.http_status, 403)
                        self.assertNotIn("FIXTURE_PRIVATE_ERROR_BODY", str(raised.exception))

                        trace = audit_path.read_text(encoding="utf-8")
                        self.assertIn('"http_status":403', trace)
                        self.assertIn(f'"error_code":"{expected_category}"', trace)
                        self.assertNotIn("FORBIDDEN_ROLE", trace)
                        self.assertNotIn("UNRECOGNIZED_FIXTURE_CODE", trace)
                        self.assertNotIn("FIXTURE_PRIVATE_ERROR_BODY", trace)
                        self.assertNotIn(TEST_SECRET, trace)
                        self.assertNotIn("Bearer", trace)
        finally:
            for server, _, _ in reversed(servers):
                server.stop()

    def test_gateway_timeout_classification_is_distinct_from_connection_failure(self):
        self.assertEqual(MCPGateway._error_code(TimeoutError()), "timeout")
        self.assertEqual(MCPGateway._error_code(OSError("fixture")), "tarjeta_indisponible")

    def test_gateway_filters_all_five_cards_for_all_three_roles_over_http(self):
        settings = SimpleNamespace(
            roles=ROLES,
            servers={card: {"owner": card, "url": server.url} for card, server in self.servers.items()},
            jwt_secret=TEST_SECRET,
            origin=TEST_ORIGIN,
            mcp_timeout_seconds=3,
        )
        reset_write_counts()
        with tempfile.TemporaryDirectory() as directory:
            gateway = MCPGateway(settings, AuditLogger(Path(directory) / "audit.jsonl"))
            read_cases = {
                "medicina": ("verificar_interacciones", {"medicamentos": ["demo-a", "demo-b"]}),
                "soporte": ("buscar_producto", {"consulta": "producto demo", "k": 3}),
                "marketing": ("productos_relacionados", {"producto": "producto demo", "n": 3}),
                "base_datos": ("listar_vistas", {}),
                "citas": ("listar_servicios", {}),
            }
            denied_cases = (
                ("cliente", "medicina", "verificar_interacciones", {"medicamentos": ["demo"]}),
                ("cliente", "soporte", "reindexar_catalogo", {}),
                ("cliente", "marketing", "proponer_campana", {"segmento_id": 1}),
                ("cliente", "base_datos", "explicar_consulta", {"sql": "SELECT 1"}),
                ("cliente", "citas", "agenda_sucursal", {"sucursal": "1", "fecha": "2026-12-21"}),
                ("farmaceutico", "base_datos", "explicar_consulta", {"sql": "SELECT 1"}),
                ("gerente", "citas", "agendar_cita", {"servicio": "demo", "sucursal": "1", "inicio": "2026-12-21T09:00:00"}),
            )

            async def run():
                for identity in (
                    Identity("27", "cliente27", "cliente", cliente_id=27),
                    Identity("28", "farmaceutico28", "farmaceutico", sucursal_id=1),
                    Identity("1", "gerente", "gerente"),
                ):
                    session = AuthenticatedSession(
                        identity,
                        session_id=f"role-{identity.role}",
                        session_expires_at=time.time() + 600,
                    )
                    snapshots = await gateway.discover_all(session)
                    role_cards = ROLES["roles"][identity.role]["cards"]
                    for card in settings.servers:
                        if card not in role_cards:
                            self.assertEqual(snapshots[card].status, "sin_acceso", f"{identity.role} -> {card}")
                            continue
                        self.assertEqual(snapshots[card].status, "en línea", f"{identity.role} -> {card}")
                        visible = {tool.name for tool in snapshots[card].capabilities.tools}
                        expected = set(role_cards[card]["tools"])
                        self.assertEqual(visible, expected, f"{identity.role} -> {card}")
                        name, arguments = read_cases[card]
                        self.assertIn(name, expected)
                        result = await gateway.invoke_tool(session, card, name, arguments)
                        self.assertTrue(result, f"{identity.role} -> {card}.{name}")

                    for denied_role, card, name, arguments in denied_cases:
                        if identity.role != denied_role:
                            continue
                        with self.assertRaises(CapabilityDenied):
                            await gateway.invoke_tool(session, card, name, arguments)

            asyncio.run(run())
        self.assertEqual(write_call_count("citas", "agendar_cita"), 0)

    def test_invalid_jwt_and_jwt_without_exp_are_rejected_with_401(self):
        without_exp = jwt.encode(
            {
                "iss": "robotin",
                "sub": "27",
                "rol": "cliente",
                "cliente_id": 27,
                "iat": int(time.time()),
            },
            TEST_SECRET,
            algorithm="HS256",
        )

        async def expect_rejected(token: str) -> None:
            client = self._client(token)
            with self.assertRaises(Exception):
                async with MCPAdapter(client) as adapter:
                    await adapter.list_tools()
            response = httpx.get(
                self.server.url,
                headers={"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN},
                timeout=5,
            )
            self.assertEqual(response.status_code, 401, response.text)

        asyncio.run(expect_rejected("not.a.valid.jwt"))
        asyncio.run(expect_rejected(without_exp))


if __name__ == "__main__":
    unittest.main()
