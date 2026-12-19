from __future__ import annotations

import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from robotin.audit import sanitize
from robotin.auth import AuthenticatedSession


class ConversationNotFound(LookupError):
    """The conversation does not belong to the authenticated account."""


@dataclass(frozen=True)
class MemoryTurn:
    turn_id: str
    role: str
    user_text: str
    assistant_text: str
    created_at: float


_SENSITIVE_TEXT = re.compile(
    r"password|contrase[nñ]a|\btoken\b|\bjwt\b|\bsecret\b|api.?key|credential|"
    r"authorization|autorizaci[oó]n|cliente_id|sucursal_id|correo|\bemail\b|"
    r"tel[eé]fono|\bphone\b|s[ií]ntomas|alergias|medicamentos actuales|"
    r"datos del paciente|\bpaciente\b|\bmedicamento\w*|historia cl[ií]nica|"
    r"historial cl[ií]nico|diagn[oó]stico|"
    r"tratamiento|prescripci[oó]n|\bdosis\b|\bsql\b|me llamo|mi nombre|"
    r"\bdni\b|c[eé]dula|documento de identidad|identificaci[oó]n|domicilio|"
    r"direcci[oó]n|fecha de nacimiento|pasaporte",
    re.IGNORECASE,
)


def prepare_memory_turn(
    user_text: str,
    assistant_text: str,
    *,
    has_tool_activity: bool = False,
    has_mcp_context: bool = False,
) -> tuple[str, str] | None:
    """Return a sanitized plain-text turn when it is safe to retain."""
    if has_tool_activity or has_mcp_context:
        return None
    if not user_text.strip() or not assistant_text.strip():
        return None
    combined_text = f"{user_text}\n{assistant_text}"
    if (
        _SENSITIVE_TEXT.search(combined_text)
        or re.search(r"(?<!\d)\d{7,}(?!\d)", combined_text)
        or re.search(r"\b(?:id|usuario|cliente|sucursal)\s*(?:=|:|#)?\s*\d+\b", combined_text, re.I)
    ):
        return None
    safe_user = sanitize(user_text).strip()
    safe_assistant = sanitize(assistant_text).strip()
    if not safe_user or not safe_assistant:
        return None
    return safe_user[:2000], safe_assistant[:2000]


class ConversationStore:
    """SQLite-backed, account-scoped chat history with no retained connection."""

    def __init__(
        self,
        path: str | Path,
        retention_days: int = 30,
        max_turns: int = 50,
        dataset_id: str = "farmacia-demostracion-pc4",
        clock: Callable[[], float] = time.time,
    ) -> None:
        normalized_dataset_id = str(dataset_id).strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", normalized_dataset_id):
            raise ValueError("ROBOTIN_MEMORY_DATASET_ID debe usar letras, números, punto, guion o guion bajo")
        base_path = Path(path)
        self.dataset_id = normalized_dataset_id
        self.path = base_path.with_name(
            f"{base_path.stem}.{normalized_dataset_id}{base_path.suffix or '.sqlite3'}"
        )
        self.retention_days = int(retention_days)
        self.max_turns = int(max_turns)
        self.clock = clock
        if self.retention_days < 1:
            raise ValueError("La retención de memoria debe ser de al menos un día")
        if self.max_turns < 1:
            raise ValueError("El límite de memoria debe permitir al menos un turno")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    owner_sub TEXT NOT NULL UNIQUE,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS turns (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    cliente_id INTEGER,
                    sucursal_id INTEGER,
                    user_text TEXT NOT NULL,
                    assistant_text TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE(conversation_id, turn_id)
                );
                CREATE INDEX IF NOT EXISTS idx_turns_conversation_time
                    ON turns(conversation_id, created_at, seq);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _expire_records(connection: sqlite3.Connection, cutoff: float) -> None:
        connection.execute("DELETE FROM turns WHERE created_at < ?", (cutoff,))
        connection.execute(
            """
            DELETE FROM conversations
            WHERE created_at < ? AND NOT EXISTS (
                SELECT 1 FROM turns WHERE turns.conversation_id = conversations.conversation_id
            )
            """,
            (cutoff,),
        )

    @staticmethod
    def _owner(session: AuthenticatedSession) -> str:
        if not isinstance(session, AuthenticatedSession) or not session.identity.sub:
            raise ValueError("La memoria requiere una sesión autenticada")
        return str(session.identity.sub)

    def open_for_session(self, session: AuthenticatedSession) -> str:
        owner = self._owner(session)
        now = self.clock()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_records(connection, now - self.retention_days * 86400)
            connection.execute(
                "INSERT OR IGNORE INTO conversations(conversation_id, owner_sub, created_at) VALUES (?, ?, ?)",
                (uuid.uuid4().hex, owner, now),
            )
            row = connection.execute(
                "SELECT conversation_id FROM conversations WHERE owner_sub = ?",
                (owner,),
            ).fetchone()
            if row is None:
                raise RuntimeError("No fue posible abrir la conversación")
            return str(row["conversation_id"])

    def load_turns(
        self,
        session: AuthenticatedSession,
        conversation_id: str,
    ) -> list[MemoryTurn]:
        owner = self._owner(session)
        cutoff = self.clock() - self.retention_days * 86400
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_records(connection, cutoff)
            conversation = connection.execute(
                "SELECT 1 FROM conversations WHERE conversation_id = ? AND owner_sub = ?",
                (conversation_id, owner),
            ).fetchone()
            if conversation is None:
                rows = []
            else:
                rows = connection.execute(
                    """
                    SELECT turn_id, role, user_text, assistant_text, created_at
                    FROM turns
                    WHERE conversation_id = ? AND role = ?
                        AND cliente_id IS ? AND sucursal_id IS ?
                    ORDER BY created_at DESC, seq DESC
                    LIMIT ?
                    """,
                    (
                        conversation_id,
                        session.identity.role,
                        session.identity.cliente_id,
                        session.identity.sucursal_id,
                        self.max_turns,
                    ),
                ).fetchall()
        if conversation is None:
            raise ConversationNotFound("La conversación no pertenece a esta cuenta")
        return [
            MemoryTurn(
                turn_id=str(row["turn_id"]),
                role=str(row["role"]),
                user_text=str(row["user_text"]),
                assistant_text=str(row["assistant_text"]),
                created_at=float(row["created_at"]),
            )
            for row in reversed(rows)
        ]

    def save_turn(
        self,
        session: AuthenticatedSession,
        conversation_id: str,
        turn_id: str,
        user_text: str,
        assistant_text: str,
        *,
        has_tool_activity: bool = False,
        has_mcp_context: bool = False,
    ) -> bool:
        owner = self._owner(session)
        safe_turn = prepare_memory_turn(
            user_text,
            assistant_text,
            has_tool_activity=has_tool_activity,
            has_mcp_context=has_mcp_context,
        )
        if safe_turn is None:
            return False
        safe_user, safe_assistant = safe_turn
        now = self.clock()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire_records(connection, now - self.retention_days * 86400)
            owned = connection.execute(
                "SELECT 1 FROM conversations WHERE conversation_id = ? AND owner_sub = ?",
                (conversation_id, owner),
            ).fetchone()
            if owned is None:
                raise ConversationNotFound("La conversación no pertenece a esta cuenta")
            connection.execute(
                """
                INSERT OR IGNORE INTO turns
                    (conversation_id, turn_id, role, cliente_id, sucursal_id,
                     user_text, assistant_text, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    turn_id,
                    session.identity.role,
                    session.identity.cliente_id,
                    session.identity.sucursal_id,
                    safe_user,
                    safe_assistant,
                    now,
                ),
            )
            connection.execute(
                """
                DELETE FROM turns
                WHERE conversation_id = ? AND seq NOT IN (
                    SELECT seq FROM turns WHERE conversation_id = ?
                    ORDER BY created_at DESC, seq DESC LIMIT ?
                )
                """,
                (conversation_id, conversation_id, self.max_turns),
            )
        return True
