"""Exportación reproducible de CSVs por proveedor, sin_correspondencia.csv y resumen (#32)."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from .processor import PurchaseResult

ORDER_CSV_COLUMNS = [
    "proveedor",
    "producto_id",
    "producto",
    "presentacion",
    "sucursal_id",
    "sucursal",
    "periodo",
    "unidades_pronosticadas_4_semanas",
    "existencias_al_corte",
    "stock_seguridad_unidades",
    "cantidad_sugerida",
    "fecha_corte",
    "run_id",
    "version_corrida",
]

UNMATCHED_CSV_COLUMNS = [
    "producto_id",
    "producto",
    "sucursal_id",
    "sucursal",
    "proveedor",
    "periodo",
    "unidades_pronosticadas_4_semanas",
    "existencias_al_corte",
    "stock_seguridad_unidades",
    "cantidad_sugerida",
    "fecha_corte",
    "motivo",
    "detalle",
    "run_id",
    "version_corrida",
]


def _slugify_provider(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    return slug or "proveedor"


def _assign_provider_filenames(providers: list[str]) -> dict[str, str]:
    base_counts: dict[str, list[str]] = {}
    for name in sorted(providers):
        slug = _slugify_provider(name)
        base_counts.setdefault(slug, []).append(name)

    filenames: dict[str, str] = {}
    for slug, names in sorted(base_counts.items()):
        if len(names) == 1:
            filenames[names[0]] = f"orden_{slug}.csv"
        else:
            for name in sorted(names):
                suffix = hashlib.sha256(name.encode("utf-8")).hexdigest()[:6]
                filenames[name] = f"orden_{slug}_{suffix}.csv"
    return filenames


def _write_csv_rows(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})
    tmp.replace(path)
    return path


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _build_markdown_summary(summary: dict[str, Any]) -> str:
    lines = [
        f"# Resumen de órdenes de compra (`{summary['run_id']}`)",
        "",
        f"- **Versión:** `{summary['version_corrida']}`",
        f"- **Fecha de corte:** `{summary['fecha_corte']}`",
        f"- **Es fixture:** `{summary['es_fixture']}`",
        f"- **Series evaluadas (`producto × sucursal × corte`):** `{summary['series_evaluadas']}`",
        f"- **Proveedores con orden emitida:** `{summary['proveedores_con_orden']}`",
        f"- **Líneas de compra emitidas:** `{summary['ordenes_generadas']}`",
        f"- **Total de unidades sugeridas:** `{summary['total_unidades_pedidas']}`",
        f"- **Omitidas por inventario suficiente (`cantidad_sugerida == 0`):** `{summary['omitidas_inventario_suficiente']}`",
        f"- **Filas en `sin_correspondencia.csv`:** `{summary['filas_sin_correspondencia']}`",
        "",
    ]
    provider_files = summary.get("archivos_proveedores", [])
    if provider_files:
        lines.extend(
            [
                "## Archivos generados por proveedor",
                "",
                "| Proveedor | Archivo CSV | Líneas | Unidades totales |",
                "| --- | --- | ---: | ---: |",
            ]
        )
        for item in provider_files:
            lines.append(
                f"| {item['proveedor']} | `{item['archivo']}` | {item['lineas']} | {item['unidades_totales']} |"
            )
        lines.append("")
    else:
        lines.extend(
            [
                "## Archivos generados por proveedor",
                "",
                "_No se emitieron CSVs de orden porque ninguna serie válida presentó `cantidad_sugerida > 0`._",
                "",
            ]
        )

    motivos = summary.get("motivos_sin_correspondencia", {})
    if motivos:
        lines.extend(
            [
                "## Motivos en `sin_correspondencia.csv`",
                "",
                "| Motivo | Filas |",
                "| --- | ---: |",
            ]
        )
        for motivo, count in motivos.items():
            lines.append(f"| `{motivo}` | {count} |")
        lines.append("")

    return "\n".join(lines)


def export_purchase_outputs(output_dir: Path, result: PurchaseResult) -> dict[str, Any]:
    """Escribe un CSV por proveedor (>0), sin_correspondencia.csv y resumen_compras.{json,md}."""
    output_dir.mkdir(parents=True, exist_ok=True)
    for stale in output_dir.glob("orden_*.csv"):
        stale.unlink()

    filenames = _assign_provider_filenames(list(result.orders_by_provider))
    provider_files_meta: list[dict[str, Any]] = []
    written_order_paths: list[Path] = []

    for provider, rows in result.orders_by_provider.items():
        if not rows:
            continue
        filename = filenames[provider]
        csv_path = _write_csv_rows(output_dir / filename, ORDER_CSV_COLUMNS, rows)
        written_order_paths.append(csv_path)
        provider_files_meta.append(
            {
                "proveedor": provider,
                "archivo": filename,
                "lineas": len(rows),
                "unidades_totales": sum(int(r["cantidad_sugerida"]) for r in rows),
            }
        )

    unmatched_path = _write_csv_rows(
        output_dir / "sin_correspondencia.csv",
        UNMATCHED_CSV_COLUMNS,
        result.unmatched_rows,
    )

    summary_payload = {
        **result.summary,
        "archivos_proveedores": provider_files_meta,
    }
    summary_json_path = _write_json(output_dir / "resumen_compras.json", summary_payload)
    summary_md_path = output_dir / "resumen_compras.md"
    summary_md_path.write_text(_build_markdown_summary(summary_payload), encoding="utf-8", newline="\n")

    return {
        "order_paths": written_order_paths,
        "unmatched_path": unmatched_path,
        "summary_json_path": summary_json_path,
        "summary_md_path": summary_md_path,
        "summary": summary_payload,
    }
