"""Evaluate weekly seasonal periods on a local panel using only pre-cutoff rows."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fase2.pronostico.config import ConfigError, load_config
from fase2.pronostico.modeling import _history_state, _series_map
from fase2.pronostico.sarima import evaluate_seasonal_candidates


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", required=True, type=Path, help="panel_semanal.csv local, no se modifica")
    parser.add_argument("--cutoff", required=True, type=date.fromisoformat, help="corte dominical YYYY-MM-DD")
    parser.add_argument("--config", type=Path, default=ROOT / "fase2/pronostico/config.example.yaml")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cutoff.weekday() != 6:
        raise ConfigError("--cutoff debe ser domingo")
    if not args.panel.is_file():
        raise ConfigError("No existe el panel local indicado")

    panel = pd.read_csv(args.panel)
    required = {"producto_id", "sucursal_id", "week_start", "week_end", "units", "demand_eligible"}
    if missing := required.difference(panel.columns):
        raise ConfigError(f"El panel carece de columnas: {', '.join(sorted(missing))}")
    panel["week_start"] = pd.to_datetime(panel["week_start"], errors="coerce")
    panel["week_end"] = pd.to_datetime(panel["week_end"], errors="coerce")
    panel["units"] = pd.to_numeric(panel["units"], errors="coerce")
    panel["demand_eligible"] = panel["demand_eligible"].astype(str).str.lower().isin({"true", "1", "yes"})
    panel = panel.loc[panel["week_end"].dt.date <= args.cutoff].copy()
    config = replace(load_config(args.config), cutoff=args.cutoff)
    origin = args.cutoff - timedelta(days=args.cutoff.weekday())

    aggregate: dict[int, dict[str, float]] = defaultdict(lambda: {
        "series": 0, "pairs": 0, "seasonal_abs_error": 0.0, "baseline_abs_error": 0.0,
    })
    selected_counts: Counter[int] = Counter()
    skipped_at_origin = 0
    for series in _series_map(panel).values():
        state = _history_state(series)
        valid = state["valid"]
        if origin not in valid:
            skipped_at_origin += 1
            continue
        contiguous = []
        week = origin
        while week in valid:
            contiguous.append(float(valid[week]))
            week -= timedelta(weeks=1)
        contiguous.reverse()
        selected, assessments = evaluate_seasonal_candidates(contiguous, config)
        if selected is not None:
            selected_counts[selected] += 1
        for item in assessments:
            if item.folds_scored != config.sarima_candidate_validation_folds or item.seasonal_mae is None or item.baseline_mae is None:
                continue
            row = aggregate[item.period]
            row["series"] += 1
            row["pairs"] += item.forecast_pairs
            row["seasonal_abs_error"] += item.seasonal_mae * item.forecast_pairs
            row["baseline_abs_error"] += item.baseline_mae * item.forecast_pairs

    print(f"Panel filtrado a week_end <= {args.cutoff.isoformat()}; origen interno {origin.isoformat()}.")
    print(f"Series con origen no elegible: {skipped_at_origin}; periodos seleccionados por serie: {dict(sorted(selected_counts.items())) or 'ninguno'}.")
    print("s | series evaluables | pares | MAE seasonal-naive | MAE media-4 | mejora % | decisión")
    for period in config.sarima_candidate_periods:
        row = aggregate[period]
        pairs = int(row["pairs"])
        if not pairs:
            print(f"{period} | 0 | 0 | n/d | n/d | n/d | historia insuficiente")
            continue
        seasonal_mae = row["seasonal_abs_error"] / pairs
        baseline_mae = row["baseline_abs_error"] / pairs
        improvement = (baseline_mae - seasonal_mae) / baseline_mae * 100 if baseline_mae > 0 else float("nan")
        supported = selected_counts.get(period, 0)
        print(
            f"{period} | {int(row['series'])} | {pairs} | {seasonal_mae:.4f} | "
            f"{baseline_mae:.4f} | {improvement:.2f} | seleccionada en {supported} serie(s)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
