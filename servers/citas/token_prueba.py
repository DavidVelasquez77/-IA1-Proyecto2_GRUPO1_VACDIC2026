"""Emite un JWT de prueba de 5 minutos para MCP Inspector, leyendo ROBOTIN_JWT_SECRET del entorno.

Ejemplos:
  python -m servers.citas.token_prueba cliente --cliente-id 15
  python -m servers.citas.token_prueba farmaceutico --sucursal-id 1
  python -m servers.citas.token_prueba gerente
"""

from __future__ import annotations

import argparse
import os
import time

import jwt


def main() -> None:
    parser = argparse.ArgumentParser(description="JWT de prueba para Citas (no usar en producción)")
    parser.add_argument("rol", choices=["cliente", "farmaceutico", "gerente"])
    parser.add_argument("--cliente-id", type=int)
    parser.add_argument("--sucursal-id", type=int)
    parser.add_argument("--sub", default="inspector-demo")
    args = parser.parse_args()
    secreto = os.environ.get("ROBOTIN_JWT_SECRET")
    if not secreto:
        raise SystemExit("Defina ROBOTIN_JWT_SECRET en el entorno")
    ahora = int(time.time())
    claims: dict[str, object] = {"iss": "robotin", "sub": args.sub, "rol": args.rol, "iat": ahora, "exp": ahora + 300}
    if args.rol == "cliente":
        claims["cliente_id"] = args.cliente_id or 15
    if args.rol == "farmaceutico":
        claims["sucursal_id"] = args.sucursal_id or 1
    print(jwt.encode(claims, secreto, algorithm="HS256"))


if __name__ == "__main__":
    main()
