from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import bcrypt
import jwt
import yaml
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool

from robotin.agent import _FallbackChatModel, create_chat_model, run_turn
from robotin.audit import AuditLogger
from robotin.auth import (
    AUTH_QUERY,
    AuthenticatedSession,
    AuthenticationError,
    Identity,
    SessionExpired,
    authenticate_user,
    verify_jwt,
)
from robotin.confirmations import ConfirmationError, PendingActionStore
from robotin.mcp_gateway import (
    CardSnapshot,
    MCPGateway,
    render_resource_uri,
    validate_prompt_arguments,
)
from robotin.mocks.server import PARAMETERS, create_server
from robotin.permissions import CapabilityDenied, filter_capabilities, require_allowed


ROOT = Path(__file__).resolve().parents[1]
ROLES = yaml.safe_load((ROOT / "contracts" / "roles.yaml").read_text(encoding="utf-8"))


class _Cursor:
    def __init__(self, row):
        self.row = row
        self.query = None
        self.parameters = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query, parameters):
        self.query, self.parameters = query, parameters

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self, row):
        self.cursor_value = _Cursor(row)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def cursor(self):
        return self.cursor_value


class AuthTests(unittest.TestCase):
    def test_login_bcrypt_and_role_claims_are_scoped(self):
        encoded = bcrypt.hashpw(b"example-only", bcrypt.gensalt()).decode()
        observed = {}

        def connect(dsn, **kwargs):
            observed["dsn"] = dsn
            observed["kwargs"] = kwargs
            connection = _Connection((27, "cliente27", encoded, "cliente", 27, None))
            observed["connection"] = connection
            return connection

        secret = "local-test-key-that-is-at-least-32-bytes"
        session = authenticate_user("postgresql://local", "cliente27", "example-only", secret, 480, connect)
        claims = verify_jwt(session.token, secret)
        self.assertEqual(claims["iss"], "robotin")
        self.assertEqual(claims["sub"], "27")
        self.assertEqual(claims["rol"], "cliente")
        self.assertEqual(claims["cliente_id"], 27)
        self.assertNotIn("sucursal_id", claims)
        self.assertEqual(claims["exp"] - claims["iat"], 300)
        self.assertEqual(observed["connection"].cursor_value.parameters, ("cliente27",))
        self.assertIn("FROM farmacia.vw_auth_usuarios", observed["connection"].cursor_value.query)
        self.assertIn("WHERE usuario = %s", AUTH_QUERY)

    def test_bad_password_and_expired_session(self):
        encoded = bcrypt.hashpw(b"correct", bcrypt.gensalt()).decode()
        row = (1, "gerente_demo", encoded, "gerente", None, None)
        with self.assertRaises(AuthenticationError):
            authenticate_user("dsn", "gerente_demo", "wrong", "secret", connect=lambda *a, **k: _Connection(row))
        session = AuthenticatedSession(Identity("1", "gerente_demo", "gerente"), session_expires_at=1100)
        with self.assertRaises(SessionExpired):
            session.ensure_token("secret", now=1100)

    def test_valid_session_renews_short_jwt(self):
        import time

        now = time.time()
        secret = "s" * 32
        session = AuthenticatedSession(Identity("1", "gerente_demo", "gerente"), session_expires_at=now + 5000)
        old = session.ensure_token(secret, now=now)
        new = session.ensure_token(secret, now=now + 286)
        self.assertNotEqual(old, new)
        claims = jwt.decode(
            new,
            secret,
            algorithms=["HS256"],
            issuer="robotin",
            options={"verify_iat": False, "verify_exp": False},
        )
        self.assertEqual(claims["sub"], "1")


class PermissionTests(unittest.TestCase):
    def test_role_filters_and_server_side_denial(self):
        capabilities = filter_capabilities(
            ROLES,
            "cliente",
            "citas",
            [{"name": name} for name in PARAMETERS["citas"]],
            [{"uri": "citas://servicios"}, {"uri": "citas://agenda"}],
            [{"uriTemplate": "citas://agenda/{sucursal}/{fecha}"}],
            [{"name": "agendar_guiado"}, {"name": "resumen_agenda"}],
        )
        self.assertEqual(
            {tool["name"] for tool in capabilities.tools},
            {"listar_servicios", "consultar_disponibilidad", "agendar_cita", "mis_citas", "cancelar_cita"},
        )
        self.assertEqual(len(capabilities.resource_templates), 0)
        self.assertEqual({prompt["name"] for prompt in capabilities.prompts}, {"agendar_guiado"})
        with self.assertRaisesRegex(CapabilityDenied, "citas.agenda_sucursal"):
            require_allowed(ROLES, "cliente", "citas", "tool", "agenda_sucursal")

    def test_resource_template_and_prompt_arguments_are_validated(self):
        uri = render_resource_uri("citas://agenda/{sucursal}/{fecha}", {"sucursal": "zona 1", "fecha": "2026-12-17"})
        self.assertEqual(uri, "citas://agenda/zona%201/2026-12-17")
        with self.assertRaises(ValueError):
            render_resource_uri("citas://agenda/{sucursal}/{fecha}", {"sucursal": "zona 1"})
        prompt = {"arguments": [{"name": "pregunta", "required": True}]}
        validate_prompt_arguments(prompt, {"pregunta": "¿Horario?"})
        with self.assertRaises(ValueError):
            validate_prompt_arguments(prompt, {})


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.identity = Identity("22", "cliente22", "cliente", cliente_id=22)
        self.session = AuthenticatedSession(self.identity, session_id="session-1", session_expires_at=9999999999)
        self.store = PendingActionStore()
        self.gateway = MCPGateway(
            type("Settings", (), {"roles": ROLES, "jwt_secret": "unused", "servers": {}, "origin": ""})(),
            AuditLogger(Path(self.temp.name) / "audit.jsonl"),
            self.store,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_cancel_never_calls_mcp_and_confirmation_is_single_use(self):
        call = self.gateway._execute_tool = AsyncMock(return_value={"estado": "ok"})
        asyncio.run(self.gateway.invoke_tool(self.session, "citas", "agendar_cita", {"servicio": "demo", "sucursal": "s1", "inicio": "10:00"}))
        action_id = self.store.list_for_session(self.identity, "session-1")[0].action_id
        self.gateway.cancel_write(self.session, action_id)
        call.assert_not_awaited()
        with self.assertRaises(ConfirmationError):
            asyncio.run(self.gateway.confirm_write(self.session, action_id))
        asyncio.run(self.gateway.invoke_tool(self.session, "citas", "agendar_cita", {"servicio": "demo", "sucursal": "s1", "inicio": "10:00"}))
        action_id = self.store.list_for_session(self.identity, "session-1")[0].action_id
        result = asyncio.run(self.gateway.confirm_write(self.session, action_id))
        self.assertEqual(result["estado"], "ok")
        call.assert_awaited_once()
        with self.assertRaises(ConfirmationError):
            asyncio.run(self.gateway.confirm_write(self.session, action_id))

    def test_expiration_and_session_discard_remove_pending_confirmation(self):
        now = [100.0]
        store = PendingActionStore(ttl_seconds=10, clock=lambda: now[0])
        action = store.create(self.identity, "session-1", "citas", "agendar_cita", {"inicio": "10:00"})
        now[0] = 111.0
        with self.assertRaisesRegex(ConfirmationError, "venció"):
            store.get(action.action_id, self.identity, "session-1")
        another = store.create(self.identity, "session-1", "citas", "agendar_cita", {"inicio": "11:00"})
        store.discard_session("session-1")
        self.assertEqual(store.list_for_session(self.identity, "session-1"), [])
        with self.assertRaises(ConfirmationError):
            store.get(another.action_id, self.identity, "session-1")

    def test_write_timeout_is_reported_uncertain_without_retry(self):
        class TimedClient:
            def __init__(self):
                self.calls = 0
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return None
            async def call_tool(self, *args, **kwargs):
                self.calls += 1
                raise TimeoutError()

        client = TimedClient()
        self.gateway._new_client = lambda *args: client
        with self.assertRaisesRegex(RuntimeError, "(?i)resultado incierto"):
            asyncio.run(self.gateway._execute_tool(
                self.session,
                "citas",
                "agendar_cita",
                {"servicio": "demo", "sucursal": "s1", "inicio": "10:00"},
            ))
        self.assertEqual(client.calls, 1)


class AgentTests(unittest.TestCase):
    def test_langgraph_chains_three_tools_and_keeps_multi_turn_messages(self):
        calls = []
        observed_history = []
        tools = []
        for index in range(3):
            async def handler(_index=index):
                calls.append(_index)
                return f"resultado-{_index}"
            tools.append(StructuredTool.from_function(coroutine=handler, name=f"tool_{index}", description="fixture"))

        class _Bound:
            def __init__(self):
                self.turn = 0
            async def ainvoke(self, messages):
                observed_history.extend(messages)
                if self.turn < len(tools):
                    message = AIMessage(content="", tool_calls=[{"name": tools[self.turn].name, "args": {}, "id": f"call-{self.turn}"}])
                else:
                    message = AIMessage(content="Tres herramientas encadenadas.")
                self.turn += 1
                return message

        class _Model:
            def bind_tools(self, bound_tools):
                return _Bound()

        previous = [HumanMessage(content="pregunta previa"), AIMessage(content="respuesta previa")]
        result = asyncio.run(run_turn(_Model(), tools, previous, "consulta", "contexto de prueba"))
        self.assertEqual(calls, [0, 1, 2])
        self.assertTrue(any(getattr(message, "content", "") == "pregunta previa" for message in observed_history))
        self.assertTrue(any(getattr(message, "content", "") == "respuesta previa" for message in observed_history))
        self.assertIn("Tres herramientas", result[-1].content)

    def test_primary_provider_falls_back_and_missing_key_uses_local_backup(self):
        class Bound:
            def __init__(self, name):
                self.name = name
            def with_fallbacks(self, fallbacks):
                return self.name, [item.name for item in fallbacks]

        class Provider:
            def __init__(self, name):
                self.name = name
            def bind_tools(self, tools):
                return Bound(self.name)

        bound = _FallbackChatModel(Provider("groq"), Provider("ollama")).bind_tools([])
        self.assertEqual(bound, ("groq", ["ollama"]))

        settings = type("Settings", (), {
            "llm_provider": "groq",
            "groq_api_key": None,
            "ollama_model": "local-demo",
            "ollama_base_url": "http://localhost:11434",
        })()
        sentinel = object()
        with patch("robotin.agent._ollama_model", return_value=sentinel):
            self.assertIs(create_chat_model(settings), sentinel)


class AuditTests(unittest.TestCase):
    def test_marketing_trace_keeps_model_metadata_and_redacts_customer_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.jsonl"
            audit = AuditLogger(path)
            result = ('{"cliente_id":23,"fecha_corte":"2026-11-29",'
                      '"version_modelo":"abandono-v1.0.0-20261129","telefono":"5555-1234","edad":30}')
            trace = audit.log_capability("1", "gerente", "tool", "marketing", "riesgo_abandono", {}, result)
            self.assertEqual(trace["result"]["fecha_corte"], "2026-11-29")
            self.assertEqual(trace["result"]["version_modelo"], "abandono-v1.0.0-20261129")
            self.assertEqual(trace["result"]["cliente_id"], "[omitido]")
            self.assertEqual(trace["result"]["edad"], "[omitido]")
            self.assertNotIn("5555-1234", path.read_text(encoding="utf-8"))

    def test_trace_omits_secrets_and_personal_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.jsonl"
            audit = AuditLogger(path)
            audit.log_capability("1", "cliente", "tool", "medicina", "diagnosticar", {"sintomas": "tos", "password": "fake"}, {"correo": "demo@example.test"})
            contents = path.read_text(encoding="utf-8")
            self.assertNotIn("tos", contents)
            self.assertNotIn("fake", contents)
            self.assertNotIn("demo@example.test", contents)


class MockServerTests(unittest.TestCase):
    def test_all_five_servers_construct(self):
        self.assertEqual(set(PARAMETERS), {"medicina", "soporte", "marketing", "base_datos", "citas"})
        for card in PARAMETERS:
            self.assertIn(card, create_server(card).name)


class MCPFailureTests(unittest.TestCase):
    def test_one_unavailable_card_does_not_block_the_others(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = type("Settings", (), {
                "roles": ROLES,
                "servers": {card: {"owner": "fixture"} for card in PARAMETERS},
                "jwt_secret": "unused",
                "origin": "",
            })()
            gateway = MCPGateway(settings, AuditLogger(Path(directory) / "audit.jsonl"))

            async def discover(session, card):
                if card == "citas":
                    raise ConnectionError("fixture unavailable")
                return CardSnapshot(card, "fixture", "en línea")

            gateway.discover_card = AsyncMock(side_effect=discover)
            snapshot = asyncio.run(gateway.discover_all(AuthenticatedSession(
                Identity("1", "gerente", "gerente"),
                session_expires_at=9999999999,
            )))
            self.assertEqual(snapshot["citas"].status, "caído")
            self.assertEqual(snapshot["citas"].error_code, "tarjeta_indisponible")
            self.assertTrue(all(snapshot[card].status == "en línea" for card in PARAMETERS if card != "citas"))


if __name__ == "__main__":
    unittest.main()
