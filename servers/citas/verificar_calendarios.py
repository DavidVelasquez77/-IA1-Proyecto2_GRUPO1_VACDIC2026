"""Comprueba la configuración de Google Calendar en PC3 sin modificar eventos."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg

from .calendario_google import API
from .config import load_config
from .server import crear_calendario
from .tiempo import iso


def revisar(modo: str, filas: list[tuple[int, str]], calendario, ahora: datetime) -> dict:
    if modo not in {"google", "oauth"}:
        return {"ok": False, "motivo": "calendario_simulado"}
    por_sucursal: dict[int, set[str]] = {}
    for sucursal, identificador in filas:
        por_sucursal.setdefault(sucursal, set()).add((identificador or "").strip())
    verificados: dict[int, str] = {}
    resultados = []
    for sucursal, ids in sorted(por_sucursal.items()):
        identificador = next(iter(ids)) if len(ids) == 1 else ""
        if not identificador or identificador.lower() == "primary" or identificador.upper().startswith("REEMPLAZAR"):
            resultados.append({"sucursal": sucursal, "estado": "configuracion_invalida"})
            continue
        try:
            # events.list informa el permiso efectivo sin leer el contenido de los eventos.
            from urllib.parse import quote

            permiso = calendario._enviar(
                "GET", f"{API}/calendars/{quote(identificador, safe='')}/events",
                params={"maxResults": 1, "fields": "accessRole"},
            ).get("accessRole")
            respuesta = calendario._enviar(
                "POST", f"{API}/freeBusy",
                json={"timeMin": iso(ahora), "timeMax": iso(ahora + timedelta(hours=1)),
                      "items": [{"id": identificador}]},
            ).get("calendars", {}).get(identificador)
            if respuesta is None or respuesta.get("errors") or permiso not in {"writer", "owner"}:
                resultados.append({"sucursal": sucursal, "estado": "permiso_o_freebusy_insuficiente"})
                continue
        except Exception:
            # Los errores de Google pueden contener identificadores privados.
            resultados.append({"sucursal": sucursal, "estado": "google_no_verificable"})
            continue
        verificados[sucursal] = identificador
        resultados.append({"sucursal": sucursal, "estado": "verificado"})
    distintos = len({identificador.casefold() if "@" in identificador else identificador for identificador in verificados.values()})
    return {"ok": distintos >= 2, "calendarios_distintos_verificados": distintos, "sucursales": resultados}


def main() -> int:
    try:
        config = load_config()
        with psycopg.connect(config.database_url, connect_timeout=5) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            filas = conn.execute(
                "SELECT DISTINCT sucursal_id, calendario_google FROM agenda.horario_atencion ORDER BY 1, 2"
            ).fetchall()
        resultado = revisar(config.calendar_mode, filas, crear_calendario(config), datetime.now(ZoneInfo("America/Guatemala")))
    except Exception:
        resultado = {"ok": False, "motivo": "configuracion_o_base_no_disponible"}
    print(json.dumps(resultado, ensure_ascii=False))
    return 0 if resultado["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
