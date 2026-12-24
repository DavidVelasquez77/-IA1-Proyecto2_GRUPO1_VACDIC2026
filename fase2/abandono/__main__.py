"""CLI independiente para fase2/abandono, compatible con fase2.pipeline (#16/#22)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

from .config import ChurnConfig, ConfigError, load_config
from .data import build_temporal_splits, read_tables
from .evaluation import (
    build_risk_list_with_segments,
    compute_global_importance_and_meta,
    evaluate_cost_scenarios,
    explain_local_client,
    select_candidate_by_validation_cost,
)
from .export import export_model_and_metrics
from .modeling import rubric_level, safe_binary_metrics, train_and_compare
from .report import write_report_and_csvs
from .segmentation import MODEL_FEATURE_NAMES, add_segment_feature


def run(config: ChurnConfig, run_dir: Path | None = None) -> dict[str, Any]:
    print(f"[abandono] leyendo origen={config.source_mode} sin PII (corte={config.cutoff})", flush=True)
    tables = read_tables(config)
    if run_dir is not None:
        from fase2.limpieza.analitica import aplicar_snapshot_analitico
        tables = aplicar_snapshot_analitico(tables, run_dir / "limpieza")
    splits = build_temporal_splits(tables, config)
    print(
        f"[abandono] cortes: train={len(splits.train_cutoffs)} ({len(splits.train)} filas), "
        f"val={splits.val_cutoff} ({len(splits.val)} filas), "
        f"test={splits.test_cutoff} ({len(splits.test)} filas), "
        f"prod={splits.prod_cutoff} ({len(splits.prod)} filas)",
        flush=True,
    )

    candidates, _, info = train_and_compare(splits.train, splits.val, splits.test, config)
    y_val = splits.val["abandono"].to_numpy(dtype=int)
    y_test = splits.test["abandono"].to_numpy(dtype=int)

    selected, candidate_decisions, selection_reason = select_candidate_by_validation_cost(
        candidates, y_val, config,
    )
    selected_decision = candidate_decisions[selected.key]
    chosen_threshold = float(selected_decision["threshold"])
    threshold_reason = str(selected_decision["threshold_reason"])
    thr_meta = dict(selected_decision["threshold_meta"])
    cost_table_val = selected_decision["cost_table"]
    cost_scenarios = evaluate_cost_scenarios(y_val, selected.val_probs, config)

    # Evaluación final única sobre el corte de prueba con el umbral elegido en validación.
    test_pred = (selected.test_probs >= chosen_threshold).astype(int)
    test_metrics = safe_binary_metrics(y_test, test_pred, selected.test_probs)
    baseline_test = info["baseline_test"]
    baseline_val = info["baseline_val"]

    loss_fn = config.rescue_rate * config.churn_loss
    test_cost_total = (test_metrics.tp + test_metrics.fp) * config.contact_cost + test_metrics.fn * loss_fn
    test_cost_no_act = int(np.sum(y_test == 1)) * loss_fn
    baseline_test_cost = (baseline_test.tp + baseline_test.fp) * config.contact_cost + baseline_test.fn * loss_fn
    cost_summary = {
        "moneda": config.currency,
        "costo_contacto": config.contact_cost,
        "perdida_abandono": config.churn_loss,
        "tasa_rescate": config.rescue_rate,
        "perdida_evitable_fn": round(loss_fn, 2),
        "costo_total_test": round(float(test_cost_total), 2),
        "ahorro_vs_no_actuar": round(float(test_cost_no_act - test_cost_total), 2),
        "costo_total_baseline_test": round(float(baseline_test_cost), 2),
        "ahorro_vs_no_actuar_baseline_test": round(float(test_cost_no_act - baseline_test_cost), 2),
        **{k: v for k, v in thr_meta.items() if k != "modo"},
    }

    delta_f1 = test_metrics.f1 - baseline_test.f1
    metrics_dict = {
        **test_metrics.to_dict(),
        "baseline_recencia_45d_f1": round(baseline_test.f1, 4),
        "baseline_recencia_dias": config.baseline_recency_days,
        "delta_f1_vs_baseline": round(float(delta_f1), 4),
    }
    rubric_status = rubric_level(test_metrics.roc_auc, test_metrics.f1, baseline_test.f1)

    # Cada clasificador se evalúa en prueba con su propio umbral seleccionado
    # bajo el mismo costo de negocio y únicamente con el corte de validación.
    comp_rows: list[dict[str, Any]] = [
        {
            "modelo": f"Baseline recencia > {config.baseline_recency_days}d",
            "umbral": f">{config.baseline_recency_days}d",
            "val_roc_auc": baseline_val.roc_auc if baseline_val.roc_auc is None else round(baseline_val.roc_auc, 4),
            "val_f1": round(baseline_val.f1, 4),
            "test_precision": round(baseline_test.precision, 4),
            "test_recall": round(baseline_test.recall, 4),
            "test_f1": round(baseline_test.f1, 4),
            "test_roc_auc": baseline_test.roc_auc if baseline_test.roc_auc is None else round(baseline_test.roc_auc, 4),
            "test_tp": baseline_test.tp,
            "test_fp": baseline_test.fp,
            "test_fn": baseline_test.fn,
            "test_tn": baseline_test.tn,
            "elegido": False,
        }
    ]
    for cand in candidates:
        decision = candidate_decisions[cand.key]
        thr_eval = float(decision["threshold"])
        tm = safe_binary_metrics(y_test, (cand.test_probs >= thr_eval).astype(int), cand.test_probs)
        vm = decision["val_metrics"]
        comp_rows.append({
            "modelo": cand.class_name,
            "umbral": round(thr_eval, 4),
            "val_roc_auc": vm.roc_auc if vm.roc_auc is None else round(vm.roc_auc, 4),
            "val_f1": round(vm.f1, 4),
            "test_precision": round(tm.precision, 4),
            "test_recall": round(tm.recall, 4),
            "test_f1": round(tm.f1, 4),
            "test_roc_auc": tm.roc_auc if tm.roc_auc is None else round(tm.roc_auc, 4),
            "test_tp": tm.tp,
            "test_fp": tm.fp,
            "test_fn": tm.fn,
            "test_tn": tm.tn,
            "elegido": cand.key == selected.key,
        })
    comparison_df = pd.DataFrame(comp_rows)

    features_meta, importance_info = compute_global_importance_and_meta(
        selected, splits.val, seed=config.random_seed
    )

    hi_test_idx = int(np.argmax(selected.test_probs))
    lo_test_idx = int(np.argmin(selected.test_probs))
    test_features = add_segment_feature(splits.test, selected.segmentador)
    sample_row_high = test_features[list(MODEL_FEATURE_NAMES)].iloc[hi_test_idx].to_numpy(dtype=np.float32)
    sample_row_low = test_features[list(MODEL_FEATURE_NAMES)].iloc[lo_test_idx].to_numpy(dtype=np.float32)
    model_path, metrics_path, metrics_payload = export_model_and_metrics(
        selected,
        config.output_dir,
        config=config,
        threshold=chosen_threshold,
        threshold_reason=threshold_reason,
        test_metrics_dict=metrics_dict,
        test_confusion_dict=test_metrics.confusion_dict(),
        cost_summary=cost_summary,
        cost_scenarios=cost_scenarios,
        features_meta=features_meta,
        importance_info=importance_info,
        cutoff_summary=splits.cutoff_summary,
        sample_vector=sample_row_high,
        sample_vector_low=sample_row_low,
        rubric_status=rubric_status,
        selection_reason=selection_reason,
        audit=splits.audit,
        model_comparison=comp_rows,
        operational_cutoff=splits.prod_cutoff,
    )

    # Inferencia operativa en prod_cutoff + lista de riesgo por segmento + casos locales explicados.
    prod_features = add_segment_feature(splits.prod, selected.segmentador)
    X_prod = prod_features[list(MODEL_FEATURE_NAMES)].to_numpy(dtype=np.float32)
    prod_probs = selected.pipeline.predict_proba(X_prod)[:, selected.positive_index]
    risk_df, segment_summaries = build_risk_list_with_segments(
        prod_features, prod_probs, chosen_threshold, features_meta, config
    )

    local_examples: list[dict[str, Any]] = []
    if not splits.prod.empty:
        hi_idx = int(np.argmax(prod_probs))
        lo_idx = int(np.argmin(prod_probs))
        local_examples.append(explain_local_client(prod_features.iloc[hi_idx], float(prod_probs[hi_idx]), chosen_threshold, features_meta))
        if lo_idx != hi_idx:
            local_examples.append(explain_local_client(prod_features.iloc[lo_idx], float(prod_probs[lo_idx]), chosen_threshold, features_meta))

    reports_dir = config.reports_dir
    if reports_dir is None:
        reports_dir = (config.output_dir / "reporte") if run_dir is not None else Path("docs/fase-2/resultados/abandono")
    report_path = write_report_and_csvs(
        reports_dir,
        config=config,
        metrics_payload=metrics_payload,
        candidates=candidates,
        y_test=y_test,
        cost_table_val=cost_table_val,
        comparison_df=comparison_df,
        risk_df=risk_df,
        segment_summaries=segment_summaries,
        local_examples=local_examples,
    )
    print(
        f"[abandono] OK · modelo={selected.class_name} · umbral={chosen_threshold:.2f} · "
        f"AUC={metrics_dict['roc_auc']} · F1={metrics_dict['f1']} (baseline={metrics_dict['baseline_recencia_45d_f1']}) · "
        f"rúbrica={rubric_status}",
        flush=True,
    )
    return {
        "model_path": model_path,
        "metrics_path": metrics_path,
        "report_path": report_path,
        "metrics": metrics_payload,
        "segments": segment_summaries,
        "risk_df": risk_df,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fase2.abandono",
        description="Entrena clasificadores de abandono sin fuga, elige umbral por costo y exporta ONNX.",
    )
    parser.add_argument("--config", required=True, help="YAML standalone o config.efectiva.yaml del pipeline")
    parser.add_argument("--run-dir", help="Ruta de la corrida cuando invoca fase2.pipeline")
    parser.add_argument("--salida", help="Carpeta destino de model.onnx y metrics.json")
    parser.add_argument("--reports-dir", help="Carpeta destino del reporte HTML y CSVs")
    parser.add_argument("--csv-dir", help="Carpeta opcional de CSVs limpios en lugar de PostgreSQL")
    parser.add_argument("--clasificador", help="Override: auto | logistic_regression | decision_tree | random_forest | gradient_boosting")
    parser.add_argument("--umbral", help="Override: auto | flotante en (0, 1)")
    parser.add_argument("--horizonte-dias", type=int, help="Override del horizonte de abandono en días")
    parser.add_argument("--fecha-corte", help="Override de fecha_corte (YYYY-MM-DD)")
    parser.add_argument("--run-id", help="Override de run_id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {
        "salida": args.salida,
        "reports_dir": args.reports_dir,
        "csv_dir": args.csv_dir,
        "clasificador": args.clasificador,
        "umbral": args.umbral,
        "horizonte_dias": args.horizonte_dias,
        "fecha_corte": args.fecha_corte,
        "run_id": args.run_id,
    }
    try:
        config = load_config(args.config, overrides={k: v for k, v in overrides.items() if v is not None})
        result = run(config, run_dir=Path(args.run_dir) if args.run_dir else None)
    except (ConfigError, RuntimeError, ValueError, OSError) as exc:
        print(f"[abandono] ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"[abandono] ONNX: {result['model_path']}")
    print(f"[abandono] Métricas: {result['metrics_path']}")
    print(f"[abandono] Reporte: {result['report_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
