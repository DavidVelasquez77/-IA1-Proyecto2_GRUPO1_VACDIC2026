"""CLI independiente para fase2/compras, compatible con fase2.pipeline (#32)."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from .config import ConfigError, PurchasesConfig, load_config
from .data import read_purchase_inputs
from .export import export_purchase_outputs
from .processor import process_purchases


def run(config: PurchasesConfig) -> dict[str, Any]:
    print(
        f"[compras] origen={config.source_mode} pronostico={config.pronostico_csv.name} "
        f"run_id={config.run_id} version={config.compras_version}",
        flush=True,
    )
    inputs = read_purchase_inputs(config)
    result = process_purchases(inputs, config)
    exported = export_purchase_outputs(config.output_dir, result)
    summary = exported["summary"]
    print(
        f"[compras] OK · series={summary['series_evaluadas']} · "
        f"proveedores={summary['proveedores_con_orden']} · ordenes={summary['ordenes_generadas']} · "
        f"unidades={summary['total_unidades_pedidas']} · "
        f"inventario_suficiente={summary['omitidas_inventario_suficiente']} · "
        f"sin_correspondencia={summary['filas_sin_correspondencia']}",
        flush=True,
    )
    return exported


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fase2.compras",
        description="Genera órdenes de compra CSV reproducibles por proveedor a partir del pronóstico de Farmacia.",
    )
    parser.add_argument("--config", help="YAML standalone o config.efectiva.yaml del pipeline")
    parser.add_argument("--run-dir", help="Carpeta de corrida al invocar desde fase2.pipeline")
    parser.add_argument("--salida", help="Carpeta destino de los CSV por proveedor y sin_correspondencia.csv")
    parser.add_argument("--pronostico-csv", help="Ruta explícita a pronostico_compras.csv o fixture")
    parser.add_argument("--csv-dir", help="Carpeta de CSVs limpios (producto.csv, sucursal.csv)")
    parser.add_argument("--sql-dump", help="Dump SQL opcional (p. ej. db/farmacia/paquete/02_datos_ejemplo.sql)")
    parser.add_argument("--proveedores-csv", help="CSV opcional de cruce producto_id -> proveedor")
    parser.add_argument("--fecha-corte", help="Override de fecha_corte (YYYY-MM-DD)")
    parser.add_argument("--run-id", help="Override de run_id")
    parser.add_argument("--version", help="Versión de corrida para los CSVs (ej. compras-v1.0.0)")
    parser.add_argument("--es-fixture", action="store_true", default=None, help="Marca la corrida como fixture en resumen_compras.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {
        "run_dir": args.run_dir,
        "salida": args.salida,
        "pronostico_csv": args.pronostico_csv,
        "csv_dir": args.csv_dir,
        "sql_dump": args.sql_dump,
        "proveedores_csv": args.proveedores_csv,
        "fecha_corte": args.fecha_corte,
        "run_id": args.run_id,
        "version": args.version,
        "es_fixture": args.es_fixture,
    }
    try:
        config = load_config(args.config, overrides={k: v for k, v in overrides.items() if v is not None})
        exported = run(config)
    except (ConfigError, RuntimeError, ValueError, OSError) as exc:
        print(f"[compras] ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"[compras] Sin correspondencia: {exported['unmatched_path']}")
    print(f"[compras] Resumen JSON: {exported['summary_json_path']}")
    for order_path in exported["order_paths"]:
        print(f"[compras] Orden proveedor: {order_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
