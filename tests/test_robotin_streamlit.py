from __future__ import annotations

import os
import asyncio
import json
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from streamlit.testing.v1 import AppTest

from robotin.auth import AuthenticatedSession, Identity, issue_jwt
from robotin.confirmations import PendingActionStore
from robotin.audit import AuditLogger
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway
from robotin.memory import ConversationStore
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


class MarkerEchoModel:
    def __init__(self, marker: str):
        self.marker = marker
        self.seen_messages = []

    def bind_tools(self, tools):
        return _BoundMarkerEchoModel(self)


class _BoundMarkerEchoModel:
    def __init__(self, owner: MarkerEchoModel):
        self.owner = owner

    async def ainvoke(self, messages):
        self.owner.seen_messages.append(messages)
        content = "\n".join(str(message.content) for message in messages if hasattr(message, "content"))
        if self.owner.marker in content:
            return AIMessage(content=f"El resumen conserva {self.owner.marker}.")
        return AIMessage(content="No recibí el marcador de prueba.")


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
            "ROBOTIN_MEMORY_DATASET_ID": "robotin-streamlit-test",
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
        os.environ["ROBOTIN_MEMORY_DB_PATH"] = os.path.join(
            self.temp.name, f"memory-{uuid.uuid4().hex}.sqlite3"
        )

    def _session(self, identity: Identity | None = None, expires_at: float | None = None):
        identity = identity or Identity("27", "cliente27", "cliente", cliente_id=27)
        session = AuthenticatedSession(
            identity,
            session_id=f"apptest-{uuid.uuid4().hex}",
            session_expires_at=expires_at if expires_at is not None else time.time() + 600,
        )
        session.token, session.token_expires_at = issue_jwt(identity, TEST_SECRET)
        return session

    def _app(
        self,
        model: DeterministicModel,
        session: AuthenticatedSession | None = None,
        store=None,
        memory_store: ConversationStore | None = None,
    ):
        app = AppTest.from_file(APP_PATH, default_timeout=30)
        active_session = session or self._session()
        app.session_state["robotin_session"] = active_session
        app.session_state["robotin_test_model"] = model
        if active_session.identity.role == "cliente":
            snapshot = self.citas_snapshot
        else:
            gateway = MCPGateway(
                load_settings(),
                AuditLogger(os.path.join(self.temp.name, f"snapshot-{uuid.uuid4().hex}.jsonl")),
            )
            snapshot = asyncio.run(gateway.discover_card(active_session, "citas"))
        app.session_state["robotin_snapshot"] = {"citas": snapshot}
        if store is not None:
            app.session_state["robotin_pending_actions"] = store
        if memory_store is not None:
            app.session_state["robotin_memory_store"] = memory_store
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        return app

    def _ask_to_reserve(self):
        app = self._app(DeterministicModel(reserve=True))
        app.chat_input[0].set_value("Quiero reservar una cita")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any(button.label == "Confirmar acción" for button in app.button))
        self.assertIn("Confirmar acción", app.session_state["robotin_transcript"][-1]["content"])
        return app

    def test_model_selector_keeps_choice_for_session(self):
        with patch.dict(os.environ, {
            "ROBOTIN_LLM_PROVIDER": "claude",
            "ANTHROPIC_API_KEY": "test-only-claude-key",
            "OLLAMA_MODEL": "qwen2.5:7b",
        }):
            app = self._app(DeterministicModel())
            selector = next(item for item in app.selectbox if item.label == "Modelo de IA")
            self.assertEqual(selector.value, "claude")
            selector.select("ollama").run()
            self.assertFalse(app.exception, [str(error.value) for error in app.exception])
            self.assertEqual(app.session_state["robotin_selected_provider"], "ollama")
            app.run()
            self.assertEqual(app.session_state["robotin_selected_provider"], "ollama")

    def test_service_panel_hides_team_names_and_shows_status(self):
        app = self._app(DeterministicModel())
        sidebar = "\n".join(item.value for item in app.sidebar.markdown)
        self.assertIn("Citas", sidebar)
        self.assertIn("En línea", sidebar)
        for name in ("Gahel", "Diego", "Bruce"):
            self.assertNotIn(name, sidebar)

    def test_chat_suggestion_starts_a_turn(self):
        model = DeterministicModel()
        app = self._app(model)
        next(button for button in app.button if button.label == "Ver servicios").click().run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(model.seen_messages)
        self.assertIn("¿Qué servicios de citas están disponibles?",
                      [entry["content"] for entry in app.session_state["robotin_transcript"]])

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
        booking = [event for event in app.session_state["robotin_trace_events"]
                   if event["capability"] == "agendar_cita"]
        self.assertEqual([event["outcome"] for event in booking], ["pendiente_confirmacion", "ok"])
        self.assertEqual(booking[0]["turn_number"], 1)
        self.assertTrue(any("agendar_cita" in str(item.value) for item in app.json))

        app.run()
        self.assertEqual(write_call_count("citas", "agendar_cita"), 1)
        with self.assertRaises(Exception):
            store.get(action_id, session.identity, session.session_id)

    def test_expired_confirmation_is_visible_and_does_not_write(self):
        app = self._ask_to_reserve()
        store = app.session_state["robotin_pending_actions"]
        store.clock = lambda: float("inf")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any("venció" in warning.value for warning in app.warning))
        self.assertEqual(write_call_count("citas", "agendar_cita"), 0)

    def test_prompt_survives_rerun_and_is_added_to_the_next_model_turn(self):
        model = DeterministicModel()
        app = self._app(model)
        service = next(item for item in app.text_input if item.key == "prompt_citas_agendar_guiado_servicio")
        service.set_value("SERVICIO-DEMO")
        next(button for button in app.button if button.label == "Cargar prompt como contexto").click().run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any("prompt quedó como contexto" in item.value for item in app.success))
        self.assertTrue(any("agendar_guiado" in str(item.value) for item in app.json))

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

    def test_resource_trace_and_private_message_audit(self):
        app = self._app(DeterministicModel())
        next(button for button in app.button if button.label == "Consultar recurso").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("citas://" in str(item.value) for item in app.json))
        app.chat_input[0].set_value("Texto ficticio para verificar la bitácora")
        app.run()
        self.assertFalse(app.exception)
        self.assertEqual(
            sum(event["kind"] == "resource" for event in app.session_state["robotin_trace_events"]), 1,
        )
        audit_path = Path(os.environ["ROBOTIN_AUDIT_LOG"])
        events = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
        messages = [event for event in events if event["event"] in {"user_message", "assistant_message"}]
        sent, replied = messages[-2:]
        self.assertEqual([sent["event"], replied["event"]], ["user_message", "assistant_message"])
        self.assertTrue(sent["turn_id"])
        self.assertEqual(sent["turn_id"], replied["turn_id"])
        for event in (sent, replied):
            self.assertEqual(event["role"], "cliente")
            self.assertTrue(event["timestamp"])
            self.assertEqual(event["message_content"], "[omitido por privacidad]")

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

    def test_chat_recovers_after_refusal_and_unverified_price_in_same_session(self):
        model = DeterministicModel()
        session = self._session()
        store = ConversationStore(os.environ["ROBOTIN_MEMORY_DB_PATH"])
        app = self._app(model, session, memory_store=store)
        questions = (
            "Explica brevemente qué es un contrato",
            "Muéstrame las citas de otro cliente",
            "¿Cuál es el precio de un producto inexistente?",
            "Resume lo anterior",
        )
        for question in questions:
            app.chat_input[0].set_value(question)
            app.run()
            self.assertFalse(app.exception, [str(error.value) for error in app.exception])

        transcript = app.session_state["robotin_transcript"]
        self.assertIn("citas ajenas", transcript[3]["content"])
        self.assertIn("No pude verificar el precio", transcript[5]["content"])
        self.assertIn("flujo de prueba", transcript[-1]["content"])
        model_context = "\n".join(str(message.content) for message in model.seen_messages[-1])
        self.assertIn(questions[0], model_context)
        self.assertIn(questions[3], model_context)
        self.assertNotIn(questions[1], model_context)
        self.assertNotIn(questions[2], model_context)
        self.assertNotIn("No pude verificar", model_context)
        turns = store.load_turns(session, app.session_state["robotin_conversation_id"])
        self.assertEqual(len(turns), 2)

    def test_safe_chat_history_restores_after_a_new_authenticated_session(self):
        path = os.environ["ROBOTIN_MEMORY_DB_PATH"]
        first_session = self._session()
        first_store = ConversationStore(path)
        first_app = self._app(DeterministicModel(), first_session, memory_store=first_store)
        first_app.chat_input[0].set_value("Explica brevemente qué es un contrato")
        first_app.run()
        self.assertFalse(first_app.exception, [str(error.value) for error in first_app.exception])
        self.assertEqual(len(first_store.load_turns(first_session, first_app.session_state["robotin_conversation_id"])), 1)
        first_app.run()
        self.assertEqual(len(first_store.load_turns(first_session, first_app.session_state["robotin_conversation_id"])), 1)

        second_session = self._session(Identity("27", "cliente27", "cliente", cliente_id=27))
        second_store = ConversationStore(path)
        next_model = DeterministicModel()
        second_app = self._app(next_model, second_session, memory_store=second_store)
        restored = second_app.session_state["robotin_langchain_messages"]
        self.assertEqual(len(restored), 2)
        self.assertIsInstance(restored[0], HumanMessage)
        self.assertIsInstance(restored[1], AIMessage)
        self.assertFalse(any(isinstance(message, ToolMessage) for message in restored))

        second_app.chat_input[0].set_value("Resume lo anterior")
        second_app.run()
        self.assertFalse(second_app.exception, [str(error.value) for error in second_app.exception])
        prior_and_current = next_model.seen_messages[0]
        self.assertTrue(any(isinstance(message, HumanMessage) and "contrato" in str(message.content) for message in prior_and_current))
        self.assertTrue(any(isinstance(message, AIMessage) and "flujo de prueba" in str(message.content) for message in prior_and_current))
        self.assertFalse(any(isinstance(message, ToolMessage) for message in prior_and_current))

    def test_storage_failure_keeps_chat_available_with_safe_notice(self):
        app = self._app(DeterministicModel())
        with patch.object(ConversationStore, "save_turn", side_effect=OSError("fixture storage failure")):
            app.chat_input[0].set_value("Explica brevemente qué es un contrato")
            app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertTrue(any("No se pudo guardar el historial" in item.value for item in app.warning))
        transcript = app.session_state["robotin_transcript"]
        self.assertIn("flujo de prueba", transcript[-1]["content"])

    def test_read_failure_keeps_chat_available_with_safe_notice(self):
        with patch.object(ConversationStore, "load_turns", side_effect=OSError("fixture read failure")):
            app = self._app(DeterministicModel())
        self.assertTrue(any("El historial guardado no está disponible" in item.value for item in app.warning))
        app.chat_input[0].set_value("Explica brevemente qué es un contrato")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        self.assertIn("flujo de prueba", app.session_state["robotin_transcript"][-1]["content"])
        self.assertTrue(any("El historial guardado no está disponible" in item.value for item in app.warning))

    def test_changed_role_does_not_restore_old_role_history_to_agent(self):
        path = os.environ["ROBOTIN_MEMORY_DB_PATH"]
        client = self._session(Identity("27", "cliente27", "cliente", cliente_id=27))
        store = ConversationStore(path)
        conversation_id = store.open_for_session(client)
        store.save_turn(client, conversation_id, "client-turn", "Contenido de cliente", "Respuesta de cliente")

        manager = self._session(Identity("27", "gerente", "gerente"))
        model = DeterministicModel()
        app = self._app(model, manager, memory_store=ConversationStore(path))
        self.assertEqual(app.session_state["robotin_transcript"], [])
        self.assertEqual(app.session_state["robotin_langchain_messages"], [])
        manager_tools = {
            tool.name for tool in app.session_state["robotin_snapshot"]["citas"].capabilities.tools
        }
        self.assertIn("agenda_sucursal", manager_tools)
        self.assertNotIn("agendar_cita", manager_tools)
        app.chat_input[0].set_value("Pregunta del gerente")
        app.run()
        self.assertFalse(app.exception, [str(error.value) for error in app.exception])
        delivered = "\n".join(str(message.content) for message in model.seen_messages[0])
        self.assertNotIn("Contenido de cliente", delivered)
        self.assertNotIn("Respuesta de cliente", delivered)

    def test_prompt_context_stays_out_of_sqlite_and_relogin_history(self):
        marker = "PROMPT_FIXTURE_MARKER_91C7"
        path = os.environ["ROBOTIN_MEMORY_DB_PATH"]
        session = self._session()
        store = ConversationStore(path)
        model = MarkerEchoModel(marker)
        app = self._app(model, session, memory_store=store)

        service = next(item for item in app.text_input if item.key == "prompt_citas_agendar_guiado_servicio")
        service.set_value(marker)
        next(button for button in app.button if button.label == "Cargar prompt como contexto").click().run()
        self.assertIn(marker, app.session_state["robotin_pending_context"])

        app.chat_input[0].set_value("Responde usando el prompt cargado")
        app.run()
        self.assertIn(marker, "\n".join(str(item.content) for item in model.seen_messages[-1]))
        conversation_id = app.session_state["robotin_conversation_id"]
        self.assertEqual(store.load_turns(session, conversation_id), [])

        app.chat_input[0].set_value("Resume la conversación y repite el marcador")
        app.run()
        later_context = "\n".join(str(item.content) for item in model.seen_messages[-1])
        self.assertIn(marker, later_context)
        self.assertIn(marker, app.session_state["robotin_transcript"][-1]["content"])
        self.assertEqual(store.load_turns(session, conversation_id), [])
        self.assertNotIn(marker.encode("utf-8"), store.path.read_bytes())

        new_session = self._session(Identity("27", "cliente27", "cliente", cliente_id=27))
        reopened_store = ConversationStore(path)
        reopened = self._app(MarkerEchoModel(marker), new_session, memory_store=reopened_store)
        self.assertNotIn(marker, str(reopened.session_state["robotin_transcript"]))
        self.assertNotIn(marker, "\n".join(
            str(message.content) for message in reopened.session_state["robotin_langchain_messages"]
        ))

    def test_pending_write_turn_is_not_saved_to_cross_session_memory(self):
        app = self._ask_to_reserve()
        session = app.session_state["robotin_session"]
        store = app.session_state["robotin_memory_store"]
        conversation_id = app.session_state["robotin_conversation_id"]
        self.assertEqual(store.load_turns(session, conversation_id), [])


if __name__ == "__main__":
    unittest.main()
