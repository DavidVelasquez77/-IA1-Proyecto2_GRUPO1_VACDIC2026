"""Diagnóstico de mínimos con una validación interna anterior a la prueba final."""

from dataclasses import replace
from datetime import timedelta

from .data import PreparedBaskets
from .evaluation import evaluate_top_k
from .mining import compute_bestsellers_baseline, mine_association_rules


def calibrate_minima(prepared: PreparedBaskets, config, evaluation_start):
    weeks = min(config.eval_weeks, 4)
    start = evaluation_start - timedelta(weeks=weeks)
    train = [(vid, basket) for vid, basket in prepared.train_baskets
             if prepared.basket_dates[vid] < start]
    test = [(vid, sorted(basket)) for vid, basket in prepared.train_baskets
            if start <= prepared.basket_dates[vid] < evaluation_start]
    lines = prepared.train_lines
    if "fecha_dt" in lines:
        lines = lines.loc[lines["fecha_dt"] < start]
    result = {
        "inicio_validacion": start.isoformat(),
        "fin_validacion": (evaluation_start - timedelta(days=1)).isoformat(),
        "estado": "sin_datos_suficientes",
        "candidatos": [],
        "sugerido": None,
        "aplicado": {"min_support": config.min_support, "min_confidence": config.min_confidence},
    }
    if not train or not any(len(basket) >= 2 for _, basket in test):
        return result
    baseline = compute_bestsellers_baseline(lines, prepared.catalog)
    supports = sorted({config.min_support, config.min_support / 2, config.min_support / 5})
    confidences = sorted({config.min_confidence, config.min_confidence / 2, config.min_confidence / 4})
    for support in supports:
        for confidence in confidences:
            candidate = replace(config, min_support=support, min_confidence=confidence)
            rules = mine_association_rules(train, prepared.catalog, candidate)
            metrics = evaluate_top_k(test, rules, baseline, config.top_k)
            result["candidatos"].append({
                "min_support": support, "min_confidence": confidence,
                "reglas": len(rules), "acierto": metrics["acierto_reglas"],
                "baseline": metrics["acierto_baseline_mas_vendidos"],
                "cobertura": metrics["cobertura_reglas"],
                "consultas": metrics["total_consultas_evaluadas"],
            })
    best = max(result["candidatos"], key=lambda row: (
        row["acierto"],
        row["min_support"] == config.min_support and row["min_confidence"] == config.min_confidence,
        row["min_support"], row["min_confidence"],
    ))
    result["estado"] = "evaluado"
    result["sugerido"] = {"min_support": best["min_support"], "min_confidence": best["min_confidence"]}
    return result
