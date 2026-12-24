"""Minería determinista FP-Growth / Apriori y línea base de más vendidos (#18)."""

from __future__ import annotations

import inspect
import math
from typing import Any

import numpy as np
import pandas as pd
from mlxtend.frequent_patterns import apriori, association_rules, fpgrowth

from .config import RulesConfig

RULE_ORDER_SPEC: tuple[str, ...] = (
    "lift DESC",
    "confianza DESC",
    "soporte DESC",
    "consecuente_id ASC",
)


def compute_bestsellers_baseline(
    train_lines: pd.DataFrame,
    catalog: pd.DataFrame,
) -> list[dict[str, Any]]:
    """Calcula el ranking de más vendidos usando exclusivamente transacciones de entrenamiento."""
    if train_lines.empty:
        return []
    names = dict(zip(catalog["producto_id"], catalog["nombre"]))
    grouped = (
        train_lines.groupby("producto_id", as_index=False)
        .agg(
            ventas=("venta_id", "nunique"),
            unidades=("cantidad", "sum"),
        )
        .sort_values(
            by=["ventas", "unidades", "producto_id"],
            ascending=[False, False, True],
            kind="mergesort",
        )
    )
    ranking: list[dict[str, Any]] = []
    for pos, row in enumerate(grouped.itertuples(index=False), start=1):
        pid = int(row.producto_id)
        ranking.append(
            {
                "posicion": pos,
                "producto_id": pid,
                "nombre": str(names.get(pid, f"Producto {pid}")),
                "ventas": int(row.ventas),
                "unidades": int(round(float(row.unidades))),
            }
        )
    return ranking


def build_boolean_matrix(train_baskets: list[tuple[int, frozenset[int]]]) -> pd.DataFrame:
    """Construye la matriz booleana one-hot (presencia binaria por venta_id)."""
    if not train_baskets:
        return pd.DataFrame()
    all_items = sorted({item for _, basket in train_baskets for item in basket})
    if not all_items:
        return pd.DataFrame()
    rows = [{pid: (pid in basket) for pid in all_items} for _, basket in train_baskets]
    index = [vid for vid, _ in train_baskets]
    return pd.DataFrame(rows, index=index, columns=all_items, dtype=bool)


def _call_association_rules(
    itemsets: pd.DataFrame,
    num_itemsets: int,
    min_confidence: float,
) -> pd.DataFrame:
    params = inspect.signature(association_rules).parameters
    kwargs: dict[str, Any] = {
        "metric": "confidence",
        "min_threshold": min_confidence,
    }
    if "num_itemsets" in params:
        kwargs["num_itemsets"] = num_itemsets
    return association_rules(itemsets, **kwargs)


def mine_association_rules(
    train_baskets: list[tuple[int, frozenset[int]]],
    catalog: pd.DataFrame,
    config: RulesConfig,
) -> list[dict[str, Any]]:
    """Mina reglas con FP-Growth/Apriori, filtra lift > 1.0 y ordena de forma determinista."""
    ohe = build_boolean_matrix(train_baskets)
    if ohe.empty or len(ohe.columns) < 2:
        return []

    miner = fpgrowth if config.algorithm == "fpgrowth" else apriori
    itemsets = miner(
        ohe,
        min_support=config.min_support,
        use_colnames=True,
        max_len=config.max_len,
    )
    if itemsets.empty or not itemsets["itemsets"].map(len).ge(2).any():
        return []

    # mlxtend también calcula certainty, indefinida para confianza marginal 1.
    # Las métricas usadas aquí se validan explícitamente abajo.
    with np.errstate(divide="ignore", invalid="ignore"):
        raw_rules = _call_association_rules(
            itemsets, num_itemsets=len(ohe), min_confidence=config.min_confidence,
        )
    if raw_rules.empty:
        return []

    names = dict(zip(catalog["producto_id"], catalog["nombre"]))
    lift_floor = max(1.0, float(config.min_lift))

    mined: list[dict[str, Any]] = []
    for row in raw_rules.itertuples(index=False):
        ants = sorted(int(x) for x in row.antecedents)
        cons = sorted(int(x) for x in row.consequents)
        if not ants or len(cons) != 1:
            continue
        if set(ants) & set(cons):
            continue
        soporte = float(row.support)
        confianza = float(row.confidence)
        lift = float(row.lift)
        if not all(math.isfinite(v) for v in (soporte, confianza, lift)):
            continue
        if soporte <= 0.0 or confianza < config.min_confidence or not (lift > lift_floor) or round(lift, 6) <= 1.0:
            continue
        tipo_regla = "simple" if len(ants) == 1 else "multi_antecedente"
        mined.append(
            {
                "antecedentes": ants,
                "antecedentes_nombres": [str(names.get(pid, f"Producto {pid}")) for pid in ants],
                "consecuentes": cons,
                "consecuentes_nombres": [str(names.get(pid, f"Producto {pid}")) for pid in cons],
                "soporte": round(soporte, 6),
                "confianza": round(confianza, 6),
                "lift": round(lift, 6),
                "_raw_lift": lift,
                "_raw_conf": confianza,
                "_raw_sup": soporte,
                "tipo_regla": tipo_regla,
            }
        )

    mined.sort(
        key=lambda r: (
            -r["_raw_lift"],
            -r["_raw_conf"],
            -r["_raw_sup"],
            r["consecuentes"][0],
            len(r["antecedentes"]),
            tuple(r["antecedentes"]),
        )
    )

    for rule in mined:
        rule.pop("_raw_lift", None)
        rule.pop("_raw_conf", None)
        rule.pop("_raw_sup", None)

    return mined
