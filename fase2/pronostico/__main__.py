"""Ejecuta quiebres, evaluación temporal, pronóstico y compras sugeridas."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .config import ConfigError, ForecastConfig, load_config
from .data import build_panel, context_join_audits, read_tables
from .decisions import build_decisions
from .modeling import break_table, compare_models, forecast_current
from .purchases import build_purchase_output
from .report import write_report


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")


def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n", na_rep="")


def run(config: ForecastConfig, output_dir: Path, run_dir: Path | None = None) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    print("[pronostico] leyendo tablas de Farmacia en solo lectura", flush=True)
    tables = read_tables(config)
    panel, joins, quality = build_panel(config, tables)
    print(f"[pronostico] panel construido: {len(panel)} celdas; auditando señales y quiebres", flush=True)
    joins.extend(context_join_audits(panel, tables))
    breaks = break_table(panel, tables, config)
    print("[pronostico] comparando baseline, Ridge y bosque con cortes temporales", flush=True)
    metrics, backtest, folds, chosen, series_scope = compare_models(panel, config)
    fold_cutoffs = [value + timedelta(days=6) for value in folds]
    print(f"[pronostico] modelo elegido por intersección común: {chosen}; generando horizonte actual", flush=True)
    current = forecast_current(panel, config, chosen)
    purchases, purchase_audit = build_purchase_output(
        panel, tables["inventario"], current, backtest, chosen, config,
    )
    decisions = build_decisions(panel, tables["promocion"], config.cutoff)
    print("[pronostico] guardando CSV, auditoría y reporte HTML", flush=True)
    join_frame = pd.DataFrame(joins)

    _write_csv(output_dir / "panel_semanal.csv", panel)
    _write_csv(output_dir / "join_audit.csv", join_frame)
    _write_csv(output_dir / "quiebres.csv", breaks)
    _write_csv(output_dir / "predicciones_backtest.csv", backtest)
    _write_csv(output_dir / "metricas_pronostico.csv", metrics)
    _write_csv(output_dir / "series_por_corte.csv", series_scope)
    _write_csv(output_dir / "pronostico_actual_detalle.csv", current)
    _write_csv(output_dir / "pronostico_compras.csv", purchases)
    _write_csv(output_dir / "compras_estado.csv", purchase_audit)
    _write_csv(output_dir / "decisiones_precio_promocion.csv", decisions)

    quality.update({
        "corte_configurado": config.cutoff.isoformat(),
        "zona_horaria_configurada": config.timezone,
        "cortes_temporales": [value.isoformat() for value in fold_cutoffs],
        "series_por_corte": series_scope.to_dict(orient="records"),
        "modelo_elegido": chosen,
        "predicciones_backtest": int(len(backtest)),
        "alertas_quiebre": int(len(breaks)),
        "filas_pronostico_actual": int(len(current)),
        "filas_compras_con_total": int((purchase_audit["estado"] == "calculada").sum()) if not purchase_audit.empty else 0,
        "inventario_disponibilidad_verificada": config.inventory_available_asof_verified,
    })
    _write_json(output_dir / "calidad_datos.json", quality)
    report_path = write_report(
        output_dir=output_dir,
        panel=panel,
        quality=quality,
        join_audit=join_frame,
        breaks=breaks,
        metrics=metrics,
        backtest_predictions=backtest,
        current_predictions=current,
        purchase_audit=purchase_audit,
        decisions=decisions,
        folds=fold_cutoffs,
        chosen_model=chosen,
        config=config,
    )
    run_info = {
        "estado": "completada",
        "run_id": os.environ.get("ROBOTIN_RUN_ID"),
        "fecha_corte": config.cutoff.isoformat(),
        "generado_en": datetime.now(ZoneInfo(config.timezone)).isoformat(timespec="seconds"),
        "salida": str(output_dir),
        "run_dir_runner": str(run_dir.resolve()) if run_dir else None,
        "modelo_elegido": chosen,
        "archivos": sorted(path.name for path in output_dir.iterdir() if path.is_file()),
    }
    _write_json(output_dir / "run_pronostico.json", run_info)
    return {"output_dir": output_dir, "report": report_path, "model": chosen, "rows": len(purchases)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Detecta quiebres, compara modelos temporales y exporta compras.")
    parser.add_argument("--config", required=True, help="YAML de configuración sin credenciales")
    parser.add_argument("--run-dir", help="Identificador/ruta de corrida cuando invoca fase2.pipeline")
    parser.add_argument("--salida", help="Carpeta del artefacto pronostico en el runner")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        output_dir = Path(args.salida) if args.salida else config.output_dir
        result = run(config, output_dir, Path(args.run_dir) if args.run_dir else None)
    except (ConfigError, RuntimeError, ValueError, OSError) as exc:
        print(f"[pronostico] ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"[pronostico] OK · modelo={result['model']} · compras={result['rows']} filas · {result['output_dir']}")
    print(f"[pronostico] Reporte: {result['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
