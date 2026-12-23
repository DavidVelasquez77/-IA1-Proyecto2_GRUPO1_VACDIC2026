from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import bcrypt
import jwt
import psycopg


JWT_TTL_SECONDS = 5 * 60
AUTH_QUERY = """
SELECT usuario_id, usuario, hash_contrasena, rol, cliente_id, sucursal_id
FROM farmacia.vw_auth_usuarios
WHERE usuario = %s
"""


class AuthenticationError(Exception):
    """Invalid credentials or unavailable authentication database."""


class SessionExpired(AuthenticationError):
    pass


@dataclass(frozen=True)
class Identity:
    sub: str
    username: str
    role: str
    cliente_id: int | None = None
    sucursal_id: int | None = None


@dataclass
class AuthenticatedSession:
    identity: Identity
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    session_expires_at: float = 0.0
    token: str = ""
    token_expires_at: float = 0.0

    def ensure_token(self, secret: str, now: float | None = None) -> str:
        current = time.time() if now is None else now
        if current >= self.session_expires_at:
            raise SessionExpired("La sesión expiró. Inicia sesión de nuevo.")
        if not self.token or current >= self.token_expires_at - 15:
            self.token, self.token_expires_at = issue_jwt(self.identity, secret, current)
        return self.token


def issue_jwt(
    identity: Identity,
    secret: str,
    now: float | None = None,
) -> tuple[str, float]:
    if not secret:
        raise ValueError("Falta ROBOTIN_JWT_SECRET")
    issued = time.time() if now is None else now
    expires = issued + JWT_TTL_SECONDS
    claims: dict[str, Any] = {
        "iss": "robotin",
        "sub": identity.sub,
        "rol": identity.role,
        "iat": int(issued),
        "exp": int(expires),
    }
    if identity.role == "cliente" and identity.cliente_id is not None:
        claims["cliente_id"] = identity.cliente_id
    if identity.role == "farmaceutico" and identity.sucursal_id is not None:
        claims["sucursal_id"] = identity.sucursal_id
    token = jwt.encode(claims, secret, algorithm="HS256")
    return token, expires


def verify_jwt(token: str, secret: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        secret,
        algorithms=["HS256"],
        issuer="robotin",
        options={"require": ["exp", "iss", "sub", "rol"]},
    )


def authenticate_user(
    dsn: str,
    username: str,
    password: str,
    jwt_secret: str,
    session_ttl_minutes: int = 480,
    connect: Callable[..., Any] = psycopg.connect,
    now: float | None = None,
) -> AuthenticatedSession:
    if not username or not password:
        raise AuthenticationError("Usuario o contraseña incorrectos")
    if not dsn:
        raise AuthenticationError("No se configuró la conexión de autenticación")
    try:
        with connect(dsn, connect_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute(AUTH_QUERY, (username,))
                row = cursor.fetchone()
    except Exception as exc:
        raise AuthenticationError("No fue posible consultar la base local de Farmacia") from exc

    if row is None:
        raise AuthenticationError("Usuario o contraseña incorrectos")
    usuario_id, stored_username, password_hash, role, cliente_id, sucursal_id = row
    try:
        matched = bcrypt.checkpw(password.encode("utf-8"), str(password_hash).encode("utf-8"))
    except (ValueError, TypeError):
        matched = False
    if not matched:
        raise AuthenticationError("Usuario o contraseña incorrectos")
    if role not in {"cliente", "farmaceutico", "gerente"}:
        raise AuthenticationError("La cuenta no tiene un rol admitido")
    if role == "cliente" and cliente_id is None:
        raise AuthenticationError("La cuenta no tiene alcance válido")
    if role == "farmaceutico" and sucursal_id is None:
        raise AuthenticationError("La cuenta no tiene alcance válido")

    identity = Identity(
        sub=str(usuario_id),
        username=str(stored_username),
        role=str(role),
        cliente_id=int(cliente_id) if cliente_id is not None else None,
        sucursal_id=int(sucursal_id) if sucursal_id is not None else None,
    )
    issued = time.time() if now is None else now
    token, token_expires = issue_jwt(identity, jwt_secret, issued)
    return AuthenticatedSession(
        identity=identity,
        session_expires_at=issued + session_ttl_minutes * 60,
        token=token,
        token_expires_at=token_expires,
    )
