"""Print a deterministic, synthetic-only forecast comparison for issue #33."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fase2.pronostico.config import load_config
from fase2.pronostico.modeling import _history_state, _series_map, compare_models
from fase2.pronostico.sarima import forecast_sarima


def seasonal_panel(weeks: int) -> pd.DataFrame:
    start = date(2023, 1, 2)
    random = np.random.default_rng(33)
    rows = []
    for index in range(weeks):
        value = (
            30.0
            + 8.0 * np.sin(2 * np.pi * index / 12)
            + 2.0 * np.cos(2 * np.pi * index / 4)
            + random.normal(0, 1.5)
        )
        rows.append({
            "producto_id": 900001,
            "sucursal_id": 1,
            "week_start": start + timedelta(weeks=index),
            "week_end": start + timedelta(weeks=index, days=6),
            "units": float(max(0.0, value)),
            "importe_neto": float(max(0.0, value) * 3),
            "demand_eligible": True,
            "observation_status": "venta_observada",
            "inventario_fecha_semana": None,
            "existencias_foto_semana": np.nan,
            "categoria": "Demo",
            "principio_activo": "Activo",
            "tipo_laboratorio": "generico",
            "region": "Region demo",
            "region_norm": "region demo",
        })
    return pd.DataFrame(rows)


def main() -> int:
    panel = seasonal_panel(72)
    config = replace(
        load_config(ROOT / "fase2/pronostico/config.example.yaml"),
        coverage_start=panel.iloc[0]["week_start"],
        coverage_end=panel.iloc[-1]["week_end"],
        cutoff=panel.iloc[-1]["week_end"],
        min_history=8,
        history_window=26,
        folds=2,
        fold_step=4,
        selected_model="auto",
        forest_trees=5,
        forest_depth=3,
        sarima_seasonal_order=(1, 0, 0, 12),
        sarima_candidate_periods=(12,),
        sarima_min_cycles=2,
        sarima_maxiter=60,
        sarima_auto_min_common_n=1,
        sarima_auto_min_common_share=0.5,
    )
    metrics, predictions, folds, chosen, _ = compare_models(panel, config)
    columns = [
        "subconjunto", "modelo", "horizonte", "n", "elegibles", "cobertura",
        "mae", "rmse", "mejora_vs_ingenuo_pct", "tiempo_ajuste_ms_promedio",
    ]
    report = metrics.loc[metrics["subconjunto"].isin([
        "cobertura_propia", "interseccion_comun", "interseccion_seleccion",
    ]), columns]
    print("Serie sintética 900001/1; SARIMA usa temporada de 12 semanas, no anual.")
    print(f"Cortes: {len(folds)} · modelo seleccionado en esta muestra: {chosen}")
    print(report.to_string(index=False, float_format=lambda value: f"{value:.4f}"))
    print("Estados SARIMA:", predictions.loc[predictions["modelo"] == "sarima", "estado_modelo"].value_counts().to_dict())

    annual_panel = seasonal_panel(78)
    annual_config = replace(
        config,
        cutoff=annual_panel.iloc[-1]["week_end"],
        coverage_end=annual_panel.iloc[-1]["week_end"],
        sarima_seasonal_order=(1, 0, 0, 52),
        sarima_candidate_periods=(52,),
        sarima_min_cycles=2,
    )
    annual_series = _series_map(annual_panel)[(900001, 1)]
    annual_state = _history_state(annual_series)
    result = forecast_sarima(annual_state, annual_panel.iloc[-1]["week_start"], annual_config)
    print(f"Caso anual s=52 con 78 semanas: estado={result.status}; motivo={result.reason}; n_ajuste={result.n_training}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
