"""CLI independiente para fase2/reglas, compatible con fase2.pipeline (#18/#22)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .config import ConfigError, RulesConfig, load_config
from .data import prepare_baskets, read_tables
from .evaluation import build_merchandising_proposals, evaluate_top_k, summarize_rules
from .export import export_rules_and_metrics
from .mining import compute_bestsellers_baseline, mine_association_rules
from .report import write_reports


def run(config: RulesConfig) -> dict[str, Any]:
    print(
        f"[reglas] origen={config.source_mode} corte={config.cutoff.isoformat()} "
        f"algoritmo={config.algorithm} min_support={config.min_support} min_conf={config.min_confidence}",
        flush=True,
    )
    tables = read_tables(config)
    prepared = prepare_baskets(tables, config)
    baseline = compute_bestsellers_baseline(prepared.train_lines, prepared.catalog)
    rules = mine_association_rules(prepared.train_baskets, prepared.catalog, config)
    eval_metrics = evaluate_top_k(prepared.test_baskets, rules, baseline, top_k=config.top_k)
    summary_rules = summarize_rules(rules)
    proposals = build_merchandising_proposals(rules, prepared.catalog, max_proposals=3)

    reglas_path, metrics_path, reglas_payload, metrics_payload = export_rules_and_metrics(
        config.output_dir,
        config=config,
        rules=rules,
        audit=prepared.audit,
        eval_metrics=eval_metrics,
        summary_rules=summary_rules,
        proposals=proposals,
        baseline_ranking=baseline,
    )

    report_md: Path | None = None
    report_html: Path | None = None
    if config.reports_dir is not None:
        report_md, report_html = write_reports(
            config.reports_dir,
            config=config,
            reglas_payload=reglas_payload,
            metrics_payload=metrics_payload,
            min_observed=prepared.min_observed_date.isoformat() if prepared.min_observed_date else None,
            max_observed=prepared.max_observed_date.isoformat() if prepared.max_observed_date else None,
        )

    print(
        f"[reglas] OK · canastas_train={prepared.audit['canastas_train']} · "
        f"reglas={summary_rules['total_reglas_exportadas']} · Q={eval_metrics['total_consultas_evaluadas']} · "
        f"acierto@5={eval_metrics['acierto_reglas']:.4f} (cubiertas={eval_metrics['acierto_top_5_sobre_cubiertas']:.4f}, "
        f"baseline={eval_metrics['acierto_baseline_mas_vendidos']:.4f})",
        flush=True,
    )
    return {
        "reglas_path": reglas_path,
        "metrics_path": metrics_path,
        "report_md": report_md,
        "report_html": report_html,
        "reglas": reglas_payload,
        "metrics": metrics_payload,
        "proposals": proposals,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m fase2.reglas",
        description="Construye canastas por producto_id, mina reglas con FP-Growth y evalúa acierto@5 vs más vendidos.",
    )
    parser.add_argument("--config", required=True, help="YAML standalone o config.efectiva.yaml del pipeline")
    parser.add_argument("--run-dir", help="Carpeta de corrida al invocar desde fase2.pipeline")
    parser.add_argument("--salida", help="Carpeta destino de reglas.json y metrics.json")
    parser.add_argument("--reports-dir", help="Carpeta destino de reglas_reporte.md y reglas_reporte.html")
    parser.add_argument("--csv-dir", help="Carpeta opcional de CSVs limpios en lugar de PostgreSQL")
    parser.add_argument("--sql-dump", help="Dump SQL opcional (p. ej. db/farmacia/paquete/02_datos_ejemplo.sql)")
    parser.add_argument("--fecha-corte", help="Override de fecha_corte (YYYY-MM-DD)")
    parser.add_argument("--run-id", help="Override de run_id")
    parser.add_argument("--min-support", type=float, help="Soporte mínimo en (0, 1]")
    parser.add_argument("--min-confidence", type=float, help="Confianza mínima en (0, 1]")
    parser.add_argument("--min-lift", type=float, help="Piso de lift (>= 1.0; filtro estricto > piso)")
    parser.add_argument("--max-len", type=int, help="Longitud máxima de itemsets frecuentes")
    parser.add_argument("--semanas-evaluacion", type=int, help="Semanas posteriores al corte para evaluación")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    overrides = {
        "run_dir": args.run_dir,
        "salida": args.salida,
        "reports_dir": args.reports_dir,
        "csv_dir": args.csv_dir,
        "sql_dump": args.sql_dump,
        "fecha_corte": args.fecha_corte,
        "run_id": args.run_id,
        "min_support": args.min_support,
        "min_confidence": args.min_confidence,
        "min_lift": args.min_lift,
        "max_len": args.max_len,
        "semanas_evaluacion": args.semanas_evaluacion,
    }
    try:
        config = load_config(args.config, overrides={k: v for k, v in overrides.items() if v is not None})
        result = run(config)
    except (ConfigError, RuntimeError, ValueError, OSError) as exc:
        print(f"[reglas] ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"[reglas] Reglas JSON: {result['reglas_path']}")
    print(f"[reglas] Métricas JSON: {result['metrics_path']}")
    if result["report_md"] is not None:
        print(f"[reglas] Reporte MD: {result['report_md']}")
        print(f"[reglas] Reporte HTML: {result['report_html']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
