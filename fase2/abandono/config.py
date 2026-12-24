"""Carga y validación de configuración para fase2/abandono sin secretos en Git."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

VALID_CLASSIFIERS = (
    "auto",
    "logistic_regression",
    "decision_tree",
    "random_forest",
    "gradient_boosting",
)

IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ConfigError(ValueError):
    """Error de configuración controlada del módulo de abandono."""


@dataclass(frozen=True)
class ChurnConfig:
    path: Path
    source_mode: str  # "postgres" | "csv"
    url_env: str
    schema: str
    csv_dir: Path | None
    cutoff: date
    timezone: str
    run_id: str
    version_modelo: str
    es_fixture: bool
    horizon_days: int
    feature_window_days: int
    baseline_recency_days: int
    cutoffs_mode: str  # "auto" | "explicit"
    cutoff_step_days: int
    train_cutoffs: tuple[date, ...]
    val_cutoff: date | None
    test_cutoff: date | None
    prod_cutoff: date | None
    max_observed_date: date | None
    classifier: str
    threshold_mode: str  # "auto" | "fixed"
    fixed_threshold: float | None
    random_seed: int
    contact_cost: float
    churn_loss: float
    rescue_rate: float
    currency: str
    min_recall: float | None
    parity_tolerance: float
    output_dir: Path
    reports_dir: Path | None
    risk_segments_k: int
    raw_params: dict[str, Any]

    def database_url(self) -> str:
        value = os.environ.get(self.url_env, "")
        if not value:
            raise ConfigError(
                f"Define la variable de entorno {self.url_env} con la conexión de solo lectura a Farmacia."
            )
        return value


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} debe ser un mapping YAML.")
    return value


def _parse_date(value: Any, label: str) -> date:
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not DATE_RE.fullmatch(text):
        raise ConfigError(f"{label} debe tener formato YYYY-MM-DD (recibido: {value!r}).")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(f"{label} no es una fecha válida: {exc}") from None


def _parse_optional_date(value: Any, label: str) -> date | None:
    if value is None or value == "":
        return None
    return _parse_date(value, label)


def _infer_es_fixture(root: dict[str, Any], params: dict[str, Any]) -> bool:
    if root.get("es_fixture") is True:
        return True
    if "es_fixture" in params and isinstance(params["es_fixture"], bool):
        return params["es_fixture"]
    etapas = root.get("etapas")
    if isinstance(etapas, dict) and etapas:
        return any(
            isinstance(st, dict) and st.get("modo") == "simulada"
            for st in etapas.values()
        )
    return bool(root.get("es_fixture", False))


def _extract_params(root: dict[str, Any]) -> dict[str, Any]:
    if isinstance(root.get("abandono"), dict):
        return dict(root["abandono"])
    etapas = root.get("etapas")
    if isinstance(etapas, dict) and isinstance(etapas.get("abandono"), dict):
        params = etapas["abandono"].get("parametros")
        return dict(params) if isinstance(params, dict) else {}
    return {}


def load_config(
    path: str | Path,
    *,
    overrides: dict[str, Any] | None = None,
) -> ChurnConfig:
    """Lee un YAML standalone o config.efectiva.yaml de fase2.pipeline."""
    cfg_path = Path(path).resolve()
    try:
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"No existe el archivo de configuración: {cfg_path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido en {cfg_path}: {exc}") from None

    root = _mapping(raw, "La raíz")
    if root.get("version") != 1:
        raise ConfigError("version debe ser 1.")

    params = _extract_params(root)
    ov = overrides or {}

    origin = _mapping(root.get("origen", {}), "origen")
    postgres = origin.get("postgres") if isinstance(origin.get("postgres"), dict) else {}
    coverage = origin.get("cobertura") if isinstance(origin.get("cobertura"), dict) else {}

    url_env = str(postgres.get("url_env", "FASE2_DATABASE_URL"))
    if not ENV_RE.fullmatch(url_env):
        raise ConfigError("origen.postgres.url_env debe ser un nombre de variable en MAYÚSCULAS.")
    schema = str(postgres.get("esquema", "farmacia"))
    if not IDENT_RE.fullmatch(schema):
        raise ConfigError(f"origen.postgres.esquema inválido: {schema!r}")

    csv_dir_raw = ov.get("csv_dir") or params.get("csv_dir") or (
        origin.get("csv", {}).get("directorio") if isinstance(origin.get("csv"), dict) else None
    )
    if csv_dir_raw:
        csv_dir = Path(str(csv_dir_raw))
        if not csv_dir.is_absolute():
            csv_dir = (cfg_path.parent / csv_dir).resolve()
        source_mode = "csv"
    else:
        csv_dir = None
        source_mode = "postgres"

    timezone = str(os.environ.get("ROBOTIN_ZONA_HORARIA") or root.get("zona_horaria") or "America/Guatemala")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"zona_horaria desconocida: {timezone}") from None

    cutoff_raw = ov.get("fecha_corte") or os.environ.get("ROBOTIN_FECHA_CORTE") or root.get("fecha_corte")
    if cutoff_raw is None:
        raise ConfigError("fecha_corte es obligatoria.")
    cutoff = _parse_date(cutoff_raw, "fecha_corte")

    run_id = str(
        ov.get("run_id")
        or os.environ.get("ROBOTIN_RUN_ID")
        or params.get("run_id")
        or root.get("run_id")
        or f"abandono-{cutoff.isoformat()}"
    )
    version_modelo = str(
        ov.get("version_modelo")
        or params.get("version_modelo")
        or params.get("modelo_version")
        or f"abandono-v1.0.0-{cutoff.strftime('%Y%m%d')}"
    )
    es_fixture = _infer_es_fixture(root, params)
    if ov.get("es_fixture") is not None:
        es_fixture = bool(ov["es_fixture"])

    horizon_days = int(
        ov.get("horizonte_dias")
        if ov.get("horizonte_dias") is not None
        else params.get("horizonte_dias", params.get("dias_abandono", 60))
    )
    if horizon_days <= 0:
        raise ConfigError("horizonte_dias debe ser un entero positivo.")

    feature_window_days = int(params.get("ventana_features_dias", 90))
    if feature_window_days < 2:
        raise ConfigError("ventana_features_dias debe ser >= 2.")

    baseline_recency_days = int(params.get("regla_base_dias", params.get("baseline_recencia_dias", 45)))
    if baseline_recency_days < 0:
        raise ConfigError("regla_base_dias debe ser >= 0.")

    cortes_cfg = params.get("cortes", {}) if isinstance(params.get("cortes"), dict) else {}
    cutoffs_mode = str(cortes_cfg.get("modo", params.get("modo_cortes", "auto"))).lower()
    if cutoffs_mode not in {"auto", "explicit"}:
        raise ConfigError("cortes.modo debe ser 'auto' o 'explicit'.")
    cutoff_step_days = int(cortes_cfg.get("paso_dias", params.get("paso_cortes_dias", 30)))
    if cutoff_step_days <= 0:
        raise ConfigError("cortes.paso_dias debe ser positivo.")

    train_cutoffs_raw = cortes_cfg.get("entrenamiento", params.get("cortes_entrenamiento"))
    train_cutoffs = tuple(_parse_date(x, "cortes.entrenamiento") for x in (train_cutoffs_raw or []))
    val_cutoff = _parse_optional_date(
        cortes_cfg.get("validacion", params.get("corte_validacion")),
        "cortes.validacion",
    )
    test_cutoff = _parse_optional_date(
        cortes_cfg.get("prueba", params.get("corte_prueba")),
        "cortes.prueba",
    )
    prod_cutoff = _parse_optional_date(
        cortes_cfg.get("produccion", params.get("corte_produccion")),
        "cortes.produccion",
    ) or cutoff

    max_obs = _parse_optional_date(
        params.get("fecha_max_observada") or coverage.get("fin"),
        "origen.cobertura.fin",
    )

    classifier = str(ov.get("clasificador") or params.get("clasificador") or "auto").lower()
    if classifier not in VALID_CLASSIFIERS:
        raise ConfigError(f"clasificador inválido: {classifier!r}. Opciones: {', '.join(VALID_CLASSIFIERS)}.")

    raw_threshold = ov.get("umbral") if ov.get("umbral") is not None else params.get("umbral", "auto")
    if isinstance(raw_threshold, str) and raw_threshold.strip().lower() == "auto":
        threshold_mode = "auto"
        fixed_threshold = None
    else:
        try:
            thr_val = float(raw_threshold)
        except (TypeError, ValueError):
            raise ConfigError("umbral debe ser 'auto' o un número en (0, 1).") from None
        if not (0.0 < thr_val < 1.0):
            raise ConfigError(f"umbral debe estar en (0, 1); recibido: {thr_val}.")
        threshold_mode = "fixed"
        fixed_threshold = thr_val

    costos_cfg = params.get("costos", {}) if isinstance(params.get("costos"), dict) else {}
    contact_cost = float(costos_cfg.get("costo_contacto", 15.0))
    churn_loss = float(costos_cfg.get("perdida_abandono", 120.0))
    rescue_rate = float(costos_cfg.get("tasa_rescate", 0.35))
    currency = str(costos_cfg.get("moneda", "Q"))
    min_recall_raw = costos_cfg.get("recall_minimo")
    min_recall = float(min_recall_raw) if min_recall_raw is not None else None
    if contact_cost < 0 or churn_loss <= 0 or not (0.0 < rescue_rate <= 1.0):
        raise ConfigError("costos inválidos: costo_contacto >= 0, perdida_abandono > 0 y tasa_rescate en (0, 1].")

    parity_tolerance = float(params.get("tolerancia_paridad", 1e-5))
    if parity_tolerance <= 0:
        raise ConfigError("tolerancia_paridad debe ser > 0.")

    random_seed = int(params.get("semilla", 19))
    risk_segments_k = int(params.get("segmentos_retencion_k", 3))
    if risk_segments_k < 1:
        raise ConfigError("segmentos_retencion_k debe ser >= 1.")
    if prod_cutoff > cutoff:
        raise ConfigError("cortes.produccion no puede ser posterior a fecha_corte.")

    salida_raw = (
        ov.get("salida")
        or params.get("output_models_dir")
        or (root.get("salida", {}).get("directorio") if isinstance(root.get("salida"), dict) else None)
        or "models/abandono"
    )
    output_dir = Path(str(salida_raw))
    if not output_dir.is_absolute():
        output_dir = output_dir.resolve()

    reports_raw = ov.get("reports_dir") or params.get("output_reports_dir")
    if reports_raw:
        reports_dir: Path | None = Path(str(reports_raw))
        if not reports_dir.is_absolute():
            reports_dir = reports_dir.resolve()
    else:
        reports_dir = None

    return ChurnConfig(
        path=cfg_path,
        source_mode=source_mode,
        url_env=url_env,
        schema=schema,
        csv_dir=csv_dir,
        cutoff=cutoff,
        timezone=timezone,
        run_id=run_id,
        version_modelo=version_modelo,
        es_fixture=es_fixture,
        horizon_days=horizon_days,
        feature_window_days=feature_window_days,
        baseline_recency_days=baseline_recency_days,
        cutoffs_mode=cutoffs_mode,
        cutoff_step_days=cutoff_step_days,
        train_cutoffs=train_cutoffs,
        val_cutoff=val_cutoff,
        test_cutoff=test_cutoff,
        prod_cutoff=prod_cutoff,
        max_observed_date=max_obs,
        classifier=classifier,
        threshold_mode=threshold_mode,
        fixed_threshold=fixed_threshold,
        random_seed=random_seed,
        contact_cost=contact_cost,
        churn_loss=churn_loss,
        rescue_rate=rescue_rate,
        currency=currency,
        min_recall=min_recall,
        parity_tolerance=parity_tolerance,
        output_dir=output_dir,
        reports_dir=reports_dir,
        risk_segments_k=risk_segments_k,
        raw_params=params,
    )
