"""Limpieza de las vistas analíticas autorizadas para el pipeline de Farmacia."""
from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
import sys

import pandas as pd
import yaml

from .__main__ import EQUIVALENCIAS, FORMATOS, leer_csv
from .esquema import Columna as C, Tabla
from .motor import Limpiador, Parametros, cargar_equivalencias
from .reporte import agrupar

MARCA = "origen_analitico.json"
ESQUEMAS = {
    "ventas": Tabla("venta", "venta_id", (
        C("venta_id", "entero"), C("fecha", "timestamp"), C("sucursal_id", "entero"),
        C("total", "decimal", minimo=Decimal("0")),
    )),
    "detalle": Tabla("detalle_venta", "detalle_id", (
        C("detalle_id", "entero"), C("venta_id", "entero"), C("producto_id", "entero"),
        C("cantidad", "entero", minimo=Decimal("0"), minimo_exclusivo=True),
        C("precio_unitario", "decimal", minimo=Decimal("0"), minimo_exclusivo=True),
        C("descuento", "decimal", minimo=Decimal("0"), maximo=Decimal("100")),
    )),
    "producto": Tabla("producto", "producto_id", (
        C("producto_id", "entero"), C("nombre", "texto"), C("principio_activo", "texto", False),
        C("laboratorio_id", "entero"), C("categoria", "dimension"),
    )),
    "sucursal": Tabla("sucursal", "sucursal_id", (
        C("sucursal_id", "entero"), C("nombre", "texto"), C("region", "dimension"),
        C("estado", "dimension"),
    )),
    "laboratorio": Tabla("laboratorio", "laboratorio_id", (
        C("laboratorio_id", "entero"), C("nombre", "texto"), C("tipo", "dimension"),
    )),
}


def limpiar_vistas(tablas, config, equivalencias=EQUIVALENCIAS, parametros_etapa=None):
    """Aplica reglas de limpieza a las columnas visibles, sin recuperar datos personales."""
    opciones = parametros_etapa or {}
    parametros = Parametros(
        FORMATOS, config.coverage_end, cargar_equivalencias(leer_csv(Path(equivalencias))[1]),
        float(opciones.get("atipico_factor_iqr", 3.0)), float(opciones.get("atipico_veces_mediana", 5.0)),
    )
    limpiador = Limpiador(parametros)
    limpiador._desconocidos = defaultdict(list)
    resultados = {}
    for clave, esquema in ESQUEMAS.items():
        frame = tablas[clave][esquema.encabezado]
        registros = frame.astype(object).where(pd.notna(frame), "").to_dict("records")
        filas = [{k: (v.isoformat() if hasattr(v, "isoformat") else str(v)) for k, v in r.items()}
                 for r in registros]
        resultados[clave] = limpiador.tabla(esquema, esquema.encabezado, filas)

    # Las claves que dejan de existir tras limpiar no deben entrar en los joins.
    relaciones = (
        ("producto", "laboratorio_id", "laboratorio", "laboratorio_id"),
        ("ventas", "sucursal_id", "sucursal", "sucursal_id"),
        ("detalle", "venta_id", "ventas", "venta_id"),
        ("detalle", "producto_id", "producto", "producto_id"),
    )
    from .motor import Evento
    for hija, campo, padre, pk in relaciones:
        validas = {f.valores[pk] for f in resultados[padre].destino("conservada")}
        for fila in resultados[hija].destino("conservada"):
            if fila.valores[campo] not in validas:
                limpiador._decidir(fila, "cuarentena", Evento(
                    "R17", ESQUEMAS[hija].nombre, "cuarentena",
                    fila.valores[ESQUEMAS[hija].pk], f"{campo} sin referencia limpia en {padre}.",
                ))
    limpios = dict(tablas)
    for clave, resultado in resultados.items():
        filas = [f.valores for f in resultado.destino("conservada")]
        frame = pd.DataFrame(filas, columns=ESQUEMAS[clave].encabezado)
        for columna in ESQUEMAS[clave].columnas:
            if columna.tipo in {"entero", "decimal"}:
                frame[columna.nombre] = pd.to_numeric(frame[columna.nombre], errors="raise")
        if clave == "ventas":
            frame["fecha"] = pd.to_datetime(frame["fecha"])
        limpios[clave] = frame
    eventos = [e for r in resultados.values() for f in r.filas
               for e in ([f.decision] if f.decision else f.correcciones)]
    detalles = [f.valores for f in resultados["detalle"].destino("conservada")]
    for campo in ("cantidad", "precio_unitario"):
        por_producto = defaultdict(list)
        for fila in detalles:
            por_producto[fila["producto_id"]].append(fila)
        for grupo in por_producto.values():
            eventos.extend(limpiador._atipicos("detalle_venta", "detalle_id", grupo, campo))
    # Sin identidad de cliente en la vista no se pueden eliminar tickets parecidos con seguridad.
    candidatos = defaultdict(list)
    for fila in resultados["ventas"].destino("conservada"):
        v = fila.valores
        candidatos[(v["sucursal_id"], v["fecha"][:16], v["total"])].append(int(v["venta_id"]))
    for ids in candidatos.values():
        if len(ids) > 1:
            eventos.append(Evento("R13", "venta", "reportar", ids,
                                   "Tickets similares sin identidad de cliente visible; se conservan para revisión."))
    reporte = {
        "origen": "vistas_postgres", "fecha_corte": config.cutoff.isoformat(),
        "tablas": {ESQUEMAS[k].nombre: r.conteos() for k, r in resultados.items()},
        "reglas": agrupar(eventos),
    }
    return limpios, reporte


FECHAS = {
    "inventario": ("fecha",), "promocion": ("fecha_inicio", "fecha_fin"),
    "abastecimiento": ("fecha_pedido", "fecha_entrega"),
    "evento": ("fecha_inicio", "fecha_fin"), "epidemiologia": ("semana_inicio",),
}


def guardar_snapshot(tablas, reporte, salida):
    salida = Path(salida)
    datos = salida / "datos"
    datos.mkdir(parents=True, exist_ok=True)
    for nombre, frame in tablas.items():
        frame.to_csv(datos / f"{nombre}.csv", index=False, encoding="utf-8", lineterminator="\n")
    (salida / MARCA).write_text(json.dumps({"origen": "vistas_postgres", "tablas": list(tablas)},
                                           ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (salida / "reporte_calidad.json").write_text(json.dumps(reporte, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lineas = ["# Calidad de vistas analíticas", "", f"Corte: {reporte['fecha_corte']}", "",
              "| Tabla | Entrada | Conservadas | Descartadas | Cuarentena |", "| --- | ---: | ---: | ---: | ---: |"]
    for nombre, c in reporte["tablas"].items():
        lineas.append(f"| {nombre} | {c['filas_entrada']} | {c['conservadas']} | {c['descartadas']} | {c['cuarentena']} |")
    lineas += ["", "## Reglas aplicadas", ""]
    lineas += [f"- {r['regla_id']} · {r['tabla']} · {r['accion']} · {r['filas']} filas · {r['motivo']}" for r in reporte["reglas"]]
    (salida / "reporte_calidad.md").write_text("\n".join(lineas) + "\n", encoding="utf-8")


def leer_snapshot(salida):
    salida = Path(salida)
    marca = json.loads((salida / MARCA).read_text(encoding="utf-8"))
    tablas = {}
    for nombre in marca["tablas"]:
        frame = pd.read_csv(salida / "datos" / f"{nombre}.csv", keep_default_na=False, na_values=[""])
        for campo in FECHAS.get(nombre, ()):
            frame[campo] = pd.to_datetime(frame[campo]).dt.date
        if nombre == "ventas":
            frame["fecha"] = pd.to_datetime(frame["fecha"])
        tablas[nombre] = frame
    return tablas


def aplicar_snapshot_analitico(tablas, salida):
    """Conserva solo filas limpias y valores normalizados, con metadatos autorizados."""
    salida = Path(salida)
    if not (salida / MARCA).is_file():
        return tablas
    resultado = dict(tablas)
    for nombre, archivo, clave in (
        ("venta", "ventas", "venta_id"), ("detalle_venta", "detalle", "detalle_id"),
        ("producto", "producto", "producto_id"), ("sucursal", "sucursal", "sucursal_id"),
    ):
        if nombre not in tablas:
            continue
        limpio = pd.read_csv(salida / "datos" / f"{archivo}.csv", keep_default_na=False, na_values=[""])
        original = tablas[nombre]
        columnas = [c for c in limpio.columns if c in original.columns]
        if clave not in columnas:
            raise ValueError(f"Falta {clave} en el snapshot de limpieza.")
        resultado[nombre] = limpio[columnas].merge(
            original.drop(columns=[c for c in columnas if c != clave]),
            on=clave, how="inner", validate="one_to_one",
        )
    return resultado


def main(argv=None):
    from fase2.pronostico.config import load_config
    from fase2.pronostico.data import read_tables

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--run-dir")
    parser.add_argument("--salida", required=True)
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        raw = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
        opciones = ((raw.get("etapas") or {}).get("limpieza") or {}).get("parametros") or {}
        equivalencias = opciones.get("equivalencias") or EQUIVALENCIAS
        tablas, reporte = limpiar_vistas(read_tables(config), config, equivalencias, opciones)
        guardar_snapshot(tablas, reporte, args.salida)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"[limpieza analítica] ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"[limpieza analítica] OK · {args.salida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
