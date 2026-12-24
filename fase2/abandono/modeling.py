"""Línea base de recencia y entrenamiento cronológico de 3+ clasificadores sin fuga."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sklearn.utils.class_weight import compute_sample_weight

from .config import ChurnConfig
from .segmentation import MODEL_FEATURE_NAMES, add_segment_feature, fit_segmenter

CANONICAL_NAMES = {
    "logistic_regression": "LogisticRegression",
    "decision_tree": "DecisionTreeClassifier",
    "random_forest": "RandomForestClassifier",
    "gradient_boosting": "GradientBoostingClassifier",
}


@dataclass
class BinaryMetrics:
    precision: float
    recall: float
    f1: float
    roc_auc: float | None
    tn: int
    fp: int
    fn: int
    tp: int
    advertencia_una_clase: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "roc_auc": round(self.roc_auc, 4) if self.roc_auc is not None else None,
            "advertencia_una_clase": self.advertencia_una_clase,
        }

    def confusion_dict(self) -> dict[str, int]:
        return {"tn": self.tn, "fp": self.fp, "fn": self.fn, "tp": self.tp}


@dataclass
class TrainedCandidate:
    key: str
    class_name: str
    pipeline: Pipeline
    best_params: dict[str, Any]
    positive_index: int
    classes: list[int]
    val_probs: np.ndarray
    test_probs: np.ndarray
    val_metrics_05: BinaryMetrics
    test_metrics_05: BinaryMetrics
    train_means: dict[str, float]
    train_stds: dict[str, float]
    train_medians: dict[str, float]
    segmentador: dict[str, Any]


def safe_binary_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_score: np.ndarray | None = None,
) -> BinaryMetrics:
    """Calcula métricas para clase positiva = 1, capturando el caso borde de una sola clase."""
    y_t = np.asarray(y_true, dtype=int)
    y_p = np.asarray(y_pred, dtype=int)
    cm = confusion_matrix(y_t, y_p, labels=[0, 1])
    tn, fp, fn, tp = (int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1]))
    precision = float(precision_score(y_t, y_p, zero_division=0))
    recall = float(recall_score(y_t, y_p, zero_division=0))
    f1 = float(f1_score(y_t, y_p, zero_division=0))

    unique_classes = np.unique(y_t)
    single_class = len(unique_classes) < 2
    auc: float | None = None
    if not single_class and y_score is not None:
        auc = float(roc_auc_score(y_t, np.asarray(y_score, dtype=float)))

    return BinaryMetrics(
        precision=precision,
        recall=recall,
        f1=f1,
        roc_auc=auc,
        tn=tn,
        fp=fp,
        fn=fn,
        tp=tp,
        advertencia_una_clase=single_class,
    )


def evaluate_baseline_recency(
    df: pd.DataFrame,
    threshold_days: int = 45,
) -> tuple[np.ndarray, BinaryMetrics]:
    """Regla determinista: abandono = 1 si recencia_dias > threshold_days."""
    y_true = df["abandono"].to_numpy(dtype=int)
    recencia = df["recencia_dias"].to_numpy(dtype=float)
    y_pred = (recencia > float(threshold_days)).astype(int)
    return y_pred, safe_binary_metrics(y_true, y_pred, y_score=recencia)


def rubric_level(roc_auc: float | None, model_f1: float, baseline_f1: float) -> str:
    """Evalúa honestamente contra las metas de PR2.pdf (§9.3–9.4)."""
    if roc_auc is None:
        return "No evaluable (una sola clase en prueba)"
    delta = model_f1 - baseline_f1
    if roc_auc >= 0.75 and delta >= 0.10:
        return "Excelente"
    if roc_auc >= 0.65 and delta > 0.0:
        return "Suficiente"
    return "Bajo meta (reportado sin alterar)"


def _candidate_grids(seed: int) -> dict[str, list[dict[str, Any]]]:
    return {
        "logistic_regression": [
            {"C": 0.1},
            {"C": 0.5},
            {"C": 1.0},
            {"C": 2.0},
        ],
        "decision_tree": [
            {"max_depth": 3, "min_samples_leaf": 10},
            {"max_depth": 4, "min_samples_leaf": 10},
            {"max_depth": 5, "min_samples_leaf": 8},
            {"max_depth": 6, "min_samples_leaf": 5},
        ],
        "random_forest": [
            {"n_estimators": 80, "max_depth": 4, "min_samples_leaf": 5},
            {"n_estimators": 100, "max_depth": 5, "min_samples_leaf": 5},
            {"n_estimators": 120, "max_depth": 6, "min_samples_leaf": 3},
        ],
        "gradient_boosting": [
            {"n_estimators": 60, "max_depth": 2, "learning_rate": 0.05},
            {"n_estimators": 80, "max_depth": 3, "learning_rate": 0.05},
        ],
    }


def _build_pipeline(model_key: str, params: dict[str, Any], seed: int) -> Pipeline:
    steps: list[tuple[str, Any]] = [("imputer", SimpleImputer(strategy="median"))]
    if model_key == "logistic_regression":
        steps.append(("scaler", StandardScaler()))
        lr_kwargs: dict[str, Any] = {
            "class_weight": "balanced",
            "max_iter": 1000,
            "random_state": seed,
        }
        if "alpha" in inspect.signature(LogisticRegression).parameters:
            lr_kwargs["alpha"] = 1.0 / float(params["C"])
        else:
            lr_kwargs["C"] = float(params["C"])
        steps.append(("clf", LogisticRegression(**lr_kwargs)))
    elif model_key == "decision_tree":
        steps.append(("clf", DecisionTreeClassifier(
            max_depth=int(params["max_depth"]),
            min_samples_leaf=int(params["min_samples_leaf"]),
            class_weight="balanced",
            random_state=seed,
        )))
    elif model_key == "random_forest":
        steps.append(("clf", RandomForestClassifier(
            n_estimators=int(params["n_estimators"]),
            max_depth=int(params["max_depth"]),
            min_samples_leaf=int(params["min_samples_leaf"]),
            class_weight="balanced",
            random_state=seed,
        )))
    elif model_key == "gradient_boosting":
        steps.append(("clf", GradientBoostingClassifier(
            n_estimators=int(params["n_estimators"]),
            max_depth=int(params["max_depth"]),
            learning_rate=float(params["learning_rate"]),
            random_state=seed,
        )))
    else:
        raise ValueError(f"Clasificador no soportado: {model_key}")
    return Pipeline(steps)


def _train_reference_stats(X_train: np.ndarray) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    """Estadísticas calculadas EXCLUSIVAMENTE en entrenamiento (cero fuga)."""
    means: dict[str, float] = {}
    stds: dict[str, float] = {}
    medians: dict[str, float] = {}
    for idx, name in enumerate(MODEL_FEATURE_NAMES):
        col = X_train[:, idx]
        finite = col[np.isfinite(col)]
        if finite.size == 0:
            means[name] = 0.0
            stds[name] = 1.0
            medians[name] = 0.0
        else:
            means[name] = float(np.mean(finite))
            std_val = float(np.std(finite))
            stds[name] = std_val if std_val > 1e-12 else 1.0
            medians[name] = float(np.median(finite))
    return means, stds, medians


def _positive_index(pipeline: Pipeline) -> tuple[int, list[int]]:
    clf = pipeline.named_steps["clf"]
    classes = [int(c) for c in clf.classes_]
    if 1 not in classes:
        raise ValueError(f"El entrenamiento no contiene la clase positiva 1 (clases={classes}).")
    return classes.index(1), classes


def _selection_key(metrics: BinaryMetrics) -> tuple[float, float]:
    auc_val = metrics.roc_auc if metrics.roc_auc is not None else -1.0
    return (auc_val, metrics.f1)


def train_and_compare(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    test_df: pd.DataFrame,
    config: ChurnConfig,
) -> tuple[list[TrainedCandidate], TrainedCandidate, dict[str, Any]]:
    """Entrena los 3 clasificadores obligatorios (más gradient_boosting si se solicita)."""
    segmentador = fit_segmenter(train_df, config.risk_segments_k, config.random_seed)
    train_features = add_segment_feature(train_df, segmentador)
    val_features = add_segment_feature(val_df, segmentador)
    test_features = add_segment_feature(test_df, segmentador)
    feature_cols = list(MODEL_FEATURE_NAMES)
    X_train = train_features[feature_cols].to_numpy(dtype=np.float32)
    y_train = train_df["abandono"].to_numpy(dtype=int)
    X_val = val_features[feature_cols].to_numpy(dtype=np.float32)
    y_val = val_df["abandono"].to_numpy(dtype=int)
    X_test = test_features[feature_cols].to_numpy(dtype=np.float32)
    y_test = test_df["abandono"].to_numpy(dtype=int)

    if len(np.unique(y_train)) < 2:
        raise ValueError(
            "El conjunto de entrenamiento tiene una sola clase; ajusta horizonte o cortes."
        )

    means, stds, medians = _train_reference_stats(X_train)
    grids = _candidate_grids(config.random_seed)
    keys_to_run = ["logistic_regression", "decision_tree", "random_forest"]
    if config.classifier == "gradient_boosting":
        keys_to_run.append("gradient_boosting")

    candidates: list[TrainedCandidate] = []
    for key in keys_to_run:
        best_tuple: tuple[tuple[float, float], dict[str, Any], Pipeline, np.ndarray] | None = None
        for params in grids[key]:
            pipe = _build_pipeline(key, params, config.random_seed)
            if key == "gradient_boosting":
                sw = compute_sample_weight("balanced", y_train)
                pipe.fit(X_train, y_train, clf__sample_weight=sw)
            else:
                pipe.fit(X_train, y_train)
            idx_pos, _ = _positive_index(pipe)
            val_probs = pipe.predict_proba(X_val)[:, idx_pos]
            val_m = safe_binary_metrics(y_val, (val_probs >= 0.5).astype(int), val_probs)
            score = _selection_key(val_m)
            if best_tuple is None or score > best_tuple[0]:
                best_tuple = (score, params, pipe, val_probs)

        assert best_tuple is not None
        _, best_params, best_pipe, best_val_probs = best_tuple
        idx_pos, classes = _positive_index(best_pipe)
        test_probs = best_pipe.predict_proba(X_test)[:, idx_pos]
        val_metrics_05 = safe_binary_metrics(y_val, (best_val_probs >= 0.5).astype(int), best_val_probs)
        test_metrics_05 = safe_binary_metrics(y_test, (test_probs >= 0.5).astype(int), test_probs)

        candidates.append(TrainedCandidate(
            key=key,
            class_name=CANONICAL_NAMES[key],
            pipeline=best_pipe,
            best_params=best_params,
            positive_index=idx_pos,
            classes=classes,
            val_probs=best_val_probs,
            test_probs=test_probs,
            val_metrics_05=val_metrics_05,
            test_metrics_05=test_metrics_05,
            train_means=means,
            train_stds=stds,
            train_medians=medians,
            segmentador=segmentador,
        ))

    if config.classifier == "auto":
        selected = max(candidates, key=lambda c: _selection_key(c.val_metrics_05))
        selection_reason = "Mayor ROC-AUC (desempate por F1) en el corte de validación."
    else:
        selected = next(c for c in candidates if c.key == config.classifier)
        selection_reason = f"Seleccionado explícitamente por configuración (clasificador={config.classifier})."

    baseline_val_pred, baseline_val = evaluate_baseline_recency(val_df, config.baseline_recency_days)
    baseline_test_pred, baseline_test = evaluate_baseline_recency(test_df, config.baseline_recency_days)
    info = {
        "selection_reason": selection_reason,
        "baseline_recency_days": config.baseline_recency_days,
        "baseline_val": baseline_val,
        "baseline_test": baseline_test,
        "baseline_val_pred": baseline_val_pred,
        "baseline_test_pred": baseline_test_pred,
    }
    return candidates, selected, info
