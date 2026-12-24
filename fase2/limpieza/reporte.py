"""Escribe tablas limpias, cuarentena y el reporte de calidad antes/después."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .esquema import ORDEN
from .motor import Evento, Parametros, ResultadoLimpieza, limpiar

NOTA = "Las corregidas están incluidas en conservadas; filas_entrada = conservadas + descartadas + cuarentena."


def sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _escribir_csv(ruta: Path, encabezado: list[str], filas: list[dict[str, str]]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=encabezado, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(filas)


def agrupar(eventos: list[Evento]) -> list[dict[str, Any]]:
    """Un renglón por regla, tabla, acción y motivo, con las llaves afectadas."""
    grupos: dict[tuple[str, str, str, str], list[Any]] = defaultdict(list)
    for e in eventos:
        llaves = e.llave if isinstance(e.llave, list) else [e.llave]
        grupos[(e.regla_id, e.tabla, e.accion, e.motivo)].extend(llaves)
    return [
        {"regla_id": r, "tabla": t, "accion": a, "filas": len(llaves), "llaves": llaves, "motivo": m}
        for (r, t, a, m), llaves in sorted(grupos.items(), key=lambda g: (g[0][0], ORDEN.index(g[0][1]) if g[0][1] in ORDEN else len(ORDEN), g[0][1], g[0][2], g[0][3]))
    ]


def escribir(
    resultado: ResultadoLimpieza,
    salida: Path,
    entradas: list[dict[str, Any]],
    parametros: Parametros,
    run_id: str,
    es_fixture: bool,
    equivalencias_sha256: str | None = None,
) -> dict[str, Any]:
    datos: dict[str, tuple[list[str], list[dict[str, str]]]] = {}
    for nombre, tabla in resultado.tablas.items():
        encabezado = tabla.tabla.encabezado
        conservadas = [f.valores for f in tabla.destino("conservada")]
        datos[nombre] = (encabezado, conservadas)
        _escribir_csv(salida / "datos" / f"{nombre}.csv", encabezado, conservadas)
        separadas = [
            {**{c: f.crudo.get(c, "") for c in encabezado}, "fila_origen": str(f.numero), "regla_id": f.decision.regla_id,
             "motivo": f.decision.motivo}
            for f in tabla.destino("cuarentena")
        ]
        if separadas:
            _escribir_csv(salida / "cuarentena" / f"{nombre}.csv", [*encabezado, "fila_origen", "regla_id", "motivo"], separadas)

    # R25: la salida vuelve a pasar por la limpieza y no debe cambiar.
    segunda = limpiar(datos, parametros)
    cambios = sum(
        t.conteos()["corregidas"] + t.conteos()["descartadas"] + t.conteos()["cuarentena"] for t in segunda.tablas.values()
    )
    reporte = {
        "run_id": run_id,
        "es_fixture": es_fixture,
        "fecha_corte": parametros.fecha_corte.isoformat(),
        "entradas": entradas,
        "tablas": {n: resultado.tablas[n].conteos() for n in ORDEN if n in resultado.tablas},
        "reglas": agrupar(resultado.eventos()),
        "no_evaluadas": resultado.no_evaluadas,
        "salidas": [
            {"archivo": f"datos/{n}.csv", "sha256": sha256(salida / "datos" / f"{n}.csv"), "filas": len(datos[n][1])}
            for n in ORDEN if n in datos
        ],
        "idempotencia": {"verificada": cambios == 0, "cambios_segunda_pasada": cambios},
        "parametros": {
            "formatos_fecha": parametros.formatos_fecha,
            "equivalencias_sha256": equivalencias_sha256,
            "atipico_factor_iqr": parametros.atipico_factor_iqr,
            "atipico_veces_mediana": parametros.atipico_veces_mediana,
        },
        "note": NOTA,
    }
    (salida / "reporte_calidad.json").write_text(json.dumps(reporte, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (salida / "reporte_calidad.md").write_text(markdown(reporte), encoding="utf-8")
    return reporte


def markdown(reporte: dict[str, Any]) -> str:
    lineas = [
        f"# Reporte de calidad · {reporte['run_id']}",
        "",
        f"Corte `{reporte['fecha_corte']}` · datos de prueba: {'sí' if reporte['es_fixture'] else 'no'} · "
        f"idempotencia verificada: {'sí' if reporte['idempotencia']['verificada'] else 'no'}.",
        "",
        "## Antes y después por tabla",
        "",
        "| Tabla | Antes (filas) | Después (conservadas) | Corregidas | Descartadas | Cuarentena |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for nombre, c in reporte["tablas"].items():
        lineas.append(f"| {nombre} | {c['filas_entrada']} | {c['conservadas']} | {c['corregidas']} | {c['descartadas']} | {c['cuarentena']} |")
    lineas += ["", "## Decisiones por regla", "", "| Regla | Tabla | Acción | Filas | Llaves | Motivo |", "| --- | --- | --- | ---: | --- | --- |"]
    for r in reporte["reglas"]:
        llaves = ", ".join(str(ll) for ll in r["llaves"][:10]) + (" …" if len(r["llaves"]) > 10 else "")
        lineas.append(f"| {r['regla_id']} | {r['tabla']} | {r['accion']} | {r['filas']} | {llaves} | {r['motivo']} |")
    if reporte["no_evaluadas"]:
        lineas += ["", "## Reglas no evaluadas", ""]
        lineas += [f"* {n['regla_id']} en {n['tabla']}: {n['motivo']}" for n in reporte["no_evaluadas"]]
    lineas += ["", "## Entradas", "", "| Archivo | Filas | SHA-256 |", "| --- | ---: | --- |"]
    lineas += [f"| {e['archivo']} | {e['filas']} | `{e['sha256'][:16]}…` |" for e in reporte["entradas"]]
    lineas += ["", reporte["note"], ""]
    return "\n".join(lineas)
