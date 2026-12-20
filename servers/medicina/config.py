"""Configuración por variables de entorno para el servidor MCP de Medicina (PC1)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """Error explícito de configuración incompleta o inválida."""


def _env_int(name: str, default: int, *, min_val: int, max_val: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} debe ser entero") from exc
    if val < min_val or val > max_val:
        raise ConfigError(f"{name} debe estar entre {min_val} y {max_val}")
    return val


def _env_float(name: str, default: float, *, min_val: float, max_val: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} debe ser numérico") from exc
    if val < min_val or val > max_val:
        raise ConfigError(f"{name} debe estar entre {min_val} y {max_val}")
    return val


def _parse_origins(raw: str) -> tuple[str, ...]:
    origins = []
    for part in raw.split(","):
        cleaned = part.strip().rstrip("/")
        if cleaned:
            origins.append(cleaned)
    return tuple(dict.fromkeys(origins))


def validate_base_datos_mcp_url(raw_url: str) -> str:
    """Valida que BASE_DATOS_MCP_URL sea http(s)://.../mcp sin query ni fragmentos."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise ConfigError("BASE_DATOS_MCP_URL es obligatorio cuando INVENTORY_MODE='mcp'")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ConfigError("BASE_DATOS_MCP_URL debe iniciar con http:// o https:// e incluir host")
    if parsed.query or parsed.fragment:
        raise ConfigError("BASE_DATOS_MCP_URL no debe incluir query string ni fragmento")
    normalized_path = parsed.path.rstrip("/")
    if not normalized_path.endswith("/mcp"):
        raise ConfigError("BASE_DATOS_MCP_URL debe terminar en /mcp")
    return cleaned.rstrip("/")


def validate_optional_origin(raw_origin: str) -> str:
    """Valida MEDICINA_SERVICE_ORIGIN si fue configurado."""
    cleaned = raw_origin.strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise ConfigError("MEDICINA_SERVICE_ORIGIN debe ser un origen válido (ej. http://pc1-gahel.tailnet.example:8001)")
    return cleaned


@dataclass(frozen=True)
class MedicinaConfig:
    host: str
    port: int
    jwt_secret: str
    jwt_issuer: str
    allowed_origins: tuple[str, ...]
    require_origin: bool
    inventory_mode: str
    inventory_fixture_path: Path
    base_datos_mcp_url: str
    service_sub: str
    service_origin: str
    inventory_timeout_seconds: float
    inventory_max_pages: int
    inventory_page_limit: int
    prolog_dir: Path

    @property
    def base_datos_timeout_ms(self) -> int:
        return int(round(self.inventory_timeout_seconds * 1000))


def load_config() -> MedicinaConfig:
    """Carga y valida la configuración desde variables de entorno sin secretos quemados."""
    base_dir = Path(__file__).resolve().parent

    host = os.getenv("MEDICINA_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = _env_int("MEDICINA_PORT", 8001, min_val=1, max_val=65535)

    jwt_secret = os.getenv("ROBOTIN_JWT_SECRET", "").strip()
    if len(jwt_secret) < 16:
        raise ConfigError("ROBOTIN_JWT_SECRET es obligatorio y debe tener al menos 16 caracteres")

    jwt_issuer = os.getenv("ROBOTIN_JWT_ISSUER", "robotin").strip() or "robotin"
    allowed_origins = _parse_origins(os.getenv("ALLOWED_ORIGINS", ""))
    require_origin = os.getenv("REQUIRE_ORIGIN", "false").strip().lower() == "true"

    inventory_mode = os.getenv("INVENTORY_MODE", "fixture").strip().lower() or "fixture"
    if inventory_mode not in {"fixture", "mcp"}:
        raise ConfigError("INVENTORY_MODE debe ser 'fixture' o 'mcp'")

    default_fixture = base_dir / "fixtures" / "inventario_simulado.json"
    fixture_raw = os.getenv("INVENTORY_FIXTURE_PATH", "").strip()
    inventory_fixture_path = Path(fixture_raw) if fixture_raw else default_fixture

    base_datos_raw = os.getenv("BASE_DATOS_MCP_URL", "").strip()
    if inventory_mode == "mcp":
        base_datos_mcp_url = validate_base_datos_mcp_url(base_datos_raw)
    else:
        base_datos_mcp_url = (
            validate_base_datos_mcp_url(base_datos_raw)
            if base_datos_raw
            else "http://127.0.0.1:8004/mcp"
        )

    service_sub = os.getenv("MEDICINA_SERVICE_SUB", "svc-medicina").strip() or "svc-medicina"
    if inventory_mode == "mcp" and not service_sub.startswith("svc-"):
        raise ConfigError("MEDICINA_SERVICE_SUB debe iniciar con 'svc-' (ej. 'svc-medicina')")

    service_origin = validate_optional_origin(os.getenv("MEDICINA_SERVICE_ORIGIN", ""))

    if os.getenv("BASE_DATOS_TIMEOUT_MS", "").strip():
        timeout_ms = _env_int("BASE_DATOS_TIMEOUT_MS", 7000, min_val=500, max_val=60000)
        inventory_timeout_seconds = timeout_ms / 1000.0
    elif os.getenv("INVENTORY_TIMEOUT_SECONDS", "").strip():
        inventory_timeout_seconds = _env_float("INVENTORY_TIMEOUT_SECONDS", 7.0, min_val=0.5, max_val=60.0)
    else:
        inventory_timeout_seconds = 7.0

    inventory_max_pages = _env_int("INVENTORY_MAX_PAGES", 5, min_val=1, max_val=50)
    inventory_page_limit = _env_int("INVENTORY_PAGE_LIMIT", 100, min_val=1, max_val=500)

    prolog_raw = os.getenv("MEDICINA_PROLOG_DIR", "").strip()
    prolog_dir = Path(prolog_raw) if prolog_raw else (base_dir / "prolog")

    return MedicinaConfig(
        host=host,
        port=port,
        jwt_secret=jwt_secret,
        jwt_issuer=jwt_issuer,
        allowed_origins=allowed_origins,
        require_origin=require_origin,
        inventory_mode=inventory_mode,
        inventory_fixture_path=inventory_fixture_path,
        base_datos_mcp_url=base_datos_mcp_url,
        service_sub=service_sub,
        service_origin=service_origin,
        inventory_timeout_seconds=inventory_timeout_seconds,
        inventory_max_pages=inventory_max_pages,
        inventory_page_limit=inventory_page_limit,
        prolog_dir=prolog_dir,
    )
