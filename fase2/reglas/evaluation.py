"""Evaluación top-k frente a baseline de más vendidos y propuestas comerciales (#18)."""

from __future__ import annotations

import statistics
from typing import Any

import pandas as pd


def recommend_top_k_from_rules(
    query_product_id: int,
    rules: list[dict[str, Any]],
    top_k: int = 5,
) -> list[int]:
    """Filtra reglas simples de 1 antecedente y lift > 1.0 y deduplica consecuentes."""
    simple = [
        r
        for r in rules
        if r.get("tipo_regla") == "simple"
        and len(r.get("antecedentes", [])) == 1
        and int(r["antecedentes"][0]) == query_product_id
        and len(r.get("consecuentes", [])) == 1
        and float(r.get("lift", 0.0)) > 1.0
    ]
    simple.sort(
        key=lambda r: (
            -float(r["lift"]),
            -float(r["confianza"]),
            -float(r["soporte"]),
            int(r["consecuentes"][0]),
        )
    )
    recs: list[int] = []
    seen: set[int] = set()
    for rule in simple:
        cid = int(rule["consecuentes"][0])
        if cid == query_product_id or cid in seen:
            continue
        seen.add(cid)
        recs.append(cid)
        if len(recs) >= top_k:
            break
    return recs


def recommend_top_k_baseline(
    query_product_id: int,
    baseline_ranking: list[dict[str, Any]],
    top_k: int = 5,
) -> list[int]:
    """Devuelve los primeros top_k más vendidos de entrenamiento excluyendo el ítem consultado."""
    recs: list[int] = []
    for entry in baseline_ranking:
        pid = int(entry["producto_id"])
        if pid == query_product_id:
            continue
        recs.append(pid)
        if len(recs) >= top_k:
            break
    return recs


def evaluate_top_k(
    test_baskets: list[tuple[int, list[int]]],
    rules: list[dict[str, Any]],
    baseline_ranking: list[dict[str, Any]],
    top_k: int = 5,
) -> dict[str, Any]:
    """Ejecuta el protocolo exacto acierto@k sobre canastas retenidas |B| >= 2."""
    total_queries = 0
    covered_queries = 0
    hits_rules = 0
    hits_baseline = 0

    for _vid, items in sorted(test_baskets, key=lambda pair: pair[0]):
        unique_sorted = sorted({int(x) for x in items})
        if len(unique_sorted) < 2:
            continue
        basket_set = set(unique_sorted)
        for q in unique_sorted:
            total_queries += 1
            expected = basket_set - {q}
            rec_rules = recommend_top_k_from_rules(q, rules, top_k=top_k)
            rec_base = recommend_top_k_baseline(q, baseline_ranking, top_k=top_k)
            if rec_rules:
                covered_queries += 1
            if set(rec_rules) & expected:
                hits_rules += 1
            if set(rec_base) & expected:
                hits_baseline += 1

    uncovered_queries = total_queries - covered_queries
    acierto_reglas = round(hits_rules / total_queries, 6) if total_queries else 0.0
    acierto_sobre_cubiertas = round(hits_rules / covered_queries, 6) if covered_queries else 0.0
    acierto_baseline = round(hits_baseline / total_queries, 6) if total_queries else 0.0
    cobertura_reglas = round(covered_queries / total_queries, 6) if total_queries else 0.0
    if acierto_baseline > 0.0:
        mejora_pct = round(((acierto_reglas - acierto_baseline) / acierto_baseline) * 100.0, 2)
    else:
        mejora_pct = None

    return {
        "top_k": int(top_k),
        "estado": "evaluado" if total_queries else "sin_consultas_evaluables",
        "total_consultas_evaluadas": total_queries,
        "acierto_reglas": acierto_reglas,
        "acierto_top_5_sobre_cubiertas": acierto_sobre_cubiertas,
        "acierto_baseline_mas_vendidos": acierto_baseline,
        "mejora_relativa_pct": mejora_pct,
        "cobertura_reglas": cobertura_reglas,
        "consultas_con_candidatos_reglas": covered_queries,
        "consultas_sin_candidatos_reglas": uncovered_queries,
    }


def summarize_rules(rules: list[dict[str, Any]]) -> dict[str, Any]:
    """Resume distribución de reglas simples, multi-antecedente y lift."""
    simples = sum(1 for r in rules if r.get("tipo_regla") == "simple")
    multis = sum(1 for r in rules if r.get("tipo_regla") == "multi_antecedente")
    lifts = [float(r["lift"]) for r in rules]
    return {
        "total_reglas_exportadas": len(rules),
        "reglas_simples": simples,
        "reglas_multi_antecedente": multis,
        "lift_max": round(max(lifts), 6) if lifts else 0.0,
        "lift_mediana": round(float(statistics.median(lifts)), 6) if lifts else 0.0,
    }


def explain_surprising_rule(
    rules: list[dict[str, Any]], lines: pd.DataFrame,
) -> dict[str, Any] | None:
    """Contrasta una asociación destacada con descuentos y fechas observados."""
    if not rules or lines.empty:
        return None
    baskets = lines.groupby("venta_id")["producto_id"].agg(set)
    # Preferir evidencia repetida a asociaciones de soporte muy pequeño.
    ordered = sorted(rules, key=lambda r: (-r["lift"], -r["soporte"], r["antecedentes"], r["consecuentes"]))
    rule = next((r for r in ordered if r["soporte"] * len(baskets) >= 3 - 1e-6), ordered[0])
    items = set(rule["antecedentes"]) | set(rule["consecuentes"])
    matching = set(baskets.index[baskets.map(lambda basket: items <= basket)])
    result: dict[str, Any] = {
        "antecedentes": rule["antecedentes_nombres"],
        "consecuentes": rule["consecuentes_nombres"],
        "lift": rule["lift"],
        "canastas_con_regla": len(matching),
        "canastas_totales": len(baskets),
        "interpretacion": "Asociación observada; la evidencia no demuestra causalidad.",
    }
    if "descuento" in lines:
        discounts = pd.to_numeric(lines["descuento"], errors="coerce").fillna(0) > 0
        discounted_ids = set(lines.loc[discounts & lines["producto_id"].isin(items), "venta_id"])
        antecedents = set(rule["antecedentes"])
        antecedent_baskets = set(baskets.index[baskets.map(lambda basket: antecedents <= basket)])
        # Comparar el descuento en la regla con el de las canastas del antecedente.
        result.update({
            "canastas_regla_con_descuento": len(matching & discounted_ids),
            "proporcion_regla_con_descuento": round(len(matching & discounted_ids) / len(matching), 4) if matching else None,
            "canastas_antecedente": len(antecedent_baskets),
            "canastas_antecedente_con_descuento": len(antecedent_baskets & discounted_ids),
            "proporcion_antecedente_con_descuento": round(len(antecedent_baskets & discounted_ids) / len(antecedent_baskets), 4) if antecedent_baskets else None,
        })
        rate_rule = result["proporcion_regla_con_descuento"]
        rate_antecedent = result["proporcion_antecedente_con_descuento"]
        if rate_rule is not None and rate_antecedent is not None and rate_rule > rate_antecedent:
            result["interpretacion"] = "El descuento en estos productos aparece con mayor frecuencia en las canastas de la regla que en las del antecedente. Es una pista para revisar promociones, sin demostrar causalidad."
        else:
            result["interpretacion"] = "La frecuencia de descuento observada no aporta evidencia de una mayor concentración en la regla. Conviene revisar el periodo y posibles quiebres antes de atribuir una causa."
    if "fecha_dt" in lines:
        dates = lines.drop_duplicates("venta_id").set_index("venta_id")["fecha_dt"]
        months = dates.loc[dates.index.isin(matching)].astype(str).str[:7].value_counts()
        result["canastas_regla_por_mes"] = {str(k): int(v) for k, v in months.items()}
    return result


def build_merchandising_proposals(
    rules: list[dict[str, Any]],
    catalog: pd.DataFrame,
    max_proposals: int = 3,
) -> list[dict[str, Any]]:
    """Genera propuestas concretas de combos o exhibición cruzada con cifras y márgenes reales."""
    if not rules or catalog.empty:
        return []

    prod_info: dict[int, dict[str, Any]] = {}
    for row in catalog.itertuples(index=False):
        precio_raw = getattr(row, "precio_venta", None)
        costo_raw = getattr(row, "costo", None)
        precio = float(precio_raw) if precio_raw is not None and pd.notna(precio_raw) else None
        costo = float(costo_raw) if costo_raw is not None and pd.notna(costo_raw) else None
        margen = round(precio - costo, 2) if (precio is not None and costo is not None) else None
        prod_info[int(row.producto_id)] = {
            "producto_id": int(row.producto_id),
            "nombre": str(getattr(row, "nombre", f"Producto {row.producto_id}")),
            "presentacion": str(getattr(row, "presentacion", "")),
            "categoria": str(getattr(row, "categoria", "")),
            "precio_venta": round(precio, 2) if precio is not None else None,
            "costo": round(costo, 2) if costo is not None else None,
            "margen_unitario": margen,
            "margen_disponible": margen is not None,
            "requiere_receta": bool(getattr(row, "requiere_receta", False)),
        }

    # Agrupar por conjunto no ordenado de productos involucrados para no duplicar pares recíprocos A<->B.
    best_by_pair: dict[tuple[int, ...], dict[str, Any]] = {}
    reciprocals: dict[tuple[int, ...], list[dict[str, Any]]] = {}
    for rule in rules:
        pair_key = tuple(sorted({*rule["antecedentes"], *rule["consecuentes"]}))
        reciprocals.setdefault(pair_key, []).append(rule)
        current = best_by_pair.get(pair_key)
        if current is None or (
            float(rule["lift"]),
            float(rule["confianza"]),
            float(rule["soporte"]),
        ) > (
            float(current["lift"]),
            float(current["confianza"]),
            float(current["soporte"]),
        ):
            best_by_pair[pair_key] = rule

    def margin_for(ids: tuple[int, ...]) -> float | None:
        values = [prod_info[pid]["margen_unitario"] for pid in ids if pid in prod_info]
        return round(sum(values), 2) if len(values) == len(ids) and all(v is not None for v in values) else None

    def rank_group(item: tuple[tuple[int, ...], dict[str, Any]]) -> tuple[Any, ...]:
        ids, rule = item
        margin = margin_for(ids)
        return (
            0 if margin is not None and margin > 0 else 1 if margin is None else 2,
            -float(rule["lift"]), -(margin or 0.0), -float(rule["soporte"]), ids,
        )

    ranked_groups = sorted(
        best_by_pair.items(),
        key=rank_group,
    )

    proposals: list[dict[str, Any]] = []
    for idx, (pair_key, top_rule) in enumerate(ranked_groups[:max_proposals], start=1):
        items = [prod_info[pid] for pid in pair_key if pid in prod_info]
        if not items:
            continue
        all_prices = all(i["precio_venta"] is not None for i in items)
        all_costs = all(i["costo"] is not None for i in items)
        precio_conjunto = round(sum(float(i["precio_venta"]) for i in items), 2) if all_prices else None
        if all_prices and all_costs and precio_conjunto is not None:
            costo_conjunto: float | None = round(sum(float(i["costo"]) for i in items), 2)
            margen_conjunto: float | None = round(precio_conjunto - costo_conjunto, 2)
            margen_pct: float | None = round((margen_conjunto / precio_conjunto) * 100.0, 2) if precio_conjunto > 0 else 0.0
            margen_disponible = True
        else:
            costo_conjunto = None
            margen_conjunto = None
            margen_pct = None
            margen_disponible = False
        any_rx = any(i["requiere_receta"] for i in items)
        names_label = " + ".join(i["nombre"] for i in items)
        tipo_prop = (
            "Acompañamiento asistido en mostrador (incluye producto con receta)"
            if any_rx
            else "Combo OTC / Exhibición cruzada directa en anaquel"
        )
        rules_desc = [
            {
                "regla": f"{r['antecedentes_nombres']} -> {r['consecuentes_nombres']}",
                "soporte": r["soporte"],
                "confianza": r["confianza"],
                "lift": r["lift"],
            }
            for r in sorted(reciprocals[pair_key], key=lambda x: (-x["confianza"], -x["lift"]))
        ]
        proposals.append(
            {
                "propuesta_id": idx,
                "titulo": f"Propuesta {idx}: {names_label}",
                "accion_comercial": tipo_prop,
                "productos": items,
                "regla_principal": f"{top_rule['antecedentes_nombres']} -> {top_rule['consecuentes_nombres']}",
                "soporte": top_rule["soporte"],
                "confianza_principal": top_rule["confianza"],
                "lift": top_rule["lift"],
                "reglas_asociadas": rules_desc,
                "precio_conjunto_q": precio_conjunto,
                "costo_conjunto_q": costo_conjunto,
                "margen_unitario_conjunto_q": margen_conjunto,
                "margen_pct": margen_pct,
                "margen_disponible": margen_disponible,
                "requiere_receta_alguno": any_rx,
                "criterio_seleccion": "Margen conjunto positivo verificable, luego lift y margen; confirmar stock antes de exhibir.",
            }
        )
    return proposals
