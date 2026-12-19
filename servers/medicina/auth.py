"""Capa 2 de seguridad: JWT HS256, validación de Origin y rechazo FORBIDDEN_ROLE."""

from __future__ import annotations

import json
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

import jwt

ROLES_JWT_VALIDOS = {"cliente", "farmaceutico", "gerente"}
ROLES_MEDICINA_ADMITIDOS = {"farmaceutico", "gerente"}
CLAVE_SCOPE = "robotin_medicina_identidad"

_CURRENT_IDENTITY: ContextVar[Identidad | None] = ContextVar("medicina_current_identity", default=None)


@dataclass(frozen=True)
class Identidad:
    """Identidad autenticada extraída únicamente del JWT verificado."""

    sub: str
    rol: str
    cliente_id: int | None = None
    sucursal_id: int | None = None


def current_identity() -> Identidad | None:
    """Obtiene la identidad asociada a la petición actual desde ContextVar."""
    return _CURRENT_IDENTITY.get()


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def identity_from_claims(claims: dict[str, Any]) -> Identidad:
    """Valida claims requeridos según el rol del token HS256."""
    sub = claims.get("sub")
    rol = claims.get("rol")
    if not isinstance(sub, str) or not sub.strip() or rol not in ROLES_JWT_VALIDOS:
        raise jwt.InvalidTokenError("claims")

    cliente_id = claims.get("cliente_id")
    sucursal_id = claims.get("sucursal_id")

    if rol == "cliente" and not _positive_int(cliente_id):
        raise jwt.InvalidTokenError("cliente_id")
    if rol == "farmaceutico" and not sub.startswith("svc-") and not _positive_int(sucursal_id):
        raise jwt.InvalidTokenError("sucursal_id")

    return Identidad(
        sub=sub.strip(),
        rol=rol,
        cliente_id=cliente_id if rol == "cliente" else None,
        sucursal_id=sucursal_id if rol == "farmaceutico" and _positive_int(sucursal_id) else None,
    )


def verify_jwt_token(token: str, secret: str, issuer: str = "robotin") -> Identidad:
    """Decodifica y valida estrictamente un JWT HS256 vigente."""
    claims = jwt.decode(
        token,
        secret,
        algorithms=["HS256"],
        issuer=issuer,
        options={"require": ["exp", "iss", "sub", "rol"]},
    )
    return identity_from_claims(claims)


class AuthOriginMiddleware:
    """Middleware ASGI que protege /mcp con Origin, JWT HS256 y rol farmacéutico/gerente."""

    def __init__(
        self,
        app: Any,
        *,
        secret: str,
        issuer: str,
        allowed_origins: tuple[str, ...],
        require_origin: bool = False,
        allowed_roles: set[str] | None = None,
    ) -> None:
        self.app = app
        self.secret = secret
        self.issuer = issuer
        self.allowed_origins = {o.rstrip("/") for o in allowed_origins if o.strip()}
        self.require_origin = require_origin
        self.allowed_roles = set(allowed_roles or ROLES_MEDICINA_ADMITIDOS)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("path", "").rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}

        origin = headers.get("origin", "").strip().rstrip("/")
        if not origin:
            if self.require_origin:
                await self._reject(
                    send,
                    403,
                    estado="permiso_denegado",
                    code="ORIGIN_REQUIRED",
                    message="Encabezado Origin requerido.",
                )
                return
        elif self.allowed_origins and origin not in self.allowed_origins:
            await self._reject(
                send,
                403,
                estado="permiso_denegado",
                code="ORIGIN_NOT_ALLOWED",
                message="Origen no autorizado para acceder a Medicina.",
            )
            return

        auth_header = headers.get("authorization", "").strip()
        if not auth_header.startswith("Bearer "):
            await self._reject(
                send,
                401,
                estado="no_autenticado",
                code="UNAUTHORIZED",
                message="Token Bearer requerido.",
            )
            return

        raw_token = auth_header.removeprefix("Bearer ").strip()
        if not raw_token:
            await self._reject(
                send,
                401,
                estado="no_autenticado",
                code="UNAUTHORIZED",
                message="Token Bearer vacío.",
            )
            return

        try:
            identidad = verify_jwt_token(raw_token, self.secret, self.issuer)
        except jwt.PyJWTError:
            await self._reject(
                send,
                401,
                estado="no_autenticado",
                code="UNAUTHORIZED",
                message="Token inválido, alterado o vencido.",
            )
            return

        if identidad.rol not in self.allowed_roles:
            await self._reject(
                send,
                403,
                estado="permiso_denegado",
                code="FORBIDDEN_ROLE",
                message=f"El rol '{identidad.rol}' no tiene acceso a las capacidades del servidor Medicina.",
                extra={"data_returned": False},
            )
            return

        scope.setdefault("state", {})[CLAVE_SCOPE] = identidad
        token_ctx = _CURRENT_IDENTITY.set(identidad)
        try:
            await self.app(scope, receive, send)
        finally:
            _CURRENT_IDENTITY.reset(token_ctx)

    @staticmethod
    async def _reject(
        send: Any,
        status: int,
        *,
        estado: str,
        code: str,
        message: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "estado": estado,
            "error_code": code,
            "message": message,
            "error": {
                "code": code,
                "message": message,
            },
        }
        if extra:
            payload.update(extra)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
