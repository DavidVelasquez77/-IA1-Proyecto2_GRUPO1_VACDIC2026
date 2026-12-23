"""Ajuste SARIMAX semanal con control temporal y motivos de exclusión."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
import time
import warnings
from typing import Any

import numpy as np
import pandas as pd

from .config import ForecastConfig


@dataclass(frozen=True)
class SeasonalCandidateAssessment:
    period: int
    folds_scored: int
    forecast_pairs: int
    seasonal_mae: float | None
    baseline_mae: float | None
    improvement_pct: float | None
    fold_win_rate: float | None
    justified: bool
    reason: str


@dataclass(frozen=True)
class SarimaForecast:
    values: tuple[float, ...] | None
    status: str
    reason: str
    n_training: int
    fit_ms: float
    seasonal_period: int | None = None
    candidate_assessments: tuple[SeasonalCandidateAssessment, ...] = ()


def evaluate_seasonal_candidates(
    values: list[float], config: ForecastConfig,
) -> tuple[int | None, tuple[SeasonalCandidateAssessment, ...]]:
    """Screen periods with only pre-cutoff values using rolling seasonal-naive tests.

    Each candidate must beat a last-four-week mean in at least two thirds of
    three internal four-week folds and improve pooled MAE by the configured
    margin. This is a conservative screen, not a claim of seasonal causality.
    """
    assessments: list[SeasonalCandidateAssessment] = []
    horizon = config.horizon
    required_folds = config.sarima_candidate_validation_folds
    for period in config.sarima_candidate_periods:
        seasonal_errors: list[float] = []
        baseline_errors: list[float] = []
        fold_wins = 0
        folds_scored = 0
        for folds_back in range(required_folds, 0, -1):
            validation_start = len(values) - folds_back * horizon
            train = values[:validation_start]
            actual = np.asarray(values[validation_start:validation_start + horizon], dtype=float)
            required_training = max(config.min_history, period * config.sarima_min_cycles)
            if len(train) < required_training or len(actual) != horizon:
                continue
            seasonal = np.asarray(
                [train[len(train) + step - period] for step in range(horizon)], dtype=float,
            )
            baseline = np.full(horizon, float(np.mean(train[-horizon:])), dtype=float)
            candidate_error = np.abs(actual - seasonal)
            baseline_error = np.abs(actual - baseline)
            seasonal_errors.extend(candidate_error.tolist())
            baseline_errors.extend(baseline_error.tolist())
            fold_wins += int(float(candidate_error.mean()) < float(baseline_error.mean()))
            folds_scored += 1

        if folds_scored < required_folds:
            required_history = max(
                config.min_history,
                period * config.sarima_min_cycles + required_folds * horizon,
            )
            assessments.append(SeasonalCandidateAssessment(
                period, folds_scored, len(seasonal_errors), None, None, None, None, False,
                f"historia_insuficiente_para_validar:{len(values)}/{required_history}_semanas",
            ))
            continue

        seasonal_mae = float(np.mean(seasonal_errors))
        baseline_mae = float(np.mean(baseline_errors))
        improvement = (
            (baseline_mae - seasonal_mae) / baseline_mae * 100
            if baseline_mae > 0 else None
        )
        win_rate = fold_wins / folds_scored
        justified = (
            improvement is not None
            and improvement >= config.sarima_candidate_min_improvement_pct
            and win_rate >= (2 / 3)
        )
        assessments.append(SeasonalCandidateAssessment(
            period, folds_scored, len(seasonal_errors), seasonal_mae, baseline_mae,
            improvement, win_rate, justified,
            "evidencia_temporal_suficiente" if justified else "mejora_temporal_insuficiente_o_inestable",
        ))

    supported = [item for item in assessments if item.justified]
    selected = max(supported, key=lambda item: (item.improvement_pct or 0.0, -item.period)).period if supported else None
    return selected, tuple(assessments)


def candidate_evidence_json(assessments: tuple[SeasonalCandidateAssessment, ...]) -> str:
    import json

    return json.dumps([asdict(item) for item in assessments], ensure_ascii=False, separators=(",", ":"))


def _fit_model(values: pd.Series, config: ForecastConfig) -> Any:
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    trend = "c" if config.sarima_order[1] == 0 and config.sarima_seasonal_order[1] == 0 else None
    model = SARIMAX(
        values,
        order=config.sarima_order,
        seasonal_order=config.sarima_seasonal_order,
        trend=trend,
        enforce_stationarity=False,
        enforce_invertibility=False,
        simple_differencing=False,
    )
    return model.fit(disp=False, maxiter=config.sarima_maxiter, method="lbfgs")


def forecast_sarima(
    state: dict[str, Any], origin_week: date, config: ForecastConfig,
) -> SarimaForecast:
    """Fit once from the contiguous eligible weekly suffix ending at origin_week."""
    valid: dict[date, float] = state["valid"]
    origin = origin_week.date() if hasattr(origin_week, "date") else origin_week
    known = [week for week in valid if week <= origin]
    if origin not in valid:
        return SarimaForecast(None, "semana_corte_desconocida", "semana_al_corte_no_elegible", 0, 0.0)

    contiguous: list[float] = []
    week = origin
    while week in valid:
        contiguous.append(float(valid[week]))
        week -= timedelta(weeks=1)
    contiguous.reverse()
    selected_period, assessments = evaluate_seasonal_candidates(contiguous, config)
    if selected_period is None:
        configured_period = config.sarima_seasonal_order[3]
        configured = next((item for item in assessments if item.period == configured_period), None)
        required = max(config.min_history, configured_period * config.sarima_min_cycles)
        any_candidate_evaluated = any(
            item.folds_scored == config.sarima_candidate_validation_folds for item in assessments
        )
        if any_candidate_evaluated:
            status = "estacionalidad_no_justificada"
            reason = "ningun_periodo_supero_la_validacion_temporal_interna"
        elif len(known) >= required and len(contiguous) < required:
            status = "historia_discontinua"
            reason = f"historia_discontinua:{len(contiguous)}/{required}_semanas_consecutivas"
        elif configured and configured.reason.startswith("historia_insuficiente") and len(contiguous) < required:
            status = "historia_insuficiente"
            reason = f"historia_insuficiente:{len(contiguous)}/{required}_semanas"
        else:
            status = "estacionalidad_no_justificada"
            reason = "ningun_periodo_supero_la_validacion_temporal_interna"
        return SarimaForecast(None, status, reason, len(contiguous), 0.0, None, assessments)

    index = pd.date_range(end=pd.Timestamp(origin), periods=len(contiguous), freq="W-MON")
    values = pd.Series(contiguous, index=index, dtype=float, name="unidades")
    fit_config = replace(
        config,
        sarima_seasonal_order=(*config.sarima_seasonal_order[:3], selected_period),
    )
    start = time.perf_counter()
    try:
        from statsmodels.tools.sm_exceptions import ConvergenceWarning

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", ConvergenceWarning)
            fitted = _fit_model(values, fit_config)
        fit_ms = (time.perf_counter() - start) * 1000
        retvals = getattr(fitted, "mle_retvals", {}) or {}
        converged = retvals.get("converged", True)
        warned = any(issubclass(item.category, ConvergenceWarning) for item in caught)
        if not converged or warned:
            return SarimaForecast(None, "no_convergencia", "el_ajuste_no_convergio", len(contiguous), fit_ms,
                                  selected_period, assessments)
        raw = np.asarray(fitted.forecast(steps=config.horizon), dtype=float).reshape(-1)
        if len(raw) != config.horizon or not np.isfinite(raw).all():
            return SarimaForecast(None, "pronostico_no_finito", "salida_no_finita_o_horizonte_incompleto",
                                  len(contiguous), fit_ms, selected_period, assessments)
        negatives = bool((raw < 0).any())
        safe = np.maximum(raw, 0.0)
        return SarimaForecast(
            tuple(float(value) for value in safe),
            "ajustado_con_truncamiento" if negatives else "ajustado",
            "predicciones_negativas_truncadas_a_cero" if negatives else "",
            len(contiguous), fit_ms, selected_period, assessments,
        )
    except Exception as exc:
        fit_ms = (time.perf_counter() - start) * 1000
        return SarimaForecast(None, "fallo_ajuste", f"fallo_ajuste:{type(exc).__name__}",
                              len(contiguous), fit_ms, selected_period, assessments)
