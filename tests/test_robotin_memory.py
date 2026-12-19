from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from robotin.auth import AuthenticatedSession, Identity
from robotin.memory import ConversationNotFound, ConversationStore, prepare_memory_turn


class ConversationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="robotin-memory-test-")
        self.path = Path(self.temp.name) / "memory.sqlite3"
        self.now = [1_800_000_000.0]
        self.store = ConversationStore(
            self.path,
            retention_days=3,
            max_turns=2,
            clock=lambda: self.now[0],
        )
        self.session = self._session("27", "cliente")
        self.conversation_id = self.store.open_for_session(self.session)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def _session(sub: str, role: str, session_id: str = "test-session"):
        return AuthenticatedSession(
            Identity(sub, f"user-{sub}", role, cliente_id=27 if role == "cliente" else None),
            session_id=session_id,
            session_expires_at=2_000_000_000,
        )

    def test_new_store_instance_restores_same_account_history(self):
        self.store.save_turn(
            self.session,
            self.conversation_id,
            "stable-turn-id",
            "¿Qué significa la cobertura?",
            "La cobertura describe el alcance de una receta.",
        )
        new_session = self._session("27", "cliente", session_id="new-login")
        reopened = ConversationStore(self.path, retention_days=3, max_turns=2, clock=lambda: self.now[0])
        new_conversation_id = reopened.open_for_session(new_session)
        turns = reopened.load_turns(new_session, new_conversation_id)
        self.assertEqual(new_conversation_id, self.conversation_id)
        self.assertEqual([turn.user_text for turn in turns], ["¿Qué significa la cobertura?"])

    def test_dataset_ids_isolate_same_account_and_keep_history_after_restart(self):
        dataset_a = ConversationStore(
            self.path,
            retention_days=3,
            max_turns=2,
            dataset_id="farmacia-base-a",
            clock=lambda: self.now[0],
        )
        conversation_a = dataset_a.open_for_session(self.session)
        dataset_a.save_turn(self.session, conversation_a, "a-turn", "Contenido A", "Respuesta A")

        dataset_b = ConversationStore(
            self.path,
            retention_days=3,
            max_turns=2,
            dataset_id="farmacia-base-b",
            clock=lambda: self.now[0],
        )
        conversation_b = dataset_b.open_for_session(self.session)
        self.assertNotEqual(dataset_a.path, dataset_b.path)
        self.assertNotEqual(conversation_a, conversation_b)
        self.assertEqual(dataset_b.load_turns(self.session, conversation_b), [])
        with self.assertRaises(ConversationNotFound):
            dataset_b.load_turns(self.session, conversation_a)
        with self.assertRaises(ConversationNotFound):
            dataset_b.save_turn(self.session, conversation_a, "b-write", "Intento", "Respuesta")

        restarted_a = ConversationStore(
            self.path,
            retention_days=3,
            max_turns=2,
            dataset_id="farmacia-base-a",
            clock=lambda: self.now[0],
        )
        same_conversation = restarted_a.open_for_session(
            self._session("27", "cliente", session_id="after-restart")
        )
        restored = restarted_a.load_turns(self.session, same_conversation)
        self.assertEqual(same_conversation, conversation_a)
        self.assertEqual([turn.user_text for turn in restored], ["Contenido A"])

    def test_account_ownership_is_checked_for_reads_and_writes(self):
        another_user = self._session("99", "cliente", session_id="other")
        self.store.save_turn(
            self.session,
            self.conversation_id,
            "own-turn",
            "Historial uno",
            "Respuesta uno",
        )
        other_conversation = self.store.open_for_session(another_user)
        self.store.save_turn(
            another_user,
            other_conversation,
            "other-turn",
            "Historial dos",
            "Respuesta dos",
        )
        with self.assertRaises(ConversationNotFound):
            self.store.load_turns(another_user, self.conversation_id)
        with self.assertRaises(ConversationNotFound):
            self.store.save_turn(
                another_user,
                self.conversation_id,
                "other-turn",
                "Pregunta",
                "Respuesta",
            )
        self.assertEqual(self.store.load_turns(self.session, self.conversation_id)[0].user_text, "Historial uno")
        self.assertEqual(self.store.load_turns(another_user, other_conversation)[0].user_text, "Historial dos")

    def test_role_change_does_not_restore_turns_from_another_role(self):
        self.store.save_turn(
            self.session,
            self.conversation_id,
            "client-turn",
            "Pregunta de cliente",
            "Respuesta de cliente",
        )
        changed_role = self._session("27", "gerente", session_id="role-changed")
        same_conversation = ConversationStore(self.path, clock=lambda: self.now[0]).open_for_session(changed_role)
        self.assertEqual(same_conversation, self.conversation_id)
        self.assertEqual(ConversationStore(self.path).load_turns(changed_role, same_conversation), [])

    def test_scope_change_does_not_restore_turns_from_another_scope(self):
        scoped_user = self._session("27", "cliente")
        self.store.save_turn(
            scoped_user,
            self.conversation_id,
            "scoped-turn",
            "Pregunta de la cuenta 27",
            "Respuesta",
        )
        changed_scope = AuthenticatedSession(
            Identity("27", "user-27", "cliente", cliente_id=28),
            session_id="scope-changed",
            session_expires_at=2_000_000_000,
        )
        self.assertEqual(self.store.load_turns(changed_scope, self.conversation_id), [])

    def test_turn_ids_are_idempotent_and_latest_turn_cap_is_enforced(self):
        self.store.save_turn(self.session, self.conversation_id, "t1", "Uno", "Respuesta uno")
        self.store.save_turn(self.session, self.conversation_id, "t1", "Uno duplicado", "No duplicar")
        self.now[0] += 1
        self.store.save_turn(self.session, self.conversation_id, "t2", "Dos", "Respuesta dos")
        self.now[0] += 1
        self.store.save_turn(self.session, self.conversation_id, "t3", "Tres", "Respuesta tres")
        turns = self.store.load_turns(self.session, self.conversation_id)
        self.assertEqual([turn.turn_id for turn in turns], ["t2", "t3"])
        self.assertEqual([turn.user_text for turn in turns], ["Dos", "Tres"])

    def test_expired_turns_are_removed_before_restoration(self):
        self.store.save_turn(self.session, self.conversation_id, "old", "Pregunta vieja", "Respuesta vieja")
        self.now[0] += 4 * 86400
        reopened = self.store.open_for_session(self._session("27", "cliente", session_id="after-expiry"))
        self.assertNotEqual(reopened, self.conversation_id)
        self.assertEqual(self.store.load_turns(self.session, reopened), [])

    def test_sensitive_context_and_tool_turns_are_not_persisted(self):
        self.assertFalse(self.store.save_turn(
            self.session, self.conversation_id, "tool", "Pregunta", "Respuesta", has_tool_activity=True
        ))
        self.assertFalse(self.store.save_turn(
            self.session, self.conversation_id, "mcp", "Pregunta", "Respuesta", has_mcp_context=True
        ))
        self.assertFalse(self.store.save_turn(
            self.session, self.conversation_id, "sensitive", "Mi contraseña es abc", "Respuesta"
        ))
        self.assertFalse(self.store.save_turn(
            self.session, self.conversation_id, "identifier", "Mi usuario id: 27123456", "Respuesta"
        ))
        self.assertEqual(self.store.load_turns(self.session, self.conversation_id), [])

    def test_common_identifiers_are_redacted_in_saved_text(self):
        self.store.save_turn(
            self.session,
            self.conversation_id,
            "redacted",
            "Escríbeme a demo@example.test",
            "El número 555-123-4567 se omitió.",
        )
        turn = self.store.load_turns(self.session, self.conversation_id)[0]
        self.assertNotIn("demo@example.test", turn.user_text)
        self.assertNotIn("555-123-4567", turn.assistant_text)

    def test_policy_excludes_context_and_returns_only_plain_text(self):
        self.assertIsNone(prepare_memory_turn("Pregunta", "Respuesta", has_tool_activity=True))
        self.assertIsNone(prepare_memory_turn("Pregunta", "Respuesta", has_mcp_context=True))
        self.assertEqual(prepare_memory_turn("Pregunta", "Respuesta"), ("Pregunta", "Respuesta"))


if __name__ == "__main__":
    unittest.main()
