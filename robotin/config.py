from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = Path(__file__).resolve().parent
_ENV_PATTERN = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")


@dataclass(frozen=True)
class Settings:
    auth_dsn: str
    jwt_secret: str
    origin: str
    session_ttl_minutes: int
    mcp_timeout_seconds: float
    audit_log: Path
    llm_provider: str
    llm_model: str
    groq_api_key: str | None
    ollama_base_url: str
    ollama_model: str
    servers: dict[str, dict[str, Any]]
    roles: dict[str, Any]


def _read_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"La raíz de {path.name} debe ser un objeto YAML")
    return value


def load_settings() -> Settings:
    env_file = Path(os.environ.get("ROBOTIN_ENV_FILE", APP_ROOT / ".env"))
    if env_file.is_file():
        load_dotenv(env_file, override=False)

    servers_document = _read_yaml(REPO_ROOT / "contracts" / "servers.yaml")
    roles_document = _read_yaml(REPO_ROOT / "contracts" / "roles.yaml")
    servers: dict[str, dict[str, Any]] = servers_document.get("servers", {})
    for card, config in servers.items():
        raw_url = str(config.get("url", ""))

        def expand(match: re.Match[str]) -> str:
            variable = match.group(1)
            value = os.environ.get(variable)
            if not value:
                raise ValueError(f"Falta la variable de entorno {variable} para {card}")
            return value

        resolved = _ENV_PATTERN.sub(expand, raw_url)
        if "${" in resolved:
            raise ValueError(f"La URL de {card} contiene una variable sin resolver")
        if not resolved.startswith(("http://", "https://")):
            raise ValueError(f"La URL de {card} debe usar HTTP o HTTPS")
        if config.get("transport") != "streamable-http" or config.get("path") != "/mcp":
            raise ValueError(f"El endpoint de {card} debe usar Streamable HTTP en /mcp")
        config["url"] = resolved

    session_ttl = int(os.environ.get("ROBOTIN_SESSION_TTL_MINUTES", "480"))
    timeout_seconds = float(os.environ.get("ROBOTIN_MCP_TIMEOUT_SECONDS", "8"))
    if session_ttl < 1:
        raise ValueError("ROBOTIN_SESSION_TTL_MINUTES debe ser positivo")
    if timeout_seconds <= 0:
        raise ValueError("ROBOTIN_MCP_TIMEOUT_SECONDS debe ser positivo")

    default_audit = Path.home() / ".robotin" / "audit.jsonl"
    return Settings(
        auth_dsn=os.environ.get("ROBOTIN_AUTH_DSN", ""),
        jwt_secret=os.environ.get("ROBOTIN_JWT_SECRET", ""),
        origin=os.environ.get("ROBOTIN_ORIGIN", ""),
        session_ttl_minutes=session_ttl,
        mcp_timeout_seconds=timeout_seconds,
        audit_log=Path(os.environ.get("ROBOTIN_AUDIT_LOG", str(default_audit))),
        llm_provider=os.environ.get("ROBOTIN_LLM_PROVIDER", "groq").strip().lower(),
        llm_model=os.environ.get("ROBOTIN_LLM_MODEL", "llama-3.3-70b-versatile"),
        groq_api_key=os.environ.get("GROQ_API_KEY"),
        ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"),
        servers=servers,
        roles=roles_document,
    )
