"""QA de Citas (#26): recorre reserva, cancelación, alcance y traslapes contra una instancia limpia.

Uso, con la instancia levantada y ROBOTIN_JWT_SECRET en el entorno (nunca se imprime):
  python scripts/qa_citas.py --url http://127.0.0.1:8015/mcp --salida docs/qa/evidencias/citas-qa-limpio.json

Los JWT se firman en memoria con vida de 5 minutos. El resultado no incluye tokens ni secretos.
Termina con código 1 si algún caso no da lo esperado.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import jwt
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ORIGEN = "http://localhost:8501"
SERVICIO = "presion"


def firmar(secreto: str, rol: str, **claims: object) -> str:
    ahora = int(time.time())
    datos = {"iss": "robotin", "sub": f"qa-{rol}", "rol": rol, "iat": ahora, "exp": ahora + 300, **claims}
    return jwt.encode(datos, secreto, algorithm="HS256")


def proximo_dia_habil(desde: date, minimo: int = 3) -> date:
    """Primer lunes a viernes a `minimo` días o más, para que valga el plazo de cancelación."""
    dia = desde + timedelta(days=minimo)
    while dia.weekday() >= 5:
        dia += timedelta(days=1)
    return dia


class Qa:
    def __init__(self, url: str, secreto: str) -> None:
        self.url = url
        self.secreto = secreto
        self.casos: list[dict[str, Any]] = []

    async def llamar(self, token: str, herramienta: str, argumentos: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        cabeceras = {"Authorization": f"Bearer {token}", "Origin": ORIGEN}
        async with httpx.AsyncClient(headers=cabeceras, timeout=20) as cliente:
            async with streamable_http_client(self.url, http_client=cliente) as (lectura, escritura):
                async with ClientSession(lectura, escritura) as sesion:
                    await sesion.initialize()
                    resultado = await sesion.call_tool(herramienta, argumentos)
        cuerpo = resultado.structured_content or json.loads(resultado.content[0].text)
        return bool(resultado.is_error), cuerpo

    def registrar(self, caso: str, rol: str, herramienta: str, argumentos: dict[str, Any], esperado: str,
                  obtenido: str, ok: bool, detalle: Any = None) -> None:
        fila = {"caso": caso, "rol": rol, "herramienta": herramienta, "argumentos": argumentos,
                "esperado": esperado, "obtenido": obtenido, "ok": ok}
        if detalle is not None:
            fila["detalle"] = detalle
        self.casos.append(fila)
        print(f"[{'OK' if ok else 'FALLA'}] {caso}: esperado {esperado}, obtenido {obtenido}")

    async def exito(self, caso: str, rol: str, token: str, herramienta: str, argumentos: dict[str, Any],
                    comprobar=lambda cuerpo: True, detalle=lambda cuerpo: None) -> dict[str, Any]:
        es_error, cuerpo = await self.llamar(token, herramienta, argumentos)
        obtenido = cuerpo.get("error_code", "error") if es_error else cuerpo.get("estado", "ok")
        ok = not es_error and bool(comprobar(cuerpo))
        self.registrar(caso, rol, herramienta, argumentos, "éxito", obtenido, ok, None if es_error else detalle(cuerpo))
        return cuerpo

    async def rechazo(self, caso: str, rol: str, token: str, herramienta: str, argumentos: dict[str, Any],
                      codigo: str) -> None:
        es_error, cuerpo = await self.llamar(token, herramienta, argumentos)
        obtenido = cuerpo.get("error_code", "sin_codigo") if es_error else f"éxito ({cuerpo.get('estado')})"
        self.registrar(caso, rol, herramienta, argumentos, codigo, obtenido, es_error and obtenido == codigo)

    def http(self, caso: str, cabeceras: dict[str, str], esperado: int) -> None:
        cuerpo = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        estado = httpx.post(self.url, json=cuerpo, headers={"Accept": "application/json, text/event-stream",
                                                             **cabeceras}, timeout=10).status_code
        self.registrar(caso, "-", "POST /mcp", {}, f"HTTP {esperado}", f"HTTP {estado}", estado == esperado)


def esperar_servidor(url: str, limite_s: float = 30) -> None:
    """La instancia recién creada tarda unos segundos: se espera el 401 de una petición sin token."""
    fin = time.monotonic() + limite_s
    while time.monotonic() < fin:
        try:
            if httpx.post(url, json={}, headers={"Origin": ORIGEN}, timeout=2).status_code == 401:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise SystemExit(f"Citas no respondió en {url} tras {limite_s:.0f} s")


async def recorrer(qa: Qa, dia: date) -> None:
    s = qa.secreto
    c15 = firmar(s, "cliente", cliente_id=15)
    c16 = firmar(s, "cliente", cliente_id=16)
    f1 = firmar(s, "farmaceutico", sucursal_id=1)
    f2 = firmar(s, "farmaceutico", sucursal_id=2)
    ger = firmar(s, "gerente")
    fecha = dia.isoformat()
    a_las = lambda hora: f"{fecha}T{hora}:00-06:00"  # noqa: E731

    # Estado inicial: la instancia limpia no tiene citas.
    await qa.exito("inicio sin citas en la sucursal 1", "gerente", ger, "agenda_sucursal",
                   {"sucursal": "1", "fecha": fecha}, lambda b: b.get("citas") == [])
    await qa.exito("inicio sin citas del cliente 15", "cliente", c15, "mis_citas", {},
                   lambda b: b.get("citas") == [])
    await qa.exito("catálogo del paquete oficial", "cliente", c15, "listar_servicios", {},
                   lambda b: len(b.get("servicios", [])) == 4, lambda b: [x.get("servicio_id") for x in b["servicios"]])
    await qa.exito("disponibilidad a las 10:00", "cliente", c15, "consultar_disponibilidad",
                   {"servicio": SERVICIO, "sucursal": "1", "fecha": fecha},
                   lambda b: any(e["inicio"] == a_las("10:00") for e in b.get("espacios", [])))

    # Reserva propia y traslapes.
    propia = await qa.exito("reserva propia del cliente 15", "cliente", c15, "agendar_cita",
                            {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("10:00")},
                            lambda b: b.get("estado") == "confirmada" and b.get("cliente_id") == 15,
                            lambda b: {k: b.get(k) for k in ("estado", "inicio", "fin", "calendar_sincronizado")})
    cita15 = propia.get("cita_id")
    await qa.rechazo("traslape en la misma sucursal (10:05)", "cliente", c16, "agendar_cita",
                     {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("10:05")}, "HORARIO_NO_DISPONIBLE")
    await qa.rechazo("mismo horario exacto", "cliente", c16, "agendar_cita",
                     {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("10:00")}, "HORARIO_NO_DISPONIBLE")
    otra = await qa.exito("mismo horario en otra sucursal", "cliente", c16, "agendar_cita",
                          {"servicio": SERVICIO, "sucursal": "2", "inicio": a_las("10:00")},
                          lambda b: b.get("estado") == "confirmada")
    contigua = await qa.exito("cita contigua sin traslape (10:10)", "cliente", c16, "agendar_cita",
                              {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("10:10")},
                              lambda b: b.get("estado") == "confirmada")
    await qa.rechazo("fuera de horario (18:00)", "cliente", c15, "agendar_cita",
                     {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("18:00")}, "FUERA_DE_HORARIO")

    # Alcance por rol: citas ajenas, otro cliente, otra sucursal y gerente.
    await qa.rechazo("cancelar la cita de otro cliente", "cliente", c16, "cancelar_cita",
                     {"cita_id": cita15}, "CITA_NO_ENCONTRADA")
    # El cliente_id ajeno se ignora: la identidad sale del JWT y la cita queda a nombre del 16.
    ajena = await qa.exito("cliente_id ajeno se ignora (queda a nombre del JWT)", "cliente", c16, "agendar_cita",
                           {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("11:00"), "cliente_id": 15},
                           lambda b: b.get("cliente_id") == 16, lambda b: {"cliente_id": b.get("cliente_id")})
    await qa.exito("limpieza: cancelar la cita de las 11:00", "cliente", c16, "cancelar_cita",
                   {"cita_id": ajena.get("cita_id")}, lambda b: b.get("estado") == "cancelada")
    await qa.rechazo("gerente no reserva", "gerente", ger, "agendar_cita",
                     {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("11:00")}, "FORBIDDEN_ROLE")
    await qa.rechazo("farmacéutico de la sucursal 2 consulta la 1", "farmaceutico", f2, "agenda_sucursal",
                     {"sucursal": "1", "fecha": fecha}, "FORBIDDEN_SCOPE")
    await qa.exito("farmacéutico de la sucursal 1 ve su agenda", "farmaceutico", f1, "agenda_sucursal",
                   {"sucursal": "1", "fecha": fecha},
                   lambda b: {x["cita_id"] for x in b.get("citas", []) if x.get("estado") == "confirmada"}
                   == {cita15, contigua.get("cita_id")})
    await qa.exito("cliente 15 solo ve su cita", "cliente", c15, "mis_citas", {},
                   lambda b: [x["cita_id"] for x in b.get("citas", [])] == [cita15])

    # Cancelación propia libera el espacio.
    await qa.exito("cancelación propia del cliente 15", "cliente", c15, "cancelar_cita", {"cita_id": cita15},
                   lambda b: b.get("estado") == "cancelada")
    await qa.rechazo("cancelar dos veces", "cliente", c15, "cancelar_cita", {"cita_id": cita15},
                     "ESTADO_INVALIDO")
    liberada = await qa.exito("el espacio cancelado queda libre", "cliente", c16, "agendar_cita",
                              {"servicio": SERVICIO, "sucursal": "1", "inicio": a_las("10:00")},
                              lambda b: b.get("estado") == "confirmada")
    for nombre, cita in (("otra sucursal", otra), ("contigua", contigua), ("liberada", liberada)):
        await qa.exito(f"limpieza: cancelar cita {nombre}", "cliente", c16, "cancelar_cita",
                       {"cita_id": cita.get("cita_id")}, lambda b: b.get("estado") == "cancelada")
    await qa.exito("al final no quedan citas confirmadas", "gerente", ger, "agenda_sucursal",
                   {"sucursal": "1", "fecha": fecha},
                   lambda b: all(x.get("estado") == "cancelada" for x in b.get("citas", [])))

    # Transporte: sin token y con origen ajeno.
    qa.http("sin token", {"Origin": ORIGEN}, 401)
    qa.http("origen no permitido", {"Origin": "http://otro.test", "Authorization": f"Bearer {c15}"}, 403)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8015/mcp")
    parser.add_argument("--fecha", help="Día de prueba YYYY-MM-DD (por defecto, el próximo día hábil a 3 días)")
    parser.add_argument("--salida", help="Archivo JSON con el registro de casos")
    args = parser.parse_args()
    secreto = os.environ.get("ROBOTIN_JWT_SECRET")
    if not secreto:
        raise SystemExit("Defina ROBOTIN_JWT_SECRET en el entorno")
    dia = date.fromisoformat(args.fecha) if args.fecha else proximo_dia_habil(date.today())
    esperar_servidor(args.url)
    qa = Qa(args.url, secreto)
    inicio = time.monotonic()
    asyncio.run(recorrer(qa, dia))
    fallidos = [c["caso"] for c in qa.casos if not c["ok"]]
    registro = {
        "issue": "#26",
        "instancia": args.url,
        "ejecutado": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dia_prueba": dia.isoformat(),
        "duracion_s": round(time.monotonic() - inicio, 2),
        "resumen": {"casos": len(qa.casos), "ok": len(qa.casos) - len(fallidos), "fallidos": fallidos},
        "casos": qa.casos,
        "nota": "JWT firmados en memoria; no se registran tokens ni secretos.",
    }
    if args.salida:
        with open(args.salida, "w", encoding="utf-8") as archivo:
            json.dump(registro, archivo, ensure_ascii=False, indent=2)
            archivo.write("\n")
    print(f"{registro['resumen']['ok']}/{len(qa.casos)} casos OK en {registro['duracion_s']} s")
    return 1 if fallidos else 0


if __name__ == "__main__":
    sys.exit(main())
