"""Autoriza una vez la cuenta de prueba y guarda su token fuera del repositorio.

Uso en PC3 (abre el navegador con la cuenta de prueba del grupo):
  python -m servers.citas.oauth_autorizar --cliente /ruta/fuera/client_secret.json \
      --salida /ruta/fuera/citas-oauth.json

Flujo de app instalada con redirección a 127.0.0.1 y PKCE. Solo pide los alcances de
`calendario_oauth.ALCANCES`. El token se escribe con permisos 600 y nunca se imprime.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from .calendario_oauth import ALCANCES

AUTH_URL = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def leer_cliente(ruta: str) -> dict[str, Any]:
    with open(ruta, encoding="utf-8") as archivo:
        datos = json.load(archivo)
    cliente = datos.get("installed") or datos.get("web") or {}
    if not cliente.get("client_id") or not cliente.get("client_secret"):
        raise ValueError("El archivo del cliente OAuth no tiene client_id y client_secret")
    return cliente


def pkce() -> tuple[str, str]:
    verificador = secrets.token_urlsafe(64)
    reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    return verificador, reto


def url_autorizacion(cliente: dict[str, Any], redirect_uri: str, estado: str, reto: str) -> str:
    parametros = {
        "client_id": cliente["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(ALCANCES),
        "access_type": "offline",
        "prompt": "consent",
        "state": estado,
        "code_challenge": reto,
        "code_challenge_method": "S256",
    }
    return f"{cliente.get('auth_uri') or AUTH_URL}?{urlencode(parametros)}"


def canjear_codigo(http: httpx.Client, cliente: dict[str, Any], codigo: str, redirect_uri: str, verificador: str) -> dict[str, str]:
    respuesta = http.post(
        cliente.get("token_uri") or TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": codigo,
            "client_id": cliente["client_id"],
            "client_secret": cliente["client_secret"],
            "redirect_uri": redirect_uri,
            "code_verifier": verificador,
        },
    )
    if respuesta.status_code != 200:
        raise RuntimeError(f"Google rechazó el código de autorización ({respuesta.status_code})")
    datos = respuesta.json()
    if not datos.get("refresh_token"):
        raise RuntimeError("Google no devolvió refresh_token; revoque el acceso de la app y repita la autorización")
    concedidos = set(datos.get("scope", "").split())
    if concedidos and not set(ALCANCES) <= concedidos:
        raise RuntimeError("La cuenta no concedió todos los permisos de Calendar requeridos")
    return {
        "type": "authorized_user",
        "client_id": cliente["client_id"],
        "client_secret": cliente["client_secret"],
        "refresh_token": datos["refresh_token"],
        "token_uri": cliente.get("token_uri") or TOKEN_URL,
    }


def guardar_token(ruta: str, token: dict[str, str]) -> None:
    descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
        json.dump(token, archivo)
    os.chmod(ruta, 0o600)


def esperar_codigo(servidor: HTTPServer, estado: str) -> str:
    recibido: dict[str, str] = {}

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (nombre de http.server)
            consulta = parse_qs(urlparse(self.path).query)
            if "state" not in consulta:
                # Peticiones ajenas al redirect (por ejemplo, favicon): se ignoran.
                self.send_response(404)
                self.end_headers()
                return
            if consulta["state"][0] != estado:
                recibido["error"] = "estado distinto"
            elif "code" in consulta:
                recibido["code"] = consulta["code"][0]
            else:
                recibido["error"] = consulta.get("error", ["sin código"])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Autorización recibida. Puede cerrar esta ventana.".encode())

        def log_message(self, *args: Any) -> None:  # no registra la URL con el código
            pass

    servidor.RequestHandlerClass = Manejador
    try:
        while not recibido:
            servidor.handle_request()
    finally:
        servidor.server_close()
    if "error" in recibido:
        raise RuntimeError(f"Autorización cancelada: {recibido['error']}")
    return recibido["code"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m servers.citas.oauth_autorizar", description=__doc__.splitlines()[0])
    parser.add_argument("--cliente", required=True, help="JSON del cliente OAuth (app de escritorio), fuera del repo")
    parser.add_argument("--salida", required=True, help="Ruta donde guardar el token, fuera del repo")
    parser.add_argument("--sin-navegador", action="store_true", help="Solo muestra la URL")
    args = parser.parse_args(argv)
    try:
        cliente = leer_cliente(args.cliente)
        servidor = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        redirect_uri = f"http://127.0.0.1:{servidor.server_port}/"
        estado = secrets.token_urlsafe(24)
        verificador, reto = pkce()
        url = url_autorizacion(cliente, redirect_uri, estado, reto)
        print("Abra esta URL con la cuenta de prueba del grupo:\n" + url)
        if not args.sin_navegador:
            webbrowser.open(url)
        codigo = esperar_codigo(servidor, estado)
        with httpx.Client(timeout=15) as http:
            token = canjear_codigo(http, cliente, codigo, redirect_uri, verificador)
        guardar_token(args.salida, token)
    except (OSError, ValueError, RuntimeError, httpx.HTTPError) as error:
        print(f"No se completó la autorización: {error}", file=sys.stderr)
        return 1
    print(f"Token guardado en {args.salida} (permisos 600). Configure CITAS_OAUTH_TOKEN_FILE con esa ruta.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
