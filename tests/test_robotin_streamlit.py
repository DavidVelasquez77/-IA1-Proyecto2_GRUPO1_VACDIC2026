from __future__ import annotations

import os
import asyncio
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from robotin.auth import AuthenticatedSession, Identity, issue_jwt
from robotin.confirmations import PendingActionStore
from robotin.audit import AuditLogger
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway
from robotin.mocks.server import reset_write_counts, write_call_count
from robotin_test_support import RunningMockMCP, TEST_ORIGIN, TEST_SECRET


ROOT = os.path.dirname(os.path.dirname(__file__))
APP_PATH = os.path.join(ROOT, "robotin", "app.py")


class DeterministicModel:
    def __init__(self, reserve: bool = False):
        self.reserve = reserve
        self.reservation_requested = False
        self.seen_messages = []

    def bind_tools(self, tools):
        self.tool_names = {tool.name for tool in tools}
        return _BoundDeterministicModel(self)


class _BoundDeterministicModel:
    def __init__(self, owner: DeterministicModel):
        self.owner = owner

    async def ainvoke(self, messages):
        self.owner.seen_messages.append(messages)
        if self.owner.reserve and not self.owner.reservation_requested:
            self.owner.reservation_requested = True
            tool_name = "citas__agendar_cita"
            if tool_name not in self.owner.tool_names:
                raise AssertionError("El modelo de prueba no recibió agendar_cita")
            return AIMessage(content="", tool_calls=[{
                "name": tool_name,
                "args": {
                    "servicio": "SERVICIO-DEMO",
                    "sucursal": "SUC-DEMO",
                    "inicio": "2026-12-21T09:00:00",
                },
                "id": "write-call-1",
            }])
        return AIMessage(content="Listo, dejé la solicitud procesada por el flujo de prueba.")


class StreamlitFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="robotin-streamlit-test-")
        cls.mcp = RunningMockMCP("citas").start()
        environment = {
            "ROBOTIN_TEST_MODE": "1",
            "ROBOTIN_AUTH_DSN": "postgresql://fixture-only",
            "ROBOTIN_JWT_SECRET": TEST_SECRET,
            "ROBOTIN_ORIGIN": TEST_ORIGIN,
            "ROBOTIN_AUDIT_LOG": os.path.join(cls.temp.name, "audit.jsonl"),
            "ROBOTIN_MCP_TIMEOUT_SECONDS": "5",
            "ROBOTIN_SESSION_TTL_MINUTES": "480",
            "ROBOTIN_LLM_PROVIDER": "groq",
            "MEDICINA_MCP_URL": "http://127.0.0.1:1/mcp",
            "SOPORTE_MCP_URL": "http://127.0.0.1:1/mcp",
            "MARKETING_MCP_URL": "http://127.0.0.1:1/mcp",
            "BASE_DATOS_MCP_URL": "http://127.0.0.1:1/mcp",
            "CITAS_MCP_URL": cls.mcp.url,
        }
        cls._env_patch = patch.dict(os.environ, environment)
        cls._env_patch.start()
        identity = Identity("27", "cliente27", "cliente", cliente_id=27)
        session = AuthenticatedSession(identity, session_expires_at=time.time() + 600)
        session.token, session.token_expires_at = issue_jwt(identity, TEST_SECRET)
        settings = load_settings()
        gateway = MCPGateway(settings, AuditLogger(os.path.join(cls.temp.name, "snapshot-audit.jsonl")))
        cls.citas_snapshot = asyncio.run(gateway.discover_card(session, "citas"))

    @classmethod
    def tearDownClass(cls):
        cls._env_patch.stop()
        cls.mcp.stop()
        cls.temp.cleanup()

    def setUp(self):
        reset_write_counts()

    def _session(self, identity: Identity | None = None, expires_at: float | None = None):
        identity = identity or Identity("27", "cliente27", "cliente", cliente_id=27)
        session = AuthenticatedSession(
            identity,
            session_id=f"apptest-{uuid.uuid4().hex}",
            session_expires_at=expires_at if expires_at is not None else time.time() + 600,
        )
        session.token, session.token_expires_at = issue_jwt(identity, TEST_SECRET)
        return session

    def _app(self, model: DeterministicModel, session: AuthenticatedSession | None = None, store=None):
        app = AppTest.from_file(APP_PATH, default_timeout=30)
        app.session_state["robotin_session"] = session or self._session()
        app.session_state["robotin_test_model"] = model
        app.session_state["robotin_snapshot"] = {"citas": self.citas_snapshot}
        if store is not None:
            app.session_state["robotin_pending_actions"] = store
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        return app

    def _ask_to_reserve(self):
        app = self._app(DeterministicModel(reserve=True))
        app.chat_input[0].set_value("Quiero reservar una cita")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any(button.label == "Confirmar acción" for button in app.button))
        return app

    def test_cancel_from_ui_keeps_write_counter_at_zero_across_reruns(self):
        app = self._ask_to_reserve()
        session = app.session_state["robotin_session"]
        store = app.session_state["robotin_pending_actions"]
        actions = store.list_for_session(session.identity, session.session_id)
        self.assertEqual(len(actions), 1)
        self.assertEqual(write_call_count("citas", "agendar_cita"), 0)
        self.assertEqual(store.list_for_session(Identity("999", "other", "cliente", cliente_id=999), session.session_id), [])
        self.assertEqual(store.list_for_session(session.identity, "another-session"), [])

        next(button for button in app.button if button.label == "Cancelar").click().run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertEqual(write_call_count("citas", "agendar_cita"), 0)
        self.assertEqual(store.list_for_session(session.identity, session.session_id), [])
        app.run()
        self.assertEqual(write_call_count("citas", "agendar_cita"), 0)

    def test_confirm_from_ui_calls_once_and_rerun_or_reuse_does_not_repeat(self):
        app = self._ask_to_reserve()
        session = app.session_state["robotin_session"]
        store = app.session_state["robotin_pending_actions"]
        action_id = store.list_for_session(session.identity, session.session_id)[0].action_id

        next(button for button in app.button if button.label == "Confirmar acción").click().run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertEqual(write_call_count("citas", "agendar_cita"), 1)
        self.assertEqual(store.list_for_session(session.identity, session.session_id), [])
        self.assertTrue(any("respondió a la acción confirmada" in item.value for item in app.info))

        app.run()
        self.assertEqual(write_call_count("citas", "agendar_cita"), 1)
        with self.assertRaises(Exception):
            store.get(action_id, session.identity, session.session_id)

    def test_prompt_survives_rerun_and_is_added_to_the_next_model_turn(self):
        model = DeterministicModel()
        app = self._app(model)
        service = next(item for item in app.text_input if item.key == "prompt_citas_agendar_guiado_servicio")
        service.set_value("SERVICIO-DEMO")
        next(button for button in app.button if button.label == "Cargar prompt como contexto").click().run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any("prompt quedó como contexto" in item.value for item in app.success))

        app.chat_input[0].set_value("Resume el servicio elegido")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        all_content = "\n".join(
            str(message.content)
            for turn in model.seen_messages
            for message in turn
            if hasattr(message, "content")
        )
        self.assertIn("Plantilla ficticia citas.agendar_guiado", all_content)
        self.assertIn("SERVICIO-DEMO", all_content)

    def test_missing_required_prompt_argument_shows_validation_error(self):
        app = self._app(DeterministicModel())
        next(button for button in app.button if button.label == "Cargar prompt como contexto").click().run()
        self.assertTrue(any("Faltan" in item.value for item in app.error))
        self.assertEqual(app.session_state.get("robotin_pending_context", ""), "")

    def test_logout_and_expired_session_clear_pending_actions(self):
        session = self._session()
        store = PendingActionStore()
        store.create(session.identity, session.session_id, "citas", "agendar_cita", {"servicio": "demo"})
        app = self._app(DeterministicModel(), session, store)
        next(button for button in app.button if button.label == "Cerrar sesión").click().run()
        self.assertEqual(store.list_for_session(session.identity, session.session_id), [])
        self.assertNotIn("robotin_session", app.session_state)

        expired_session = self._session(expires_at=time.time() - 1)
        expired_store = PendingActionStore()
        expired_store.create(expired_session.identity, expired_session.session_id, "citas", "agendar_cita", {"servicio": "demo"})
        expired_app = self._app(DeterministicModel(), expired_session, expired_store)
        self.assertEqual(expired_store.list_for_session(expired_session.identity, expired_session.session_id), [])
        self.assertNotIn("robotin_session", expired_app.session_state)


if __name__ == "__main__":
    unittest.main()
