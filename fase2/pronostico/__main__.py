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


def run(config: ForecastConfig, output_dir: Path, run_dir: Path | None = None,
        escenario_sintetico: bool = False) -> dict[str, Any]:
    if escenario_sintetico and (run_dir or (output_dir.exists() and any(output_dir.iterdir()))):
        raise ValueError("El escenario sintético requiere una carpeta de salida nueva y ejecución independiente")
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    from fase2.limpieza.analitica import MARCA, leer_snapshot, limpiar_vistas
    snapshot = run_dir / "limpieza" if run_dir else None
    if snapshot and (snapshot / MARCA).is_file():
        print("[pronostico] leyendo la limpieza analítica de esta corrida", flush=True)
        tables = leer_snapshot(snapshot)
        cleaning_quality = json.loads((snapshot / "reporte_calidad.json").read_text(encoding="utf-8"))
    else:
        print("[pronostico] leyendo y limpiando vistas de Farmacia en solo lectura", flush=True)
        tables, cleaning_quality = limpiar_vistas(read_tables(config), config)
    if escenario_sintetico:
        from dataclasses import replace
        from .escenario import inventario_simulado
        tables = dict(tables)
        tables["inventario"] = inventario_simulado(tables, config)
        config = replace(config, inventory_available_asof_verified=True, sales_complete=False, signals_path=None)
        _write_csv(output_dir / "inventario_simulado.csv", tables["inventario"])
        _write_json(output_dir / "procedencia_simulacion.json", {
            "escenario_sintetico": True,
            "ventas": "Farmacia configurada, solo lectura",
            "inventario": "Simulado desde ventas de las cuatro semanas anteriores, cobertura hipotética de cuatro semanas",
            "stock_seguridad": "Varianza propia o agrupada del producto; si falta, buffer hipotético de media semana de pronóstico",
            "uso": "Demostración académica; las cantidades no son órdenes de compra reales",
        })
    panel, joins, quality = build_panel(config, tables)
    quality["escenario_sintetico"] = escenario_sintetico
    from .senales import SenalesDisponibles
    signals = SenalesDisponibles(tables, config.signals_path) if config.signals_path else None
    quality["senales_temporales_auditadas"] = signals is not None
    if config.signals_path:
        import hashlib
        quality["senales_auditoria_sha256"] = hashlib.sha256(config.signals_path.read_bytes()).hexdigest()
    quality["limpieza_analitica"] = cleaning_quality["tablas"]
    print(f"[pronostico] panel construido: {len(panel)} celdas; auditando señales y quiebres", flush=True)
    joins.extend(context_join_audits(panel, tables))
    breaks = break_table(panel, tables, config)
    print("[pronostico] comparando baseline, Ridge, bosque y SARIMA con cortes temporales", flush=True)
    metrics, backtest, folds, chosen, series_scope = compare_models(panel, config, signals)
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
    importance_rows: list[dict[str, Any]] = []
    current = forecast_current(panel, config, chosen, importance_rows, signals)
    importance = pd.DataFrame(importance_rows, columns=[
        "modelo", "horizonte", "variable", "importancia_relativa", "coeficiente", "metodo", "n_entrenamiento",
    ])
    purchases, purchase_audit = build_purchase_output(
        panel, tables["inventario"], current, backtest, chosen, config, pooled_sigma=escenario_sintetico,
        buffer_demo_semanas=0.5 if escenario_sintetico else None,
    )
    decisions = build_decisions(panel, tables["promocion"], config.cutoff, current, chosen)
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
    _write_csv(output_dir / "importancia_variables.csv", importance)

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
        importance=importance,
    )
    run_info = {
        "estado": "completada",
        "escenario_sintetico": escenario_sintetico,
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
    parser.add_argument("--escenario-sintetico", action="store_true",
                        help="Demostración independiente con inventario simulado; requiere --salida nueva")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.escenario_sintetico and (not args.salida or args.run_dir):
            raise ValueError("Use --escenario-sintetico con --salida y sin --run-dir")
        output_dir = Path(args.salida) if args.salida else config.output_dir
        result = run(config, output_dir, Path(args.run_dir) if args.run_dir else None, args.escenario_sintetico)
    except (ConfigError, RuntimeError, ValueError, OSError) as exc:
        print(f"[pronostico] ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"[pronostico] OK · modelo={result['model']} · compras={result['rows']} filas · {result['output_dir']}")
    print(f"[pronostico] Reporte: {result['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
