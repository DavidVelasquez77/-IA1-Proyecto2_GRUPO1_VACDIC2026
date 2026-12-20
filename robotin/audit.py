from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_SECRET_KEY = re.compile(r"password|contrasena|hash|token|secret|authorization|api.?key|credential", re.I)
_PRIVATE_KEY = re.compile(
    r"cliente_id|correo|email|telefono|phone|sintomas|medicamentos_actuales|alergias|"
    r"datos_del_paciente|peso_kg|edad|sql",
    re.I,
)
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/-]+=*")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")


def sanitize(value: Any, key: str = "") -> Any:
    if _SECRET_KEY.search(key) or _PRIVATE_KEY.search(key):
        return "[omitido]"
    if isinstance(value, dict):
        return {str(k): sanitize(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        text = _BEARER.sub("Bearer [omitido]", value)
        text = _JWT.sub("[JWT omitido]", text)
        text = _EMAIL.sub("[correo omitido]", text)
        text = _PHONE.sub("[teléfono omitido]", text)
        return text[:2000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:2000]


class AuditLogger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def write(self, event: dict[str, Any]) -> None:
        safe = sanitize(event)
        safe["timestamp"] = datetime.now(timezone.utc).isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")

    def log_message(self, subject: str, role: str, message: str) -> None:
        self.write({
            "event": "user_message",
            "subject": subject,
            "role": role,
            "message_length": len(message),
            "message_content": "[omitido por privacidad]",
        })

    def log_capability(
        self,
        subject: str,
        role: str,
        kind: str,
        card: str,
        name: str,
        arguments: dict[str, Any] | None,
        result: Any = None,
        outcome: str = "ok",
        duration_ms: float = 0.0,
        error_code: str | None = None,
        http_status: int | None = None,
    ) -> dict[str, Any]:
        event = {
            "event": "capability",
            "subject": subject,
            "role": role,
            "kind": kind,
            "card": card,
            "capability": name,
            "arguments": arguments or {},
            "result": result,
            "outcome": outcome,
            "duration_ms": round(duration_ms, 2),
            "error_code": error_code,
            "http_status": http_status,
        }
        self.write(event)
        return sanitize(event)
