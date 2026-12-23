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

import numpy as np
import pandas as pd

from .config import ConfigError, ForecastConfig, load_config
from .data import build_panel, context_join_audits, read_tables
from .decisions import build_decisions
from .modeling import break_table, compare_models, forecast_current, metrics_by_series
from .purchases import build_purchase_output
from .report import write_report


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")


def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    frame.to_csv(path, index=False, encoding="utf-8", lineterminator="\n", na_rep="")


def _sarima_backtest_summary(backtest: pd.DataFrame) -> dict[str, int]:
    """Count finite SARIMA forecasts and distinct series-cut fits only."""
    keys = ["corte", "producto_id", "sucursal_id"]
    if backtest.empty:
        return {"ajustes_exitosos_serie_corte": 0, "predicciones_backtest_validas": 0}
    rows = backtest[backtest["modelo"] == "sarima"] if "modelo" in backtest else backtest
    if rows.empty:
        return {"ajustes_exitosos_serie_corte": 0, "predicciones_backtest_validas": 0}
    valid_states = {"pronosticado", "ajustado", "ajustado_con_truncamiento"}
    forecasts = pd.to_numeric(rows["pronosticado"], errors="coerce")
    valid = rows["estado_modelo"].isin(valid_states) & np.isfinite(forecasts)
    valid_rows = rows.loc[valid]
    successful_fits = valid_rows.drop_duplicates(keys).shape[0]
    return {
        "ajustes_exitosos_serie_corte": int(successful_fits),
        "predicciones_backtest_validas": int(len(valid_rows)),
    }


def run(config: ForecastConfig, output_dir: Path, run_dir: Path | None = None) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    print("[pronostico] leyendo tablas de Farmacia en solo lectura", flush=True)
    tables = read_tables(config)
    panel, joins, quality = build_panel(config, tables)
    print(f"[pronostico] panel construido: {len(panel)} celdas; auditando señales y quiebres", flush=True)
    joins.extend(context_join_audits(panel, tables))
    breaks = break_table(panel, tables, config)
    print("[pronostico] comparando baseline, Ridge, bosque y SARIMA con cortes temporales", flush=True)
    metrics, backtest, folds, chosen, series_scope = compare_models(panel, config)
    series_metrics = metrics_by_series(backtest)
    fold_cutoffs = [value + timedelta(days=6) for value in folds]
    if config.selected_model == "sarima":
        selected_metric = metrics[(metrics["subconjunto"] == "interseccion_seleccion") &
                                  (metrics["modelo"] == "sarima") & (metrics["horizonte"] == 0)]
        selected_n = int(selected_metric.iloc[0]["n"]) if not selected_metric.empty else 0
        if selected_n == 0:
            print("[pronostico] SARIMA fue solicitado manualmente, pero no tiene métricas en la intersección; no se presenta como ganador validado", flush=True)
        else:
            print(f"[pronostico] SARIMA fue solicitado manualmente; comparación común disponible con n={selected_n}", flush=True)
    else:
        print(f"[pronostico] modelo elegido por intersección común: {chosen}", flush=True)
    print("[pronostico] generando horizonte actual", flush=True)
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
    _write_csv(output_dir / "metricas_pronostico_serie.csv", series_metrics)
    _write_csv(output_dir / "series_por_corte.csv", series_scope)
    _write_csv(output_dir / "pronostico_actual_detalle.csv", current)
    _write_csv(output_dir / "pronostico_compras.csv", purchases)
    _write_csv(output_dir / "compras_estado.csv", purchase_audit)
    _write_csv(output_dir / "decisiones_precio_promocion.csv", decisions)

    sarima_backtest = backtest[backtest["modelo"] == "sarima"] if not backtest.empty else pd.DataFrame()
    sarima_backtest_summary = _sarima_backtest_summary(sarima_backtest)
    seasonality_columns = [
        "corte", "producto_id", "sucursal_id", "periodo_estacional", "evidencia_estacional",
        "estado_modelo", "motivo_modelo",
    ]
    seasonality_candidates = (
        sarima_backtest[seasonality_columns]
        .drop_duplicates(["corte", "producto_id", "sucursal_id"])
        .reset_index(drop=True)
        if not sarima_backtest.empty else pd.DataFrame(columns=seasonality_columns)
    )
    _write_csv(output_dir / "candidatos_estacionalidad.csv", seasonality_candidates)
    sarima_current = current[current["modelo_usado"].str.contains("sarima", case=False, na=False)] if not current.empty else pd.DataFrame()
    quality.update({
        "corte_configurado": config.cutoff.isoformat(),
        "zona_horaria_configurada": config.timezone,
        "cortes_temporales": [value.isoformat() for value in fold_cutoffs],
        "series_por_corte": series_scope.to_dict(orient="records"),
        "modelo_elegido": chosen,
        "seleccion_manual": config.selected_model != "auto",
        "seleccion_sarima_con_evidencia_comparable": bool(
            not metrics[(metrics["subconjunto"] == "interseccion_seleccion") &
                        (metrics["modelo"] == "sarima") & (metrics["horizonte"] == 0)].empty
            and int(metrics.loc[(metrics["subconjunto"] == "interseccion_seleccion") &
                                (metrics["modelo"] == "sarima") & (metrics["horizonte"] == 0), "n"].iloc[0]) > 0
        ),
        "predicciones_backtest": int(len(backtest)),
        "alertas_quiebre": int(len(breaks)),
        "filas_pronostico_actual": int(len(current)),
        "filas_compras_con_total": int((purchase_audit["estado"] == "calculada").sum()) if not purchase_audit.empty else 0,
        "inventario_disponibilidad_verificada": config.inventory_available_asof_verified,
        "sarima": {
            "orden": list(config.sarima_order),
            "orden_estacional": list(config.sarima_seasonal_order),
            "minimo_semanas_por_periodo": {
                str(period): max(config.min_history, period * config.sarima_min_cycles)
                for period in config.sarima_candidate_periods
            },
            **sarima_backtest_summary,
            "motivos_sin_ajuste": sarima_backtest.loc[sarima_backtest["pronosticado"].isna(), "motivo_modelo"].value_counts().to_dict() if not sarima_backtest.empty else {},
            "estados_pronostico_actual": sarima_current["estado"].value_counts().to_dict() if not sarima_current.empty else {},
            "periodos_elegidos": seasonality_candidates.loc[seasonality_candidates["periodo_estacional"].notna(), "periodo_estacional"].value_counts().to_dict(),
            "series_corte_sin_periodo_validado": int(seasonality_candidates["periodo_estacional"].isna().sum()),
            "nota_estacionalidad": "Los periodos se eligen por serie y corte solo si el seasonal-naive supera la media de las últimas cuatro semanas al menos 10% en tres validaciones internas; las validaciones usan semanas anteriores al corte.",
        },
    })
    _write_json(output_dir / "calidad_datos.json", quality)
    report_path = write_report(
        output_dir=output_dir,
        panel=panel,
        quality=quality,
        join_audit=join_frame,
        breaks=breaks,
        metrics=metrics,
        series_metrics=series_metrics,
        backtest_predictions=backtest,
        current_predictions=current,
        purchase_audit=purchase_audit,
        decisions=decisions,
        folds=fold_cutoffs,
        chosen_model=chosen,
        config=config,
        seasonality_candidates=seasonality_candidates,
    )
    run_info = {
        "estado": "completada",
        "run_id": os.environ.get("ROBOTIN_RUN_ID"),
        "fecha_corte": config.cutoff.isoformat(),
        "generado_en": datetime.now(ZoneInfo(config.timezone)).isoformat(timespec="seconds"),
        "salida": str(output_dir),
        "run_dir_runner": str(run_dir.resolve()) if run_dir else None,
        "modelo_elegido": chosen,
        "modelos_configurados": list(config.models),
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
