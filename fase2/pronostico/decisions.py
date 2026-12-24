"""Decisiones acotadas de precio/promoción derivadas de agregados observados."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

_INVALID_ACTIVE_MARKERS = frozenset({
    "", "no aplica", "no-aplica", "n/a", "n.a.", "na", "desconocido", "desconocida",
    "unknown", "sin dato", "sin especificar", "null", "none",
})


def _row(decision_id: str, tipo: str, accion: str, evidencia: str, limite: str) -> dict[str, Any]:
    return {"decision_id": decision_id, "tipo": tipo, "accion": accion, "evidencia": evidencia, "limite": limite}


def _normalize_active(value: Any) -> str | None:
    if pd.isna(value):
        return None
    normalized = " ".join(str(value).strip().casefold().split())
    return None if normalized in _INVALID_ACTIVE_MARKERS else normalized


def build_decisions(panel: pd.DataFrame, promotions: pd.DataFrame, cutoff: Any,
                    forecast: pd.DataFrame | None = None, model_name: str | None = None) -> pd.DataFrame:
    cut = cutoff.date() if hasattr(cutoff, "date") else cutoff
    last_start = cut - timedelta(days=cut.weekday())
    recent_start = last_start - timedelta(weeks=11)
    available = panel.copy()
    available["_decision_week_end"] = available["week_start"].map(lambda start: start + timedelta(days=6))
    complete = available["_decision_week_end"] <= cut
    if "week_complete" in available:
        complete &= available["week_complete"].fillna(False).astype(bool)
    available = available[complete]
    recent = available[(available["week_start"] >= recent_start) &
                       (available["week_start"] <= last_start) &
                       available["demand_eligible"].astype(bool)].copy()
    rows: list[dict[str, Any]] = []
    targets: dict[str, set[tuple[int, int]]] = {}

    def target(product_ids, branch=None):
        return {(int(r.producto_id), int(r.sucursal_id))
                for r in available[available["producto_id"].isin(product_ids)].itertuples()
                if branch is None or int(r.sucursal_id) == branch}

    if not recent.empty:
        products = recent.groupby(["producto_id", "nombre"], as_index=False).agg(
            unidades=("units", "sum"), semanas=("units", "count"),
            precio_observado_medio=("precio_unitario_medio", "mean"),
            descuento_observado_medio_pct=("descuento_pct_medio", "mean"),
            importe_neto=("importe_neto", "sum"),
        ).sort_values(["unidades", "producto_id"], ascending=[False, True])
        top = products.iloc[0]
        targets["precio-01"] = target([int(top["producto_id"])])
        rows.append(_row(
            "precio-01", "precio",
            f"Mantener el precio observado de {top['nombre']} (producto {int(top['producto_id'])}) y evitar una rebaja general; si se prueba descuento, limitarlo a un grupo de sucursales y comparar unidades y neto.",
            f"En la ventana de 12 semanas completa al corte {cut}, sumó {float(top['unidades']):.0f} unidades y {float(top['importe_neto']):.2f} de importe neto sobre {int(top['semanas'])} observaciones producto-sucursal-semana; descuento medio observado {float(top['descuento_observado_medio_pct']):.2f}%.",
            "La moneda debe confirmarse con Diego; precio y costo no tienen vigencia histórica, el neto no es margen y la asociación descriptiva no estima elasticidad.",
        ))

    promo_decision: dict[str, Any] | None = None
    product_lookup = available.drop_duplicates("producto_id").set_index("producto_id")
    completed_promotions = promotions.copy()
    if not completed_promotions.empty:
        completed_promotions["fecha_inicio"] = pd.to_datetime(completed_promotions["fecha_inicio"]).dt.date
        completed_promotions["fecha_fin"] = pd.to_datetime(completed_promotions["fecha_fin"]).dt.date
        completed_promotions = completed_promotions[
            completed_promotions["fecha_fin"].notna() & (completed_promotions["fecha_fin"] <= cut)
        ]
    for promo in completed_promotions.itertuples(index=False):
        applicable: list[tuple[float, int, int, str]] = []
        for product_id, series in available.groupby("producto_id"):
            meta = product_lookup.loc[product_id]
            product_match = (not pd.isna(promo.producto_id) and int(promo.producto_id) == int(product_id)) or (
                pd.isna(promo.producto_id) and not pd.isna(promo.categoria) and str(promo.categoria) == str(meta.get("categoria"))
            )
            if not product_match:
                continue
            for branch_id, branch_series in series.groupby("sucursal_id"):
                if not pd.isna(promo.sucursal_id) and int(promo.sucursal_id) != int(branch_id):
                    continue
                weeks = branch_series[branch_series["demand_eligible"].astype(bool)].copy()
                weeks["_decision_week_end"] = weeks["week_start"].map(lambda start: start + timedelta(days=6))
                campaign = weeks[(weeks["week_start"] <= promo.fecha_fin) &
                                 (weeks["_decision_week_end"] >= promo.fecha_inicio)]
                before_start = promo.fecha_inicio - timedelta(weeks=4)
                before = weeks[(weeks["_decision_week_end"] < promo.fecha_inicio) &
                               (weeks["_decision_week_end"] >= before_start)]
                if campaign.empty:
                    continue
                camp_mean = float(campaign["units"].astype(float).mean())
                before_mean = float(before["units"].astype(float).mean()) if not before.empty else np.nan
                delta = camp_mean - before_mean if np.isfinite(before_mean) else np.nan
                applicable.append((delta if np.isfinite(delta) else -1e12, int(product_id), int(branch_id),
                                   f"{meta.get('nombre')} / sucursal {int(branch_id)}"))
        if applicable:
            best = max(applicable, key=lambda item: (item[0], -item[1], -item[2]))
            targets["promo-01"] = target([best[1]], best[2])
            selected_series = available[(available["producto_id"] == best[1]) & (available["sucursal_id"] == best[2])]
            selected_series = selected_series.copy()
            selected_series["_decision_week_end"] = selected_series["week_start"].map(lambda start: start + timedelta(days=6))
            campaign = selected_series[(selected_series["demand_eligible"].astype(bool)) &
                                       (selected_series["week_start"] <= promo.fecha_fin) &
                                       (selected_series["_decision_week_end"] >= promo.fecha_inicio)]
            before_start = promo.fecha_inicio - timedelta(weeks=4)
            before = selected_series[(selected_series["demand_eligible"].astype(bool)) &
                                     (selected_series["_decision_week_end"] < promo.fecha_inicio) &
                                     (selected_series["_decision_week_end"] >= before_start)]
            campaign_mean = float(campaign["units"].astype(float).mean())
            before_mean = float(before["units"].astype(float).mean()) if not before.empty else np.nan
            pct = ((campaign_mean - before_mean) / before_mean * 100) if np.isfinite(before_mean) and before_mean > 0 else np.nan
            campaign_summary = (
                f"promoción {int(promo.promocion_id)} terminada {promo.fecha_fin} antes del corte {cut} en {best[3]}: "
                f"{len(campaign)} semana(s) completa(s) durante la campaña, media {campaign_mean:.2f} u.; "
                f"{len(before)} semana(s) completas previas sin solapamiento, media {before_mean:.2f} u."
                if np.isfinite(before_mean) else
                f"promoción {int(promo.promocion_id)} terminada {promo.fecha_fin} antes del corte {cut} en {best[3]}: "
                f"{len(campaign)} semana(s) completa(s) durante la campaña, media {campaign_mean:.2f} u.; "
                "sin semanas completas previas suficientes y no solapadas"
            )
            if np.isfinite(pct):
                campaign_summary += f", cambio descriptivo {pct:+.1f}%"
            promo_decision = _row(
                "promo-01", "promocion",
                f"No extrapolar la promoción {int(promo.promocion_id)} a todas las sucursales; proponer una prueba controlada en {best[3]} con grupo comparable y conservar el precio/lista en el control.",
                campaign_summary + f"; descuento registrado {float(promo.descuento_pct):g}%.",
                "Una sola campaña y semanas observadas no identifican causalidad ni controlan inventario, calendario o selección de sucursal.",
            )
            break
    if promo_decision:
        rows.append(promo_decision)

    # Contrasta marca y genérico del mismo activo en la misma sucursal.
    pair_candidates: list[tuple[float, str, int, float, float, float, float]] = []
    if not recent.empty:
        all_valid = available[available["demand_eligible"].astype(bool)].copy()
        all_valid["_active_normalized"] = all_valid["principio_activo"].map(_normalize_active)
        all_valid = all_valid[all_valid["_active_normalized"].notna()]
        for (_, branch), group in all_valid.groupby(["_active_normalized", "sucursal_id"]):
            end = last_start
            recent8 = group[(group["week_start"] <= end) & (group["week_start"] >= end - timedelta(weeks=7))]
            prior8 = group[(group["week_start"] < end - timedelta(weeks=7)) & (group["week_start"] >= end - timedelta(weeks=15))]
            for brand_type, generic_type in (("marca", "generico"),):
                brand = recent8[recent8["tipo_laboratorio"] == brand_type]
                generic = recent8[recent8["tipo_laboratorio"] == generic_type]
                brand_prev = prior8[prior8["tipo_laboratorio"] == brand_type]
                generic_prev = prior8[prior8["tipo_laboratorio"] == generic_type]
                if brand.empty or generic.empty or brand_prev.empty or generic_prev.empty:
                    continue
                brand_now = float(brand["units"].sum())
                generic_now = float(generic["units"].sum())
                brand_old = float(brand_prev["units"].sum())
                generic_old = float(generic_prev["units"].sum())
                divergence = abs((brand_now - brand_old) - (generic_now - generic_old))
                ingredient = str(group["principio_activo"].iloc[0]).strip()
                pair_candidates.append((divergence, ingredient, int(branch), brand_old, brand_now, generic_old, generic_now))
    if pair_candidates:
        _, ingredient, branch, brand_old, brand_now, generic_old, generic_now = max(pair_candidates, key=lambda x: (x[0], x[1], x[2]))
        ids = available.loc[available["principio_activo"].map(_normalize_active) == _normalize_active(ingredient), "producto_id"].unique()
        targets["precio-02"] = target(ids, branch)
        rows.append(_row(
            "precio-02", "precio_promocion",
            f"Revisar el diferencial de precio/promoción de marca y genérico para {ingredient} en sucursal {branch}; probar cambios por separado y monitorear disponibilidad.",
            f"En ventanas observadas de ocho semanas, marca {brand_old:.0f}→{brand_now:.0f} u.; genérico {generic_old:.0f}→{generic_now:.0f} u.",
            "Coincidencia temporal entre productos no prueba sustitución; productos.costo no reconstruye margen histórico.",
        ))
    elif len(rows) < 3 and not recent.empty:
        bottom = products.sort_values(["unidades", "producto_id"]).iloc[0]
        targets["precio-02"] = target([int(bottom["producto_id"])])
        rows.append(_row(
            "precio-02", "promocion",
            f"Si hay inventario y el producto {bottom['nombre']} (producto {int(bottom['producto_id'])}) sigue activo, probar un descuento limitado contra sucursales de control antes de ampliarlo.",
            f"Fue el menor volumen observado entre los productos con registros válidos de la ventana completa al corte {cut}: {float(bottom['unidades']):.0f} unidades sobre {int(bottom['semanas'])} observaciones producto-sucursal-semana; el reporte conserva por separado semanas desconocidas.",
            "No se infiere demanda perdida en semanas sin venta no clasificables; la prueba debe controlar stock y no presupone elasticidad.",
        ))

    if len(rows) < 3 and not recent.empty:
        # Otra decisión verificable de precio, basada en el producto con mayor neto.
        by_net = products.sort_values(["importe_neto", "producto_id"], ascending=[False, True]).iloc[0]
        targets["precio-03"] = target([int(by_net["producto_id"])])
        rows.append(_row(
            "precio-03", "precio",
            f"Evitar una reducción general del precio de {by_net['nombre']} (producto {int(by_net['producto_id'])}); reservar cualquier descuento para una comparación controlada.",
            f"Encabezó el importe neto observado del periodo con {float(by_net['importe_neto']):.2f} y {float(by_net['unidades']):.0f} unidades.",
            "La moneda debe confirmarse con Diego; el neto no representa margen, no hay precio/costo histórico por vigencia ni experimento que estime efecto de descuento.",
        ))
    if forecast is not None:
        horizon = 4
        for row in rows:
            keys = targets.get(row["decision_id"], set())
            matches = forecast[[(int(p), int(s)) in keys for p, s in
                                zip(forecast["producto_id"], forecast["sucursal_id"])]]
            expected = len(keys) * horizon
            values = pd.to_numeric(matches["unidades_pronosticadas"], errors="coerce")
            unique = not matches.duplicated(["producto_id", "sucursal_id", "horizonte"]).any()
            valid = np.isfinite(values) & matches["horizonte"].isin(range(1, horizon + 1))
            complete = bool(expected and unique and len(matches) == expected and valid.all())
            row["modelo_pronostico"] = model_name
            row["series_objetivo"] = len(keys)
            row["filas_pronostico_validas"] = int(valid.sum())
            row["unidades_pronosticadas_horizonte"] = float(values.sum()) if complete else None
            row["evidencia_pronostico"] = (
                f"{model_name}: {float(values.sum()):.2f} unidades en {horizon} semanas para {len(keys)} series. "
                "Usar como escenario de planificación, sujeto a disponibilidad y error temporal."
                if complete else "Cobertura insuficiente para justificar una cantidad agregada de pronóstico."
            )
    return pd.DataFrame(rows)
