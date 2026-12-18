"""Capa 2: JWT HS256 y Origin. Los claims verificados se guardan en el scope de la petición."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import jwt

ROLES = {"cliente", "farmaceutico", "gerente"}
CLAVE_SCOPE = "robotin_identidad"


@dataclass(frozen=True)
class Identidad:
    sub: str
    rol: str
    cliente_id: int | None = None
    sucursal_id: int | None = None


def _entero_positivo(valor: Any) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and valor > 0


def identidad_desde_claims(claims: dict[str, Any]) -> Identidad:
    """Valida los claims requeridos por rol; lanza InvalidTokenError si faltan."""
    rol = claims.get("rol")
    sub = claims.get("sub")
    if rol not in ROLES or not isinstance(sub, str) or not sub:
        raise jwt.InvalidTokenError("claims")
    cliente_id = claims.get("cliente_id")
    sucursal_id = claims.get("sucursal_id")
    if rol == "cliente" and not _entero_positivo(cliente_id):
        raise jwt.InvalidTokenError("cliente_id")
    if rol == "farmaceutico" and not _entero_positivo(sucursal_id):
        raise jwt.InvalidTokenError("sucursal_id")
    return Identidad(
        sub=sub,
        rol=rol,
        cliente_id=cliente_id if rol == "cliente" else None,
        sucursal_id=sucursal_id if rol == "farmaceutico" else None,
    )


def verificar_token(token: str, secreto: str) -> Identidad:
    claims = jwt.decode(
        token,
        secreto,
        algorithms=["HS256"],
        issuer="robotin",
        options={"require": ["exp", "iss", "sub", "rol"]},
    )
    return identidad_desde_claims(claims)


class AuthOriginMiddleware:
    """Rechaza /mcp sin Origin permitido (403) o sin JWT válido (401), sin detalles internos."""

    def __init__(self, app: Any, secreto: str, origenes: tuple[str, ...]) -> None:
        self.app = app
        self.secreto = secreto
        self.origenes = set(origenes)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("path", "").rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        if headers.get("origin", "").rstrip("/") not in self.origenes:
            await self._rechazar(send, 403, "origin_rejected")
            return
        autorizacion = headers.get("authorization", "")
        if not autorizacion.startswith("Bearer "):
            await self._rechazar(send, 401, "token_required")
            return
        try:
            identidad = verificar_token(autorizacion.removeprefix("Bearer "), self.secreto)
        except jwt.PyJWTError:
            await self._rechazar(send, 401, "invalid_token")
            return
        scope.setdefault("state", {})[CLAVE_SCOPE] = identidad
        await self.app(scope, receive, send)

    @staticmethod
    async def _rechazar(send: Any, status: int, code: str) -> None:
        body = json.dumps({"error": code}).encode("utf-8")
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
