"""Backtest temporal rodante y pronóstico directo por horizonte."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta
import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.ensemble import RandomForestRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .config import ForecastConfig
from .data import build_context_index

NUMERIC = [
    "lag_1", "lag_2", "lag_4", "media_4", "media_8", "n_obs_4", "n_obs_8",
    "semanas_desde_ultima_venta", "existencias_al_origen", "antiguedad_inventario_dias",
    "foto_cero_stock_al_origen", "horizonte", "semana_objetivo_sin", "semana_objetivo_cos",
]
CATEGORICAL = ["producto_id", "sucursal_id", "categoria", "principio_activo", "tipo_laboratorio", "region"]
MODEL_NAMES = ("ingenuo", "ridge", "bosque_aleatorio")


def _date(value: Any) -> date:
    return value.date() if hasattr(value, "date") else value


def _series_map(panel: pd.DataFrame) -> dict[tuple[int, int], pd.DataFrame]:
    return {
        (int(product), int(branch)): group.sort_values("week_start").reset_index(drop=True)
        for (product, branch), group in panel.groupby(["producto_id", "sucursal_id"], sort=True)
    }


def break_table(panel: pd.DataFrame, tables: dict[str, pd.DataFrame], config: ForecastConfig) -> pd.DataFrame:
    alerts: list[dict[str, Any]] = []
    context_index = build_context_index(panel, tables)
    for (product_id, branch_id), series in _series_map(panel).items():
        valid = {
            _date(row.week_start): float(row.units)
            for row in series.itertuples(index=False)
            if bool(row.demand_eligible) and pd.notna(row.units)
        }
        valid_net = {
            _date(row.week_start): float(row.importe_neto)
            for row in series.itertuples(index=False)
            if bool(row.demand_eligible) and pd.notna(row.importe_neto)
        }
        for row in series.itertuples(index=False):
            if not bool(row.demand_eligible) or pd.isna(row.units):
                continue
            previous = [valid[row.week_start - timedelta(weeks=offset)]
                        for offset in range(1, config.break_window + 1)
                        if row.week_start - timedelta(weeks=offset) in valid]
            previous_net = [valid_net[row.week_start - timedelta(weeks=offset)]
                            for offset in range(1, config.break_window + 1)
                            if row.week_start - timedelta(weeks=offset) in valid_net]
            if len(previous) < config.break_min_history:
                continue
            reference = float(np.median(previous))
            observed = float(row.units)
            delta = observed - reference
            pct = delta / reference if reference > 0 else np.nan
            if abs(delta) < config.break_min_units:
                continue
            if reference > 0 and abs(delta) / reference < config.break_relative:
                continue
            if reference == 0 and observed < config.break_min_units:
                continue
            evidence = context_index.get((product_id, branch_id, row.week_start), [])
            tables_used = sorted({item.split("#", 1)[0].split(":", 1)[0] for item in evidence})
            cause = ("Hipótesis retrospectiva: coinciden " + ", ".join(tables_used) + "; la coincidencia no prueba causalidad.") if len(tables_used) >= 2 else "Causa no confirmada: no hay evidencia aplicable de dos tablas independientes."
            alerts.append({
                "producto_id": product_id,
                "sucursal_id": branch_id,
                "semana_inicio": row.week_start.isoformat(),
                "unidades_observadas": observed,
                "referencia_unidades": reference,
                "delta_unidades": delta,
                "delta_pct": pct,
                "direccion": "subida" if delta > 0 else "caida",
                "estado_observacion": row.observation_status,
                "importe_neto_observado": float(row.importe_neto) if pd.notna(row.importe_neto) else np.nan,
                "importe_neto_referencia": float(np.median(previous_net)) if previous_net else np.nan,
                "delta_importe_neto": (float(row.importe_neto) - float(np.median(previous_net))) if pd.notna(row.importe_neto) and previous_net else np.nan,
                "evidencia_tablas": ";".join(tables_used),
                "evidencia": " | ".join(evidence),
                "explicacion_tentativa": cause,
            })
    return pd.DataFrame(alerts, columns=[
        "producto_id", "sucursal_id", "semana_inicio", "unidades_observadas", "referencia_unidades",
        "delta_unidades", "delta_pct", "direccion", "estado_observacion", "importe_neto_observado",
        "importe_neto_referencia", "delta_importe_neto", "evidencia_tablas", "evidencia", "explicacion_tentativa",
    ])
