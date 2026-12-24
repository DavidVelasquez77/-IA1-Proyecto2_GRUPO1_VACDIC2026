"""Segmentación RFM aprendida solo con entrenamiento y reutilizada en inferencia."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

from .data import FEATURE_NAMES

RFM_NAMES = ("recencia_dias", "frecuencia_90d", "monto_90d")
MODEL_FEATURE_NAMES = (*FEATURE_NAMES, "segmento_kmeans")


def fit_segmenter(train: pd.DataFrame, k: int, seed: int) -> dict[str, Any]:
    if k < 1 or train.empty:
        raise ValueError("La segmentación requiere entrenamiento y k >= 1.")
    x = train[list(RFM_NAMES)].to_numpy(dtype=float)
    medians = np.nanmedian(np.where(np.isfinite(x), x, np.nan), axis=0)
    medians = np.where(np.isfinite(medians), medians, 0.0)
    x = np.where(np.isfinite(x), x, medians)
    scaler = StandardScaler().fit(x)
    scaled = scaler.transform(x)
    effective_k = min(k, len(np.unique(scaled, axis=0)))
    km = KMeans(n_clusters=effective_k, random_state=seed, n_init=10).fit(scaled)
    # Identificadores reproducibles ordenados por gasto, frecuencia y recencia.
    centers = sorted(
        km.cluster_centers_.tolist(),
        key=lambda c: (-c[2], -c[1], c[0]),
    )
    return {
        "metodo": "kmeans_rfm_estandarizado",
        "variables": list(RFM_NAMES),
        "medianas": medians.tolist(),
        "media": scaler.mean_.tolist(),
        "escala": scaler.scale_.tolist(),
        "centros_escalados": centers,
        "k": effective_k,
        "orden": "gasto_desc_frecuencia_desc_recencia_asc",
    }


def add_segment_feature(frame: pd.DataFrame, segmenter: dict[str, Any]) -> pd.DataFrame:
    """Asigna el centro de entrenamiento más cercano sin reajustar en validación o prueba."""
    result = frame.copy()
    x = result[list(RFM_NAMES)].to_numpy(dtype=float)
    x = np.where(np.isfinite(x), x, np.asarray(segmenter["medianas"], dtype=float))
    scaled = (x - np.asarray(segmenter["media"])) / np.asarray(segmenter["escala"])
    centers = np.asarray(segmenter["centros_escalados"], dtype=float)
    distances = ((scaled[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
    result["segmento_kmeans"] = distances.argmin(axis=1).astype(float)
    return result
