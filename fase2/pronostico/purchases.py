"""Contrato de compra #17 y cálculo de stock de seguridad demostrativo."""

from __future__ import annotations

from datetime import date, timedelta
from math import ceil, sqrt
import numpy as np
from statistics import NormalDist
from typing import Any

import pandas as pd

from .config import ForecastConfig

CSV_COLUMNS = [
    "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas", "fecha_corte",
    "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
]


def _as_date(value: Any) -> date:
    return value.date() if hasattr(value, "date") else value


def build_purchase_output(
    panel: pd.DataFrame,
    inventory: pd.DataFrame,
    current_forecast: pd.DataFrame,
    backtest_predictions: pd.DataFrame,
    chosen_model: str,
    config: ForecastConfig,
    pooled_sigma: bool = False,
    buffer_demo_semanas: float | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    cutoff = config.cutoff
    if buffer_demo_semanas is not None and buffer_demo_semanas <= 0:
        raise ValueError("El buffer hipotético debe ser positivo")
    inv = inventory.copy() if config.inventory_available_asof_verified else inventory.iloc[0:0].copy()
    inv["fecha"] = pd.to_datetime(inv["fecha"]).dt.date
    inv = inv[inv["fecha"] <= cutoff].sort_values("fecha")
    latest = (inv.groupby(["producto_id", "sucursal_id"], as_index=False).tail(1)
              .set_index(["producto_id", "sucursal_id"]))

    errors = pd.DataFrame()
    if not backtest_predictions.empty:
        errors = backtest_predictions[(backtest_predictions["modelo"] == chosen_model) &
                                      (backtest_predictions["horizonte"] == 1)].copy()
        errors["error"] = errors["real"].astype(float) - errors["pronosticado"].astype(float)
        errors = errors[np.isfinite(errors["error"])]
    sigma_by_series: dict[tuple[int, int], float] = {}
    error_n: dict[tuple[int, int], int] = {}
    sigma_source: dict[tuple[int, int], str] = {}
    pooled_by_product: dict[int, tuple[float, int]] = {}
    if not errors.empty:
        for (product_id, branch_id), group in errors.groupby(["producto_id", "sucursal_id"]):
            count = int(group["error"].notna().sum())
            error_n[(int(product_id), int(branch_id))] = count
            if count >= config.min_sigma_errors:
                sigma_by_series[(int(product_id), int(branch_id))] = float(group["error"].std(ddof=1))
                sigma_source[(int(product_id), int(branch_id))] = "serie"
        if pooled_sigma:
            # Varianza agrupada dentro de sucursales del mismo producto.
            for product_id, group in errors.dropna(subset=["error"]).groupby("producto_id"):
                groups = list(group.groupby("sucursal_id")["error"])
                groups = [(s, e) for s, e in groups if len(e) >= 2]
                degrees = sum(len(e) - 1 for _, e in groups)
                if len(groups) < 2 or degrees < config.min_sigma_errors:
                    continue
                variance = sum(float(((e - e.mean()) ** 2).sum()) for _, e in groups) / degrees
                pooled_by_product[int(product_id)] = (float(np.sqrt(max(0, variance))), degrees)

    z = NormalDist().inv_cdf(config.service_level)
    series_keys = sorted({
        (int(row.producto_id), int(row.sucursal_id))
        for row in current_forecast[["producto_id", "sucursal_id"]].drop_duplicates().itertuples(index=False)
    }) if not current_forecast.empty else []
    forecast_key = {(int(r.producto_id), int(r.sucursal_id), int(r.horizonte)): r for r in current_forecast.itertuples(index=False)}
    output_rows: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []
    for product_id, branch_id in series_keys:
        key = (product_id, branch_id)
        forecasts = [forecast_key.get((product_id, branch_id, h)) for h in range(1, config.horizon + 1)]
        values = [float(row.unidades_pronosticadas) if row is not None and pd.notna(row.unidades_pronosticadas) else None for row in forecasts]
        try:
            stock_row = latest.loc[key]
            stock = int(stock_row["existencias"])
            inventory_date = _as_date(stock_row["fecha"])
        except KeyError:
            stock = None
            inventory_date = None
        sigma = sigma_by_series.get(key)
        source = sigma_source.get(key, "sin_evidencia")
        pooled_degrees = 0
        if sigma is None and product_id in pooled_by_product:
            sigma, pooled_degrees = pooled_by_product[product_id]
            source = "varianza_agrupada_producto"
        stock_safety = int(ceil(z * sigma * sqrt(config.lead_time_weeks))) if sigma is not None and pd.notna(sigma) else None
        safety_source = source if stock_safety is not None else "sin_evidencia"
        if stock_safety is None and buffer_demo_semanas is not None and all(
                value is not None and np.isfinite(value) for value in values):
            stock_safety = int(ceil(sum(values) / config.horizon * buffer_demo_semanas))
            safety_source = "buffer_hipotetico_demostracion"
        missing_reasons: list[str] = []
        if any(value is None for value in values):
            missing_reasons.append("falta al menos un pronóstico del horizonte")
        if stock is None:
            missing_reasons.append("no hay foto de inventario fechada disponible al corte")
        if stock_safety is None:
            missing_reasons.append(f"faltan {config.min_sigma_errors} errores históricos a un paso para estimar sigma")
        total: int | None = None
        if not missing_reasons:
            total = int(ceil(max(0.0, sum(value for value in values if value is not None) + stock_safety - stock)))
        audit_rows.append({
            "producto_id": product_id,
            "sucursal_id": branch_id,
            "fecha_corte": cutoff.isoformat(),
            "modelo_elegido": chosen_model,
            "fecha_inventario_al_corte": inventory_date.isoformat() if inventory_date else "",
            "existencias_al_corte": stock,
            "nivel_servicio_supuesto": config.service_level,
            "plazo_reposicion_semanas_supuesto": config.lead_time_weeks,
            "z": z,
            "sigma_error_una_semana": sigma,
            "fuente_sigma": source,
            "grados_libertad_agrupados": pooled_degrees,
            "fuente_stock_seguridad": safety_source,
            "buffer_demo_semanas": buffer_demo_semanas if safety_source == "buffer_hipotetico_demostracion" else None,
            "n_errores_una_semana": error_n.get(key, 0),
            "stock_seguridad_unidades": stock_safety,
            "cantidad_sugerida_total_4_semanas": total,
            "estado": "calculada" if total is not None else "incompleta",
            "motivo": "; ".join(missing_reasons),
        })
        for horizon, (row, value) in enumerate(zip(forecasts, values), start=1):
            target_week = row.semana_inicio if row is not None else (cutoff + timedelta(days=1 + 7 * (horizon - 1))).isoformat()
            output_rows.append({
                "producto_id": product_id,
                "sucursal_id": branch_id,
                "semana_inicio": target_week,
                "unidades_pronosticadas": value,
                "fecha_corte": cutoff.isoformat(),
                "existencias_al_corte": stock,
                "stock_seguridad_unidades": stock_safety,
                "cantidad_sugerida_total_4_semanas": total,
            })
    purchases = pd.DataFrame(output_rows, columns=CSV_COLUMNS)
    for column in ("existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas"):
        purchases[column] = pd.to_numeric(purchases[column], errors="coerce").astype("Int64")
    audit = pd.DataFrame(audit_rows)
    return purchases, audit
