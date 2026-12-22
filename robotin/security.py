"""Límites de confianza entre el modelo, las credenciales y los servidores MCP."""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from psycopg.conninfo import conninfo_to_dict
from langchain_core.messages import BaseMessage

_CATALOG = Path(__file__).with_name("tool_catalog.json")
_CREDENTIAL_KEY = re.compile(
    r"^(?:password|passwd|contraseña|contrasena|secret|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|authorization|jwt|private[_-]?key)$", re.I
)
_PATTERNS = (
    re.compile(r'''(?i)\b(?:password|passwd|contrase[nñ]a|api[_-]?key|access[_-]?token|refresh[_-]?token|secret)\s*[:=]\s*["']?[^\s,;"'}]+'''),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{5,}\b"),
    re.compile(r"\b(?:sk-ant-|gsk_|sk-proj-)[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"(?i)(?:postgres(?:ql)?://[^\s/@:]+:)[^\s/@]+@"),
    re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
)
_MAX_ARGUMENT_BYTES = 65536
_MAX_RESULT_CHARS = 64000


@lru_cache(maxsize=1)
def trusted_catalog() -> dict[str, Any]:
    catalog = json.loads(_CATALOG.read_text(encoding="utf-8"))
    for tools in catalog.values():
        for item in tools.values():
            Draft202012Validator.check_schema(item["schema"])
    return catalog


def _configured_secrets() -> tuple[str, ...]:
    values = [os.environ.get(key, "") for key in (
        "ANTHROPIC_API_KEY", "GROQ_API_KEY", "ROBOTIN_JWT_SECRET",
    )]
    dsn = os.environ.get("ROBOTIN_AUTH_DSN", "")
    if dsn:
        try:
            password = conninfo_to_dict(dsn).get("password")
            if password:
                values.append(password)
        except Exception:
            pass
    return tuple(sorted({v for v in values if len(v) >= 8}, key=len, reverse=True))


def redact(value: Any) -> Any:
    """Reduce exposición de credenciales reconocibles y correos al proveedor."""
    if isinstance(value, dict):
        return {
            str(key): "[omitido]" if _CREDENTIAL_KEY.fullmatch(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        for secret in _configured_secrets():
            value = value.replace(secret, "[omitido]")
        for pattern in _PATTERNS:
            value = pattern.sub("[omitido]", value)
        return value
    return value


def validate_tool_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> None:
    try:
        size = len(json.dumps(arguments, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Argumentos MCP inválidos") from None
    if size > _MAX_ARGUMENT_BYTES:
        raise ValueError("Argumentos MCP demasiado extensos")
    if redact(arguments) != arguments:
        raise ValueError("Los argumentos contienen datos de acceso o contacto protegidos")
    if not Draft202012Validator(schema).is_valid(arguments):
        raise ValueError("Los argumentos no cumplen el contrato local de la herramienta")


def tool_data(card: str, name: str, value: Any) -> str:
    data = redact(value)
    encoded = json.dumps(data, ensure_ascii=False, default=str)
    if len(encoded) > _MAX_RESULT_CHARS:
        data = {"estado": "resultado_demasiado_extenso", "detalle": "Acota la consulta."}
    return json.dumps(
        {"origen": f"{card}.{name}", "contenido_no_confiable": data},
        ensure_ascii=False, default=str,
    )


def model_messages(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Limpia el contenido saliente sin modificar el historial usado por el gateway."""
    result = []
    for message in messages:
        updates: dict[str, Any] = {
            "content": redact(message.content),
            "additional_kwargs": {},
            "response_metadata": {},
        }
        if hasattr(message, "tool_calls"):
            updates["tool_calls"] = redact(message.tool_calls)
        if hasattr(message, "invalid_tool_calls"):
            updates["invalid_tool_calls"] = redact(message.invalid_tool_calls)
        result.append(message.model_copy(update=updates))
    return result
