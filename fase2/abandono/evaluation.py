"""Selección de umbral por costo, escenarios, interpretabilidad y retención por segmento."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance

from .config import ChurnConfig
from .modeling import TrainedCandidate, safe_binary_metrics
from .segmentation import MODEL_FEATURE_NAMES, add_segment_feature

DEFAULT_THRESHOLDS = [round(x, 2) for x in np.arange(0.10, 0.91, 0.05)]


def build_cost_table(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    costo_contacto: float,
    perdida_abandono: float,
    tasa_rescate: float,
    thresholds: list[float] | None = None,
) -> pd.DataFrame:
    """Tabla umbral vs precision, recall, F1, matriz de confusión, costo y ahorro."""
    grid = thresholds if thresholds is not None else DEFAULT_THRESHOLDS
    y_t = np.asarray(y_true, dtype=int)
    probs = np.asarray(y_prob, dtype=float)
    loss_fn = float(tasa_rescate) * float(perdida_abandono)
    total_positives = int(np.sum(y_t == 1))
    costo_no_actuar = total_positives * loss_fn

    rows: list[dict[str, Any]] = []
    for thr in grid:
        y_pred = (probs >= float(thr)).astype(int)
        m = safe_binary_metrics(y_t, y_pred, probs)
        costo_total = (m.tp + m.fp) * float(costo_contacto) + m.fn * loss_fn
        ahorro = costo_no_actuar - costo_total
        rows.append({
            "umbral": round(float(thr), 2),
            "precision": round(m.precision, 4),
            "recall": round(m.recall, 4),
            "f1": round(m.f1, 4),
            "tp": m.tp,
            "fp": m.fp,
            "fn": m.fn,
            "tn": m.tn,
            "costo_total": round(costo_total, 2),
            "ahorro_vs_no_actuar": round(ahorro, 2),
        })
    return pd.DataFrame(rows)


def select_threshold(
    cost_table: pd.DataFrame,
    config: ChurnConfig,
) -> tuple[float, str, dict[str, Any]]:
    """Elige theta* minimizando costo_total en validación (o respeta umbral explícito)."""
    if config.threshold_mode == "fixed" and config.fixed_threshold is not None:
        return (
            float(config.fixed_threshold),
            f"Umbral fijo definido por configuración (umbral={config.fixed_threshold:.2f}).",
            {"modo": "fijo"},
        )

    eligible = cost_table.copy()
    note = ""
    if config.min_recall is not None:
        filtered = eligible.loc[eligible["recall"] >= config.min_recall]
        if not filtered.empty:
            eligible = filtered
            note = f" sujeto a recall >= {config.min_recall:.2f}"
        else:
            note = f" (ningún umbral alcanzó recall >= {config.min_recall:.2f}; se usó el mínimo costo global)"

    # Desempate: mayor ahorro (= menor costo), mayor F1, umbral más cercano a 0.50.
    eligible = eligible.assign(_dist05=(eligible["umbral"] - 0.5).abs())
    best = eligible.sort_values(
        by=["costo_total", "f1", "_dist05"],
        ascending=[True, False, True],
    ).iloc[0]
    thr = float(best["umbral"])
    reason = (
        f"Umbral óptimo por costo en validación{note}: theta*={thr:.2f} "
        f"(costo={config.currency}{best['costo_total']:.2f}, "
        f"ahorro vs no actuar={config.currency}{best['ahorro_vs_no_actuar']:.2f})."
    )
    return thr, reason, {
        "modo": "costo_validacion",
        "costo_total_val": float(best["costo_total"]),
        "ahorro_vs_no_actuar_val": float(best["ahorro_vs_no_actuar"]),
    }


def select_candidate_by_validation_cost(
    candidates: list[TrainedCandidate],
    y_val: np.ndarray,
    config: ChurnConfig,
) -> tuple[TrainedCandidate, dict[str, dict[str, Any]], str]:
    """Apply one business-cost rule to every candidate using validation only.

    Each candidate gets its own threshold selected from the same validation
    rows, cost assumptions, threshold grid, and recall constraint. A fixed
    configured threshold is shared by all candidates. Test predictions are
    intentionally not accepted by this function.
    """
    if not candidates:
        raise ValueError("Se requiere al menos un candidato entrenado para seleccionar por costo.")

    outcomes: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        cost_table = build_cost_table(
            y_val,
            candidate.val_probs,
            costo_contacto=config.contact_cost,
            perdida_abandono=config.churn_loss,
            tasa_rescate=config.rescue_rate,
        )
        threshold, threshold_reason, threshold_meta = select_threshold(cost_table, config)
        val_metrics = safe_binary_metrics(
            y_val,
            (candidate.val_probs >= threshold).astype(int),
            candidate.val_probs,
        )
        val_cost = (
            (val_metrics.tp + val_metrics.fp) * config.contact_cost
            + val_metrics.fn * config.rescue_rate * config.churn_loss
        )
        outcomes[candidate.key] = {
            "threshold": threshold,
            "threshold_reason": threshold_reason,
            "threshold_meta": threshold_meta,
            "cost_table": cost_table,
            "val_metrics": val_metrics,
            "val_cost": float(val_cost),
        }

    if config.classifier == "auto":
        def selection_key(candidate: TrainedCandidate) -> tuple[float, float, float, float, str]:
            outcome = outcomes[candidate.key]
            auc = outcome["val_metrics"].roc_auc
            return (
                outcome["val_cost"],
                -(auc if auc is not None else -1.0),
                -outcome["val_metrics"].f1,
                abs(outcome["threshold"] - 0.5),
                candidate.key,
            )

        selected = min(
            candidates,
            key=selection_key,
        )
        reason = (
            "Modelo y umbral seleccionados por menor costo de retención en validación; "
            "desempate por mayor ROC-AUC, mayor F1, cercanía del umbral a 0.50 y nombre. "
            "El corte de prueba solo evalúa la elección."
        )
    else:
        selected = next((candidate for candidate in candidates if candidate.key == config.classifier), None)
        if selected is None:
            raise ValueError(f"El candidato configurado no está disponible: {config.classifier}.")
        reason = (
            f"Modelo seleccionado explícitamente por configuración ({config.classifier}); "
            "su umbral se eligió por el costo de retención en validación. El corte de prueba solo evalúa la elección."
        )

    return selected, outcomes, reason


def evaluate_cost_scenarios(
    y_val: np.ndarray,
    val_probs: np.ndarray,
    config: ChurnConfig,
) -> list[dict[str, Any]]:
    """Evalúa sensibilidad del umbral óptimo en al menos 3 escenarios de costo."""
    scenarios = [
        {
            "nombre": "Base (configurado)",
            "costo_contacto": config.contact_cost,
            "perdida_abandono": config.churn_loss,
            "tasa_rescate": config.rescue_rate,
        },
        {
            "nombre": "Campaña económica (bajo costo contacto)",
            "costo_contacto": round(max(1.0, config.contact_cost * 0.5), 2),
            "perdida_abandono": config.churn_loss,
            "tasa_rescate": config.rescue_rate,
        },
        {
            "nombre": "Retención alto margen (escenario optimista)",
            "costo_contacto": round(config.contact_cost * 1.5, 2),
            "perdida_abandono": round(config.churn_loss * 1.5, 2),
            "tasa_rescate": min(1.0, round(config.rescue_rate * 2.0, 2)),
        },
    ]
    out: list[dict[str, Any]] = []
    for sc in scenarios:
        tbl = build_cost_table(
            y_val,
            val_probs,
            costo_contacto=sc["costo_contacto"],
            perdida_abandono=sc["perdida_abandono"],
            tasa_rescate=sc["tasa_rescate"],
        )
        best = tbl.sort_values(by=["costo_total", "f1"], ascending=[True, False]).iloc[0]
        out.append({
            **sc,
            "perdida_evitable_fn": round(sc["perdida_abandono"] * sc["tasa_rescate"], 2),
            "umbral_optimo": float(best["umbral"]),
            "precision_val": float(best["precision"]),
            "recall_val": float(best["recall"]),
            "f1_val": float(best["f1"]),
            "contactados_val": int(best["tp"] + best["fp"]),
            "costo_total_val": float(best["costo_total"]),
            "ahorro_vs_no_actuar_val": float(best["ahorro_vs_no_actuar"]),
        })
    return out


def compute_global_importance_and_meta(
    candidate: TrainedCandidate,
    val_df: pd.DataFrame,
    seed: int = 19,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Calcula importancia global (coeficientes en LR, permutación en árboles/bosque) y metadatos."""
    val_features = add_segment_feature(val_df, candidate.segmentador)
    X_val = val_features[list(MODEL_FEATURE_NAMES)].to_numpy(dtype=np.float32)
    y_val = val_df["abandono"].to_numpy(dtype=int)
    single_class = len(np.unique(y_val)) < 2
    clf = candidate.pipeline.named_steps["clf"]

    # Dirección esperada de riesgo basada en correlación univariada o coeficiente LR.
    raw_weights = np.zeros(len(MODEL_FEATURE_NAMES), dtype=float)
    directions: list[str] = []
    method = "permutation_importance"

    if candidate.key == "logistic_regression" and hasattr(clf, "coef_"):
        coefs = np.asarray(clf.coef_[0], dtype=float)
        raw_weights = np.abs(coefs)
        directions = ["mayor_aumenta_riesgo" if c >= 0 else "menor_aumenta_riesgo" for c in coefs]
        method = "coeficientes_estandarizados"
        detail_map = {name: round(float(coefs[i]), 4) for i, name in enumerate(MODEL_FEATURE_NAMES)}
    else:
        scoring = "f1" if single_class else "roc_auc"
        perm = permutation_importance(
            candidate.pipeline,
            X_val,
            y_val,
            scoring=scoring,
            n_repeats=15,
            random_state=seed,
        )
        raw_weights = np.maximum(perm.importances_mean, 0.0)
        detail_map = {name: round(float(perm.importances_mean[i]), 4) for i, name in enumerate(MODEL_FEATURE_NAMES)}
        for i, name in enumerate(MODEL_FEATURE_NAMES):
            col = X_val[:, i]
            mask = np.isfinite(col)
            if mask.sum() >= 3 and np.std(col[mask]) > 1e-12 and not single_class:
                corr = float(np.corrcoef(col[mask], y_val[mask])[0, 1])
                directions.append("mayor_aumenta_riesgo" if corr >= 0 else "menor_aumenta_riesgo")
            else:
                directions.append(
                    "mayor_aumenta_riesgo" if name in {"recencia_dias", "pct_uso_descuento_90d"} else "menor_aumenta_riesgo"
                )

    total_w = float(np.sum(raw_weights))
    if total_w <= 1e-12:
        norm_weights = np.full(len(MODEL_FEATURE_NAMES), 1.0 / len(MODEL_FEATURE_NAMES))
    else:
        norm_weights = raw_weights / total_w

    features_meta: list[dict[str, Any]] = []
    for i, name in enumerate(MODEL_FEATURE_NAMES):
        features_meta.append({
            "nombre": name,
            "tipo": "float32",
            "nulo_estrategia": (
                "medianas_rfm_del_segmentador" if name == "segmento_kmeans"
                else "nan_imputado_mediana_en_onnx" if name == "antiguedad_dias"
                else "cero_si_sin_compras"
            ),
            "media_train": round(candidate.train_means[name], 4),
            "std_train": round(candidate.train_stds[name], 4),
            "mediana_train": round(candidate.train_medians[name], 4),
            "direccion_riesgo": directions[i],
            "importancia_global": round(float(norm_weights[i]), 4),
        })

    return features_meta, {
        "metodo": method,
        "valores_brutos": detail_map,
    }


def explain_local_client(
    row: pd.Series,
    prob: float,
    threshold: float,
    features_meta: list[dict[str, Any]],
) -> dict[str, Any]:
    """Genera explicación local en lenguaje de negocio sin jerga (idéntica filosofía a Marketing)."""
    scored: list[dict[str, Any]] = []
    for meta in features_meta:
        name = meta["nombre"]
        raw = float(row[name]) if pd.notna(row[name]) else float("nan")
        safe_val = raw if np.isfinite(raw) else meta["media_train"]
        z = (safe_val - meta["media_train"]) / meta["std_train"] if meta["std_train"] > 1e-12 else 0.0
        sign = 1.0 if meta["direccion_riesgo"] == "mayor_aumenta_riesgo" else -1.0
        impact = z * sign * meta["importancia_global"]
        effect = "aumenta_riesgo" if impact >= 0 else "reduce_riesgo"

        if not np.isfinite(raw):
            text = f"{name} no disponible al corte; se imputó con la mediana de entrenamiento ({meta['mediana_train']:.1f})."
        elif name == "recencia_dias":
            text = f"Lleva {int(round(raw))} días sin comprar (promedio de referencia: {meta['media_train']:.1f} días)."
        elif name == "frecuencia_90d":
            text = f"Registra {int(round(raw))} compra(s) en los últimos 90 días (promedio: {meta['media_train']:.1f})."
        elif name == "monto_90d":
            text = f"Gasto neto de Q{raw:.2f} en los últimos 90 días (promedio: Q{meta['media_train']:.2f})."
        elif name == "ticket_promedio_90d":
            text = f"Ticket promedio de Q{raw:.2f} por compra en 90 días (promedio: Q{meta['media_train']:.2f})."
        elif name == "tendencia_monto_90d":
            verbo = "cayó" if raw < 0 else "aumentó"
            text = f"Su gasto reciente {verbo} respecto a los 45 días previos (tendencia {raw:.2f})."
        elif name == "tendencia_frecuencia_90d":
            if raw < 0:
                text = f"Redujo sus visitas en {abs(int(round(raw)))} compra(s) en los últimos 45 días."
            else:
                text = f"Mantuvo o incrementó sus visitas en los últimos 45 días ({raw:+.0f})."
        elif name == "antiguedad_dias":
            text = f"Antigüedad de {int(round(raw))} días desde registro (promedio: {meta['media_train']:.1f} días)."
        elif name == "pct_uso_descuento_90d":
            text = f"Usa descuento en el {raw * 100:.0f}% de sus líneas en 90 días."
        elif name == "afiliado_lealtad":
            text = "Está afiliado al programa de lealtad." if raw >= 0.5 else "No está afiliado al programa de lealtad."
        elif name == "segmento_kmeans":
            text = f"Pertenece al grupo de comportamiento de compra {int(raw) + 1}, según recencia, frecuencia y gasto."
        else:
            text = f"{name} observable al corte: {raw:.2f} (promedio: {meta['media_train']:.2f})."

        scored.append({
            "variable": name,
            "valor": round(raw, 4) if np.isfinite(raw) else None,
            "efecto": effect,
            "score": abs(impact),
            "explicacion": text,
        })

    scored.sort(key=lambda item: item["score"], reverse=True)
    top3 = [{k: v for k, v in item.items() if k != "score"} for item in scored[:3]]
    return {
        "cliente_id": int(row["cliente_id"]),
        "probabilidad_abandono": round(float(prob), 4),
        "umbral": round(float(threshold), 2),
        "en_riesgo": bool(prob >= threshold),
        "categoria_preferida": str(row.get("categoria_preferida", "sin_datos")),
        "sucursal_habitual": str(row.get("sucursal_habitual", "sin_datos")),
        "factores_principales": top3,
    }


def _campaign_for_segment(label: str, cat_top: str, currency: str, avg_ticket: float) -> tuple[str, str]:
    """Propuesta comercial concreta según perfil observable del segmento."""
    if "alto valor" in label.lower():
        return (
            f"Contacto prioritario (llamada/WhatsApp) con incentivo personalizado en {cat_top}",
            f"Cupón 10–15 % (tope {currency}{max(15.0, round(avg_ticket * 0.15, 0)):.0f}) o envío gratis; medir tasa de recompra a 30/60 días.",
        )
    if "frecuente" in label.lower():
        return (
            f"Recordatorio automatizado por correo/SMS + puntos dobles en {cat_top}",
            f"Incentivo ligero en programa de lealtad sin erosionar margen; medir reactivación en 45 días.",
        )
    return (
        f"Campaña masiva de bajo costo (correo/SMS) con oferta de reactivación en {cat_top}",
        f"Descuento acotado en productos sin receta en stock; evaluar ROI frente a grupo de control.",
    )


def build_risk_list_with_segments(
    prod_df: pd.DataFrame,
    prod_probs: np.ndarray,
    threshold: float,
    features_meta: list[dict[str, Any]],
    config: ChurnConfig,
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Asigna segmentos K-means SOLO con RFM <= corte operativo (sin fuga) y lista clientes en riesgo."""
    if prod_df.empty:
        return pd.DataFrame(), []

    df = prod_df.copy().reset_index(drop=True)
    df["probabilidad_abandono"] = np.round(prod_probs.astype(float), 6)
    df["umbral"] = round(float(threshold), 2)
    df["en_riesgo"] = df["probabilidad_abandono"] >= float(threshold)

    # El llamador aplica el segmentador de entrenamiento, igual al usado por el modelo.
    if "segmento_kmeans" not in df:
        raise ValueError("Falta segmento_kmeans del segmentador de entrenamiento.")
    df["segmento_id"] = df["segmento_kmeans"].astype(int) + 1

    # Nombres descriptivos basados en gasto promedio del segmento (orden determinista).
    seg_stats = (
        df.groupby("segmento_id", as_index=False)
        .agg(monto_prom=("monto_90d", "mean"), freq_prom=("frecuencia_90d", "mean"), rec_prom=("recencia_dias", "mean"))
        .sort_values(by=["monto_prom", "freq_prom"], ascending=[False, False])
        .reset_index(drop=True)
    )
    name_map: dict[int, str] = {}
    labels_pool = [
        "Alto valor en riesgo/activo",
        "Clientes frecuentes intermedios",
        "Compra ocasional / baja actividad",
    ]
    for _, srow in seg_stats.iterrows():
        sid = int(srow["segmento_id"])
        rank = sid - 1
        name_map[sid] = labels_pool[rank] if rank < len(labels_pool) else f"Segmento {rank + 1}"
    df["segmento_nombre"] = df["segmento_id"].map(name_map)

    risk_explanations: list[str] = []
    for idx, r in df.iterrows():
        exp = explain_local_client(r, float(prod_probs[idx]), threshold, features_meta)
        risk_explanations.append(" | ".join(f["explicacion"] for f in exp["factores_principales"][:2]))
    df["explicacion_local"] = risk_explanations

    segment_summaries: list[dict[str, Any]] = []
    for sid in sorted(name_map.keys(), key=lambda k: list(seg_stats["segmento_id"]).index(k)):
        sub = df.loc[df["segmento_id"] == sid]
        en_r = sub.loc[sub["en_riesgo"]]
        cat_top = str(sub["categoria_preferida"].mode().iloc[0]) if not sub["categoria_preferida"].mode().empty else "productos sin receta"
        avg_ticket = float(sub["ticket_promedio_90d"].mean()) if len(sub) else 0.0
        canal, oferta = _campaign_for_segment(name_map[sid], cat_top, config.currency, avg_ticket)
        segment_summaries.append({
            "segmento_id": int(sid),
            "segmento_nombre": name_map[sid],
            "clientes_totales": int(len(sub)),
            "clientes_en_riesgo": int(len(en_r)),
            "prob_media": round(float(sub["probabilidad_abandono"].mean()), 4),
            "recencia_media": round(float(sub["recencia_dias"].mean()), 1),
            "monto_90d_medio": round(float(sub["monto_90d"].mean()), 2),
            "categoria_principal": cat_top,
            "estrategia": canal,
            "detalle_campana": oferta,
        })

    out_cols = [
        "cliente_id",
        "fecha_corte",
        "probabilidad_abandono",
        "umbral",
        "en_riesgo",
        "segmento_id",
        "segmento_nombre",
        "recencia_dias",
        "frecuencia_90d",
        "monto_90d",
        "categoria_preferida",
        "sucursal_habitual",
        "explicacion_local",
    ]
    risk_df = df[out_cols].sort_values(
        by=["en_riesgo", "probabilidad_abandono", "cliente_id"],
        ascending=[False, False, True],
    ).reset_index(drop=True)
    return risk_df, segment_summaries
