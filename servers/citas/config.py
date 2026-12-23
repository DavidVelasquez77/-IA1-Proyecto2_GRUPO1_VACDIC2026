"""Configuración por entorno. Ningún secreto ni ID real de calendario vive en el repositorio."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


class ConfigError(ValueError):
    """Configuración incompleta o inválida; el mensaje nombra variables, nunca valores."""


@dataclass(frozen=True)
class Config:
    database_url: str
    jwt_secret: str
    allowed_origins: tuple[str, ...]
    calendar_mode: str = "simulado"
    google_credentials_file: str | None = None
    paso_min: int = 15
    dias_maximos: int = 60
    calendar_timeout_s: float = 8.0
    host: str = "127.0.0.1"
    port: int = 8005
    oauth_token_file: str | None = None
    invitaciones: bool = False
    correos_file: str | None = None
    recordatorio_min: int = 60


def _entero(env: Mapping[str, str], nombre: str, defecto: int, minimo: int = 1) -> int:
    texto = env.get(nombre, "").strip()
    if not texto:
        return defecto
    try:
        valor = int(texto)
    except ValueError:
        raise ConfigError(f"{nombre} debe ser un entero") from None
    if valor < minimo:
        raise ConfigError(f"{nombre} debe ser mayor o igual a {minimo}")
    return valor


def load_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    faltan = [n for n in ("CITAS_DATABASE_URL", "ROBOTIN_JWT_SECRET", "ALLOWED_ORIGINS") if not env.get(n, "").strip()]
    if faltan:
        raise ConfigError("Faltan variables de entorno: " + ", ".join(faltan))
    origenes = tuple(o.strip().rstrip("/") for o in env["ALLOWED_ORIGINS"].split(",") if o.strip())
    modo = env.get("CITAS_CALENDAR_MODE", "simulado").strip() or "simulado"
    if modo not in {"simulado", "google", "oauth"}:
        raise ConfigError("CITAS_CALENDAR_MODE debe ser simulado, google u oauth")
    credenciales = env.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip() or None
    if modo == "google" and not credenciales:
        raise ConfigError("CITAS_CALENDAR_MODE=google requiere GOOGLE_APPLICATION_CREDENTIALS")
    token_oauth = env.get("CITAS_OAUTH_TOKEN_FILE", "").strip() or None
    if modo == "oauth" and not token_oauth:
        raise ConfigError("CITAS_CALENDAR_MODE=oauth requiere CITAS_OAUTH_TOKEN_FILE")
    texto_inv = env.get("CITAS_INVITACIONES", "no").strip().lower() or "no"
    if texto_inv not in {"si", "no"}:
        raise ConfigError("CITAS_INVITACIONES debe ser si o no")
    invitaciones = texto_inv == "si"
    correos = env.get("CITAS_CORREOS_FILE", "").strip() or None
    if invitaciones and modo == "google":
        # Una cuenta de servicio no puede invitar asistentes sin delegación de dominio.
        raise ConfigError("CITAS_INVITACIONES=si requiere CITAS_CALENDAR_MODE=oauth o simulado")
    if invitaciones and not correos:
        raise ConfigError("CITAS_INVITACIONES=si requiere CITAS_CORREOS_FILE")
    recordatorio = _entero(env, "CITAS_RECORDATORIO_MIN", 60, minimo=0)
    if recordatorio > 40320:
        raise ConfigError("CITAS_RECORDATORIO_MIN no puede pasar de 40320 (4 semanas)")
    try:
        timeout = float(env.get("CITAS_CALENDAR_TIMEOUT_S", "8") or 8)
    except ValueError:
        raise ConfigError("CITAS_CALENDAR_TIMEOUT_S debe ser numérico") from None
    if timeout <= 0:
        raise ConfigError("CITAS_CALENDAR_TIMEOUT_S debe ser positivo")
    return Config(
        database_url=env["CITAS_DATABASE_URL"].strip(),
        jwt_secret=env["ROBOTIN_JWT_SECRET"],
        allowed_origins=origenes,
        calendar_mode=modo,
        google_credentials_file=credenciales,
        paso_min=_entero(env, "CITAS_PASO_MIN", 15),
        dias_maximos=_entero(env, "CITAS_DIAS_MAXIMOS", 60),
        calendar_timeout_s=timeout,
        host=env.get("CITAS_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_entero(env, "CITAS_PORT", 8005),
        oauth_token_file=token_oauth,
        invitaciones=invitaciones,
        correos_file=correos,
        recordatorio_min=recordatorio,
    )
