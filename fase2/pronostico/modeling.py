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


def series_scope_at_cutoff(
    panel: pd.DataFrame, cutoff: date, config: ForecastConfig,
) -> tuple[set[tuple[int, int]], dict[str, int]]:
    """Return series with sales or verified inventory evidence available by cutoff."""
    all_keys = set(_series_map(panel))
    first_seen: dict[tuple[int, int], date] = {}

    for row in panel.itertuples(index=False):
        key = (int(row.producto_id), int(row.sucursal_id))
        evidence_dates: list[date] = []
        if pd.notna(row.units):
            evidence_dates.append(_date(row.week_start))
        if (config.inventory_available_asof_verified and
                pd.notna(row.inventario_fecha_semana)):
            evidence_dates.append(_date(row.inventario_fecha_semana))
        if evidence_dates:
            earliest = min(evidence_dates)
            if key not in first_seen or earliest < first_seen[key]:
                first_seen[key] = earliest

    eligible = {key for key, first in first_seen.items() if first <= cutoff}
    scope = {
        "series_en_panel_retrospectivo": len(all_keys),
        "series_elegibles_al_corte": len(eligible),
        "series_primera_aparicion_posterior": sum(first > cutoff for first in first_seen.values()),
        "series_sin_evidencia_temporal_verificada": len(all_keys - set(first_seen)),
    }
    return eligible, scope


def _history_state(series: pd.DataFrame) -> dict[str, Any]:
    valid: dict[date, float] = {}
    inventory: list[tuple[date, float]] = []
    for row in series.itertuples(index=False):
        week = _date(row.week_start)
        if bool(row.demand_eligible) and pd.notna(row.units):
            valid[week] = float(row.units)
        if pd.notna(row.inventario_fecha_semana) and pd.notna(row.existencias_foto_semana):
            inventory.append((_date(row.inventario_fecha_semana), float(row.existencias_foto_semana)))
    inventory.sort()
    return {
        "valid": valid,
        "valid_weeks": sorted(valid),
        "inventory": inventory,
        "inventory_dates": [row[0] for row in inventory],
        "metadata": series.iloc[0],
    }


def _feature_from_state(
    state: dict[str, Any], origin_week: date, target_week: date, horizon: int, config: ForecastConfig,
) -> dict[str, Any] | None:
    valid: dict[date, float] = state["valid"]
    valid_weeks: list[date] = state["valid_weeks"]
    lower = origin_week - timedelta(weeks=config.history_window - 1)
    start_position = bisect_left(valid_weeks, lower)
    end_position = bisect_right(valid_weeks, origin_week)
    if end_position - start_position < config.min_history:
        return None
    recent4 = [valid[origin_week - timedelta(weeks=i)] for i in range(4)
               if origin_week - timedelta(weeks=i) in valid]
    recent8 = [valid[origin_week - timedelta(weeks=i)] for i in range(8)
               if origin_week - timedelta(weeks=i) in valid]
    last_week = valid_weeks[end_position - 1]
    cutoff_day = origin_week + timedelta(days=6)
    stock = np.nan
    inventory_age = np.nan
    stockout = np.nan
    inventory_dates: list[date] = state["inventory_dates"]
    if config.inventory_available_asof_verified and inventory_dates:
        position = bisect_right(inventory_dates, cutoff_day) - 1
        if position >= 0:
            inventory_date, stock_value = state["inventory"][position]
            stock = float(stock_value)
            inventory_age = (cutoff_day - inventory_date).days
            stockout = float(stock == 0)
    week_number = int(pd.Timestamp(target_week).isocalendar().week)
    meta = state["metadata"]
    return {
        "lag_1": valid.get(origin_week, np.nan),
        "lag_2": valid.get(origin_week - timedelta(weeks=1), np.nan),
        "lag_4": valid.get(origin_week - timedelta(weeks=3), np.nan),
        "media_4": float(np.mean(recent4)) if recent4 else np.nan,
        "media_8": float(np.mean(recent8)) if recent8 else np.nan,
        "n_obs_4": len(recent4),
        "n_obs_8": len(recent8),
        "semanas_desde_ultima_venta": int((origin_week - last_week).days // 7),
        "existencias_al_origen": stock,
        "antiguedad_inventario_dias": inventory_age,
        "foto_cero_stock_al_origen": stockout,
        "horizonte": int(horizon),
        "semana_objetivo_sin": math.sin(2 * math.pi * week_number / 52.1775),
        "semana_objetivo_cos": math.cos(2 * math.pi * week_number / 52.1775),
        "producto_id": str(int(meta["producto_id"])),
        "sucursal_id": str(int(meta["sucursal_id"])),
        "categoria": str(meta.get("categoria") or "desconocida"),
        "principio_activo": str(meta.get("principio_activo") or "desconocido"),
        "tipo_laboratorio": str(meta.get("tipo_laboratorio") or "desconocido"),
        "region": str(meta.get("region") or "desconocida"),
    }


def feature_row(
    panel: pd.DataFrame,
    series: pd.DataFrame,
    origin_week: date,
    target_week: date,
    horizon: int,
    config: ForecastConfig,
) -> dict[str, Any] | None:
    """Construye variables con observaciones no posteriores al corte/origen."""
    return _feature_from_state(_history_state(series), origin_week, target_week, horizon, config)


def baseline_value(series: pd.DataFrame, origin_week: date, config: ForecastConfig) -> float | None:
    return _baseline_from_state(_history_state(series), origin_week, config)


def _baseline_from_state(state: dict[str, Any], origin_week: date, config: ForecastConfig) -> float | None:
    start = bisect_left(state["valid_weeks"], origin_week - timedelta(weeks=config.history_window - 1))
    end = bisect_right(state["valid_weeks"], origin_week)
    recent_weeks = state["valid_weeks"][max(start, end - 4):end]
    if len(recent_weeks) < 4:
        return None
    return float(np.mean([state["valid"][week] for week in recent_weeks]))


def _preprocessor() -> ColumnTransformer:
    numeric = Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scale", StandardScaler()),
    ])
    categorical = Pipeline([
        ("impute", SimpleImputer(strategy="most_frequent")),
        ("encode", OneHotEncoder(handle_unknown="ignore")),
    ])
    return ColumnTransformer([
        ("numeric", numeric, NUMERIC),
        ("categorical", categorical, CATEGORICAL),
    ])


def make_estimator(model_name: str, config: ForecastConfig) -> Pipeline:
    if model_name == "ridge":
        estimator = Ridge(alpha=config.ridge_alpha)
    elif model_name == "bosque_aleatorio":
        estimator = RandomForestRegressor(
            n_estimators=config.forest_trees,
            max_depth=config.forest_depth,
            min_samples_leaf=2,
            random_state=config.forest_seed,
            n_jobs=1,
        )
    else:
        raise ValueError(f"Modelo de regresión no reconocido: {model_name}")
    return Pipeline([("preparar", _preprocessor()), ("modelo", estimator)])


def training_rows(
    panel: pd.DataFrame,
    cutoff: date,
    horizon: int,
    config: ForecastConfig,
) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Crea ejemplos cuyo objetivo terminó no después del corte de evaluación."""
    maps = _series_map(panel)
    origin_limit = cutoff - timedelta(days=6 + 7 * horizon)
    possible_origins = sorted({_date(v) for v in panel["week_start"].unique() if _date(v) <= origin_limit})
    x_rows: list[dict[str, Any]] = []
    y_values: list[float] = []
    meta_rows: list[dict[str, Any]] = []
    for key, series in maps.items():
        state = _history_state(series)
        target_by_week = {row.week_start: row for row in series.itertuples(index=False)}
        for origin in possible_origins:
            target_week = origin + timedelta(weeks=horizon)
            target = target_by_week.get(target_week)
            if target is None or not bool(target.demand_eligible) or pd.isna(target.units):
                continue
            features = _feature_from_state(state, origin, target_week, horizon, config)
            if features is None:
                continue
            x_rows.append(features)
            y_values.append(float(target.units))
            meta_rows.append({
                "origen_semana": origin,
                "semana_objetivo": target_week,
                "producto_id": key[0],
                "sucursal_id": key[1],
            })
    return pd.DataFrame(x_rows, columns=NUMERIC + CATEGORICAL), pd.Series(y_values, dtype=float), pd.DataFrame(meta_rows)


def _folds(panel: pd.DataFrame, config: ForecastConfig, evaluation_end: date) -> list[date]:
    starts = sorted({_date(value) for value in panel["week_start"].unique()})
    if not starts:
        return []
    last = evaluation_end - timedelta(days=6 + 7 * config.horizon)
    last -= timedelta(days=last.weekday())
    first = starts[0] + timedelta(weeks=config.min_history + 4)
    candidates = [w for w in starts if first <= w <= last]
    spaced = candidates[::config.fold_step]
    return spaced[-config.folds:]


def _metric(model: str, scope: str, horizon: int, records: pd.DataFrame, eligible: int) -> dict[str, Any]:
    if records.empty:
        return {"modelo": model, "subconjunto": scope, "horizonte": horizon, "n": 0,
                "elegibles": int(eligible), "cobertura": 0.0, "mae": np.nan, "rmse": np.nan}
    error = records["real"].astype(float) - records["pronosticado"].astype(float)
    return {
        "modelo": model,
        "subconjunto": scope,
        "horizonte": horizon,
        "n": int(len(records)),
        "elegibles": int(eligible),
        "cobertura": float(len(records) / eligible) if eligible else 0.0,
        "mae": float(error.abs().mean()),
        "rmse": float(np.sqrt((error ** 2).mean())),
    }


def compare_models(
    panel: pd.DataFrame, config: ForecastConfig,
) -> tuple[pd.DataFrame, pd.DataFrame, list[date], str, pd.DataFrame]:
    evaluation_end = min(config.coverage_end, config.cutoff)
    folds = _folds(panel, config, evaluation_end)
    training_cache = {h: training_rows(panel, evaluation_end, h, config) for h in range(1, config.horizon + 1)}
    all_predictions: list[dict[str, Any]] = []
    target_counts: dict[int, int] = {h: 0 for h in range(1, config.horizon + 1)}
    maps = _series_map(panel)
    states = {key: _history_state(series) for key, series in maps.items()}
    scope_rows: list[dict[str, int | str]] = []
    for cutoff_week in folds:
        cutoff = cutoff_week + timedelta(days=6)
        eligible_keys, scope = series_scope_at_cutoff(panel, cutoff, config)
        scope_rows.append({"corte": cutoff.isoformat(), **scope})
        for horizon in range(1, config.horizon + 1):
            target_week = cutoff_week + timedelta(weeks=horizon)
            targets = panel[(panel["week_start"] == target_week) & panel["demand_eligible"].astype(bool)]
            targets = targets.loc[
                [(int(row.producto_id), int(row.sucursal_id)) in eligible_keys
                 for row in targets.itertuples(index=False)]
            ]
            target_counts[horizon] += int(len(targets))
            all_x, all_y, all_meta = training_cache[horizon]
            train_mask = all_meta["semana_objetivo"].map(lambda d: d + timedelta(days=6) <= cutoff) if not all_meta.empty else pd.Series(dtype=bool)
            x_train = all_x.loc[train_mask.to_numpy()].reset_index(drop=True)
            y_train = all_y.loc[train_mask.to_numpy()].reset_index(drop=True)
            fitted: dict[str, Pipeline] = {}
            for model_name in ("ridge", "bosque_aleatorio"):
                if len(x_train) >= 12:
                    estimator = make_estimator(model_name, config)
                    estimator.fit(x_train, y_train)
                    fitted[model_name] = estimator

            for target in targets.itertuples(index=False):
                key = (int(target.producto_id), int(target.sucursal_id))
                series = maps[key]
                state = states[key]
                base = _baseline_from_state(state, cutoff_week, config)
                features = _feature_from_state(state, cutoff_week, target_week, horizon, config)
                if base is not None:
                    all_predictions.append({
                        "corte": cutoff.isoformat(), "producto_id": key[0], "sucursal_id": key[1],
                        "horizonte": horizon, "semana_inicio": target_week.isoformat(),
                        "modelo": "ingenuo", "real": float(target.units),
                        "pronosticado": max(0.0, float(base)), "n_entrenamiento": 0,
                    })
                if features is None:
                    continue
                x_test = pd.DataFrame([features], columns=NUMERIC + CATEGORICAL)
                for model_name, estimator in fitted.items():
                    estimate = max(0.0, float(estimator.predict(x_test)[0]))
                    all_predictions.append({
                        "corte": cutoff.isoformat(), "producto_id": key[0], "sucursal_id": key[1],
                        "horizonte": horizon, "semana_inicio": target_week.isoformat(),
                        "modelo": model_name, "real": float(target.units),
                        "pronosticado": estimate, "n_entrenamiento": int(len(x_train)),
                    })

    predictions = pd.DataFrame(all_predictions)
    metrics: list[dict[str, Any]] = []
    for model_name in MODEL_NAMES:
        model_predictions = predictions[predictions["modelo"] == model_name] if not predictions.empty else pd.DataFrame()
        for h in range(1, config.horizon + 1):
            records = model_predictions[model_predictions["horizonte"] == h] if not model_predictions.empty else pd.DataFrame()
            metrics.append(_metric(model_name, "cobertura_propia", h, records, target_counts[h]))
        metrics.append(_metric(model_name, "cobertura_propia", 0, model_predictions, sum(target_counts.values())))

    if predictions.empty:
        common = predictions
    else:
        key_cols = ["corte", "producto_id", "sucursal_id", "horizonte", "semana_inicio"]
        counts = predictions.groupby(key_cols)["modelo"].nunique()
        common_keys = counts[counts == len(MODEL_NAMES)].reset_index()[key_cols]
        common = predictions.merge(common_keys, on=key_cols, how="inner", validate="many_to_one")
    common_count = (int(common[key_cols_for_common()].drop_duplicates().shape[0]) if not common.empty else 0)
    common_h_counts = {
        h: int(common[common["horizonte"] == h][key_cols_for_common()].drop_duplicates().shape[0]) if not common.empty else 0
        for h in range(1, config.horizon + 1)
    }
    for model_name in MODEL_NAMES:
        own = common[common["modelo"] == model_name] if not common.empty else pd.DataFrame()
        for h in range(1, config.horizon + 1):
            records = own[own["horizonte"] == h] if not own.empty else pd.DataFrame()
            metrics.append(_metric(model_name, "interseccion_comun", h, records, common_h_counts[h]))
        metrics.append(_metric(model_name, "interseccion_comun", 0, own, common_count))

    metric_frame = pd.DataFrame(metrics)
    metric_frame["mejora_vs_ingenuo_pct"] = np.nan
    for horizon in range(0, config.horizon + 1):
        base = metric_frame[(metric_frame["modelo"] == "ingenuo") &
                            (metric_frame["subconjunto"] == "interseccion_comun") &
                            (metric_frame["horizonte"] == horizon)]
        if base.empty or pd.isna(base.iloc[0]["mae"]) or float(base.iloc[0]["mae"]) <= 0:
            continue
        baseline_mae = float(base.iloc[0]["mae"])
        mask = (metric_frame["subconjunto"] == "interseccion_comun") & (metric_frame["horizonte"] == horizon)
        metric_frame.loc[mask, "mejora_vs_ingenuo_pct"] = (
            baseline_mae - metric_frame.loc[mask, "mae"]
        ) / baseline_mae * 100
    metric_frame["cumple_meta_15pct"] = metric_frame["mejora_vs_ingenuo_pct"] >= 15.0

    chosen = config.selected_model
    if chosen == "auto":
        common_global = metric_frame[(metric_frame["subconjunto"] == "interseccion_comun") &
                                     (metric_frame["horizonte"] == 0)].dropna(subset=["mae"])
        chosen = str(common_global.sort_values(["mae", "modelo"]).iloc[0]["modelo"]) if not common_global.empty else "ingenuo"
    return metric_frame, predictions, folds, chosen, pd.DataFrame(scope_rows)


def key_cols_for_common() -> list[str]:
    return ["corte", "producto_id", "sucursal_id", "horizonte", "semana_inicio"]


def forecast_current(panel: pd.DataFrame, config: ForecastConfig, model_name: str) -> pd.DataFrame:
    cutoff_week = config.cutoff - timedelta(days=config.cutoff.weekday())
    eligible_keys, _ = series_scope_at_cutoff(panel, config.cutoff, config)
    all_maps = _series_map(panel)
    maps = {key: series for key, series in all_maps.items() if key in eligible_keys}
    states = {key: _history_state(series) for key, series in maps.items()}
    results: list[dict[str, Any]] = []
    for horizon in range(1, config.horizon + 1):
        target_week = cutoff_week + timedelta(weeks=horizon)
        train_x = pd.DataFrame(columns=NUMERIC + CATEGORICAL)
        train_y = pd.Series(dtype=float)
        if model_name in {"ridge", "bosque_aleatorio"}:
            train_cutoff = min(config.cutoff, config.coverage_end)
            train_x, train_y, _ = training_rows(panel, train_cutoff, horizon, config)
        estimator = None
        if model_name in {"ridge", "bosque_aleatorio"} and len(train_x) >= 12:
            estimator = make_estimator(model_name, config)
            estimator.fit(train_x, train_y)
        for key, series in maps.items():
            state = states[key]
            features = _feature_from_state(state, cutoff_week, target_week, horizon, config)
            chosen = model_name
            prediction: float | None = None
            reason = ""
            if model_name == "ingenuo":
                prediction = _baseline_from_state(state, cutoff_week, config)
                if prediction is None:
                    reason = "menos de cuatro semanas válidas para la referencia"
            elif features is None or estimator is None:
                if config.baseline_fallback:
                    prediction = _baseline_from_state(state, cutoff_week, config)
                    if prediction is not None:
                        chosen = "ingenuo_respaldo"
                        reason = "respaldo ingenuo por historia o entrenamiento insuficiente"
                    else:
                        reason = "historia o entrenamiento insuficiente y no hay referencia disponible"
                else:
                    reason = "historia o entrenamiento insuficiente para el modelo elegido"
            else:
                prediction = max(0.0, float(estimator.predict(pd.DataFrame([features], columns=NUMERIC + CATEGORICAL))[0]))
            results.append({
                "producto_id": key[0], "sucursal_id": key[1], "semana_inicio": target_week.isoformat(),
                "horizonte": horizon, "unidades_pronosticadas": prediction,
                "modelo_usado": chosen if prediction is not None else "",
                "estado": "pronosticado" if prediction is not None else "sin_pronostico",
                "motivo": reason,
            })
    return pd.DataFrame(results, columns=[
        "producto_id", "sucursal_id", "semana_inicio", "horizonte", "unidades_pronosticadas",
        "modelo_usado", "estado", "motivo",
    ])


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
