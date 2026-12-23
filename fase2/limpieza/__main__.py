"""Comando de la etapa de limpieza.

Desde el runner (contracts/pipeline.md §5):
  python -m fase2.limpieza --config <run_dir>/config.efectiva.yaml --run-dir <run_dir> --salida <run_dir>/limpieza
Suelto, sobre una carpeta de CSV:
  python -m fase2.limpieza --entrada ruta/practica --salida salidas/limpieza --fecha-corte 2026-11-29

Códigos de salida: 0 bien, 2 configuración inválida, 3 entrada faltante o encabezado inválido (R01).
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import date
from pathlib import Path

from .esquema import ORDEN
from .motor import Parametros, TablaRechazada, cargar_equivalencias, limpiar
from .reporte import escribir, sha256

RAIZ = Path(__file__).resolve().parents[2]
EQUIVALENCIAS = Path(__file__).resolve().parent / "equivalencias.csv"
FORMATOS = ["%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M"]


class ErrorEntrada(Exception):
    def __init__(self, mensaje: str, codigo: int) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


def leer_csv(ruta: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Todo se lee como texto: los tipos se convierten después, columna por columna."""
    with ruta.open(newline="", encoding="utf-8-sig") as archivo:
        lector = csv.DictReader(archivo)
        encabezado = [c.strip() for c in (lector.fieldnames or [])]
        lector.fieldnames = encabezado
        return encabezado, [{k: (v if v is not None else "") for k, v in fila.items() if k is not None} for fila in lector]


def _desde_config(ruta: Path) -> dict:
    import yaml

    try:
        config = yaml.safe_load(ruta.read_text(encoding="utf-8"))
        practica = config["origen"]["practica"]
        etapa = (config.get("etapas") or {}).get("limpieza") or {}
        return {
            "entrada": Path(practica["directorio"]),
            "formatos": list(practica.get("formatos_fecha") or FORMATOS),
            "fecha_corte": date.fromisoformat(str(config["fecha_corte"])),
            "parametros": etapa.get("parametros") or {},
        }
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ErrorEntrada(f"Configuración inválida para limpieza: {error}", 2) from None


def _resolver(ruta: Path) -> Path:
    return ruta if ruta.is_absolute() else (Path.cwd() / ruta)


def ejecutar(argumentos: argparse.Namespace) -> int:
    if argumentos.config:
        opciones = _desde_config(argumentos.config)
    else:
        if not argumentos.entrada:
            raise ErrorEntrada("Indique --config o --entrada", 2)
        opciones = {
            "entrada": argumentos.entrada,
            "formatos": FORMATOS,
            "fecha_corte": date.fromisoformat(argumentos.fecha_corte),
            "parametros": {},
        }
    p = opciones["parametros"]
    entrada = _resolver(opciones["entrada"])
    equivalencias = _resolver(Path(argumentos.equivalencias or p.get("equivalencias") or EQUIVALENCIAS))
    if not entrada.is_dir():
        raise ErrorEntrada(f"No existe la carpeta de entrada {entrada}", 3)
    if not equivalencias.is_file():
        raise ErrorEntrada(f"No existe la tabla de equivalencias {equivalencias}", 3)

    tablas = {}
    entradas = []
    for nombre in ORDEN:
        ruta = entrada / f"{nombre}.csv"
        if not ruta.is_file():
            continue
        tablas[nombre] = leer_csv(ruta)
        entradas.append({"archivo": f"{entrada.name}/{ruta.name}", "sha256": sha256(ruta), "filas": len(tablas[nombre][1])})
    if not tablas:
        raise ErrorEntrada(f"La carpeta {entrada} no tiene ninguna de las tablas {', '.join(ORDEN)}", 3)

    parametros = Parametros(
        opciones["formatos"],
        opciones["fecha_corte"],
        cargar_equivalencias(leer_csv(equivalencias)[1]),
        atipico_factor_iqr=float(p.get("atipico_factor_iqr", 3.0)),
        atipico_veces_mediana=float(p.get("atipico_veces_mediana", 5.0)),
    )
    try:
        resultado = limpiar(tablas, parametros)
    except TablaRechazada as error:
        print(f"ESQUEMA_INVALIDO en {error.tabla}.csv", file=sys.stderr)
        print(f"  columnas esperadas: {', '.join(error.esperadas)}", file=sys.stderr)
        print(f"  columnas recibidas: {', '.join(error.recibidas)}", file=sys.stderr)
        return 3

    run_id = os.environ.get("ROBOTIN_RUN_ID") or argumentos.run_id or "limpieza-manual"
    es_fixture = bool(p.get("es_fixture", _es_muestra(entrada)))
    salida = _resolver(argumentos.salida)
    salida.mkdir(parents=True, exist_ok=True)
    reporte = escribir(resultado, salida, entradas, parametros, run_id, es_fixture, sha256(equivalencias))
    for nombre, c in reporte["tablas"].items():
        print(f"{nombre}: {c['filas_entrada']} → {c['conservadas']} conservadas "
              f"({c['corregidas']} corregidas), {c['descartadas']} descartadas, {c['cuarentena']} en cuarentena")
    print(f"Reporte: {salida / 'reporte_calidad.json'}")
    return 0 if reporte["idempotencia"]["verificada"] else 4


def _es_muestra(entrada: Path) -> bool:
    """Las muestras versionadas del repositorio marcan la corrida como de prueba."""
    try:
        relativa = entrada.resolve().relative_to(RAIZ)
    except ValueError:
        return False
    return relativa.parts[:1] == ("tests",) or relativa.parts[:3] == ("fase2", "docs", "muestras")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m fase2.limpieza", description="Limpieza de los CSV de práctica (#22)")
    parser.add_argument("--config", type=Path, help="config.efectiva.yaml que entrega el runner")
    parser.add_argument("--run-dir", type=Path, help="Carpeta de la corrida (la entrega el runner)")
    parser.add_argument("--salida", type=Path, required=True, help="Carpeta donde se escriben datos/, cuarentena/ y el reporte")
    parser.add_argument("--entrada", type=Path, help="Carpeta con los CSV, si no se usa --config")
    parser.add_argument("--fecha-corte", default=date.today().isoformat(), help="YYYY-MM-DD, si no se usa --config")
    parser.add_argument("--equivalencias", help="CSV tabla,campo,valor_original,valor_normalizado")
    parser.add_argument("--run-id", help="Identificador si se corre fuera del runner")
    argumentos = parser.parse_args(argv)
    try:
        return ejecutar(argumentos)
    except ErrorEntrada as error:
        print(str(error), file=sys.stderr)
        return error.codigo


if __name__ == "__main__":
    sys.exit(main())
