from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from robotin.auth import Identity


class ConfirmationError(Exception):
    pass


@dataclass(frozen=True)
class PendingAction:
    action_id: str
    session_id: str
    subject: str
    role: str
    card: str
    tool: str
    arguments: dict[str, Any]
    arguments_digest: str
    expires_at: float


def arguments_digest(arguments: dict[str, Any]) -> str:
    encoded = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class PendingActionStore:
    """Process-local, atomic, single-use confirmation store."""

    def __init__(self, ttl_seconds: int = 120, clock=time.time):
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self._lock = threading.RLock()
        self._items: dict[str, PendingAction] = {}

    def create(
        self,
        identity: Identity,
        session_id: str,
        card: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> PendingAction:
        action = PendingAction(
            action_id=uuid.uuid4().hex,
            session_id=session_id,
            subject=identity.sub,
            role=identity.role,
            card=card,
            tool=tool,
            arguments=dict(arguments),
            arguments_digest=arguments_digest(arguments),
            expires_at=self.clock() + self.ttl_seconds,
        )
        with self._lock:
            self._items[action.action_id] = action
        return action

    def get(self, action_id: str, identity: Identity, session_id: str) -> PendingAction:
        with self._lock:
            action = self._items.get(action_id)
            if action is None:
                raise ConfirmationError("La confirmación ya fue usada o cancelada")
            if action.expires_at <= self.clock():
                self._items.pop(action_id, None)
                raise ConfirmationError("La confirmación venció")
            if action.session_id != session_id or action.subject != identity.sub or action.role != identity.role:
                raise ConfirmationError("La confirmación pertenece a otra sesión")
            return action

    def consume(
        self,
        action_id: str,
        identity: Identity,
        session_id: str,
        card: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> PendingAction:
        with self._lock:
            action = self.get(action_id, identity, session_id)
            if (action.card, action.tool) != (card, tool):
                raise ConfirmationError("La confirmación no corresponde a esta acción")
            if action.arguments_digest != arguments_digest(arguments):
                raise ConfirmationError("Los argumentos cambiaron después de la confirmación")
            self._items.pop(action_id, None)
            return action

    def cancel(self, action_id: str, identity: Identity, session_id: str) -> None:
        with self._lock:
            self.get(action_id, identity, session_id)
            self._items.pop(action_id, None)

    def list_for_session(self, identity: Identity, session_id: str) -> list[PendingAction]:
        current = self.clock()
        with self._lock:
            expired = [key for key, value in self._items.items() if value.expires_at <= current]
            for key in expired:
                self._items.pop(key, None)
            return [
                value for value in self._items.values()
                if value.session_id == session_id
                and value.subject == identity.sub
                and value.role == identity.role
            ]

    def discard_session(self, session_id: str) -> None:
        with self._lock:
            self._items = {key: value for key, value in self._items.items() if value.session_id != session_id}

    def expire_for_session(self, identity: Identity, session_id: str) -> int:
        """Remove expired actions for this session so the interface can notify its owner."""
        with self._lock:
            now = self.clock()
            expired = [
                key for key, action in self._items.items()
                if action.expires_at <= now and action.session_id == session_id
                and action.subject == identity.sub and action.role == identity.role
            ]
            for key in expired:
                self._items.pop(key, None)
            return len(expired)
