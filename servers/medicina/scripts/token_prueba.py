"""Utilidad local para generar un JWT HS256 temporal (5 min) sin guardar secretos en Git."""

from __future__ import annotations

import argparse
import os
import sys
import time

import jwt


def main() -> int:
    parser = argparse.ArgumentParser(description="Emite un JWT HS256 temporal para probar Medicina MCP.")
    parser.add_argument("--sub", default="2", help="Claim sub (ej. '2' para farmaceutico o '1' para gerente)")
    parser.add_argument("--rol", default="farmaceutico", choices=["cliente", "farmaceutico", "gerente"])
    parser.add_argument("--sucursal-id", type=int, default=2, help="Claim sucursal_id (requerido para farmaceutico)")
    parser.add_argument("--cliente-id", type=int, default=15, help="Claim cliente_id (requerido para cliente)")
    parser.add_argument("--ttl", type=int, default=300, help="Vigencia en segundos (default: 300)")
    args = parser.parse_args()

    secret = os.getenv("ROBOTIN_JWT_SECRET", "").strip()
    if not secret:
        print("Error: defina ROBOTIN_JWT_SECRET en el entorno antes de ejecutar token_prueba.py", file=sys.stderr)
        return 1
    issuer = os.getenv("ROBOTIN_JWT_ISSUER", "robotin").strip() or "robotin"

    now = int(time.time())
    claims: dict[str, object] = {
        "iss": issuer,
        "sub": args.sub,
        "rol": args.rol,
        "iat": now,
        "exp": now + args.ttl,
    }
    if args.rol == "farmaceutico" and not args.sub.startswith("svc-"):
        claims["sucursal_id"] = args.sucursal_id
    if args.rol == "cliente":
        claims["cliente_id"] = args.cliente_id

    print(jwt.encode(claims, secret, algorithm="HS256"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
