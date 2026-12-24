"""Carga de configuración sin almacenar credenciales de PostgreSQL."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml


class ConfigError(ValueError):
    """La configuración no satisface el contrato del módulo."""


@dataclass(frozen=True)
class ForecastConfig:
    path: Path
    url_env: str
    schema: str
    coverage_start: date
    coverage_end: date
    sales_complete: bool
    inventory_available_asof_verified: bool
    cutoff: date
    timezone: str
    output_dir: Path
    horizon: int
    models: tuple[str, ...]
    selected_model: str
    baseline_fallback: bool
    min_history: int
    history_window: int
    folds: int
    fold_step: int
    ridge_alpha: float
    forest_trees: int
    forest_depth: int | None
    forest_seed: int
    break_window: int
    break_min_history: int
    break_relative: float
    break_min_units: float
    service_level: float
    lead_time_weeks: float
    min_sigma_errors: int
    sarima_order: tuple[int, int, int] = (1, 0, 0)
    sarima_seasonal_order: tuple[int, int, int, int] = (1, 0, 0, 52)
    sarima_min_cycles: int = 2
    sarima_maxiter: int = 50
    sarima_auto_min_common_n: int = 12
    sarima_auto_min_common_share: float = 0.5
    sarima_candidate_periods: tuple[int, ...] = (4, 13, 26, 52)
    sarima_candidate_validation_folds: int = 3
    sarima_candidate_min_improvement_pct: float = 10.0
    signals_path: Path | None = None

    def database_url(self) -> str:
        value = os.environ.get(self.url_env, "")
        if not value:
            raise ConfigError(f"Define la variable de entorno {self.url_env} con la conexión local de solo lectura")
        return value


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} debe ser un objeto YAML")
    return value


def _date(value: Any, label: str) -> date:
    try:
        parsed = value if isinstance(value, date) else date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ConfigError(f"{label} debe usar YYYY-MM-DD") from None
    return parsed


def _order(value: Any, label: str, length: int) -> tuple[int, ...]:
    if not isinstance(value, list) or len(value) != length:
        raise ConfigError(f"{label} debe ser una lista de {length} enteros no negativos")
    if any(isinstance(part, bool) or not isinstance(part, int) or part < 0 for part in value):
        raise ConfigError(f"{label} debe ser una lista de {length} enteros no negativos")
    return tuple(value)


def load_config(path: str | Path) -> ForecastConfig:
    config_path = Path(path).resolve()
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"No existe la configuración: {config_path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido: {exc}") from None
    root = _mapping(raw, "La raíz")
    if root.get("version") != 1:
        raise ConfigError("version debe ser 1")

    origin = _mapping(root.get("origen"), "origen")
    postgres = _mapping(origin.get("postgres"), "origen.postgres")
    coverage = _mapping(origin.get("cobertura"), "origen.cobertura")
    url_env = postgres.get("url_env")
    if not isinstance(url_env, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", url_env):
        raise ConfigError("origen.postgres.url_env debe ser un nombre de variable en mayúsculas")
    schema = postgres.get("esquema", "farmacia")
    if not isinstance(schema, str) or not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise ConfigError("origen.postgres.esquema no es un identificador válido")
    coverage_start = _date(coverage.get("inicio"), "origen.cobertura.inicio")
    coverage_end = _date(coverage.get("fin"), "origen.cobertura.fin")
    if coverage_start > coverage_end:
        raise ConfigError("origen.cobertura.inicio debe ser anterior a fin")
    sales_complete = coverage.get("ventas_completas")
    if not isinstance(sales_complete, bool):
        raise ConfigError("origen.cobertura.ventas_completas debe ser booleano explícito")
    inventory_verified = coverage.get("inventario_disponibilidad_verificada", False)
    if not isinstance(inventory_verified, bool):
        raise ConfigError("origen.cobertura.inventario_disponibilidad_verificada debe ser booleano")
    signals_value = coverage.get("senales_disponibilidad_csv")
    if signals_value is not None and (not isinstance(signals_value, str) or not signals_value.strip()):
        raise ConfigError("origen.cobertura.senales_disponibilidad_csv debe ser una ruta o null")

    cutoff = _date(root.get("fecha_corte"), "fecha_corte")
    timezone = root.get("zona_horaria")
    if not isinstance(timezone, str):
        raise ConfigError("zona_horaria es obligatoria")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"Zona horaria desconocida: {timezone}") from None
    if cutoff.weekday() != 6:
        raise ConfigError("fecha_corte debe ser domingo, según el contrato #17")

    forecast_raw = root.get("pronostico")
    if forecast_raw is None:
        pipeline_stages = root.get("etapas") or {}
        forecast_raw = pipeline_stages.get("pronostico", {}).get("parametros", {}) if isinstance(pipeline_stages, dict) else {}
    forecast = _mapping(forecast_raw, "pronostico")
    horizon = int(forecast.get("horizonte_semanas", 4))
    if horizon != 4:
        raise ConfigError("El contrato de #17 requiere horizonte_semanas: 4")
    models_value = forecast.get("modelos", ["ingenuo", "ridge", "bosque_aleatorio", "sarima"])
    required_models = {"ingenuo", "ridge", "bosque_aleatorio", "sarima"}
    if (not isinstance(models_value, list) or len(models_value) != len(required_models)
            or set(models_value) != required_models):
        raise ConfigError("modelos debe incluir ingenuo, ridge, bosque_aleatorio y sarima exactamente")
    selected = str(forecast.get("modelo_elegido", "auto"))
    if selected not in {"auto", *models_value}:
        raise ConfigError("modelo_elegido debe ser auto o uno de los modelos configurados")
    sarima = _mapping(forecast.get("sarima", {}), "pronostico.sarima")
    sarima_order = _order(sarima.get("orden", [1, 0, 0]), "pronostico.sarima.orden", 3)
    seasonal_order = _order(
        sarima.get("orden_estacional", [1, 0, 0, 52]),
        "pronostico.sarima.orden_estacional", 4,
    )
    if seasonal_order[3] < 2 or not any(seasonal_order[:3]):
        raise ConfigError("pronostico.sarima.orden_estacional debe incluir P, D o Q y un periodo s >= 2")
    sarima_min_cycles = sarima.get("ciclos_estacionales_minimos", 2)
    sarima_maxiter = sarima.get("iteraciones_maximas", 50)
    sarima_auto_min_n = sarima.get("seleccion_min_n_comun", 12)
    sarima_auto_min_share = sarima.get("seleccion_min_proporcion_comun", 0.5)
    candidate_periods_value = sarima.get("periodos_candidatos", [4, 13, 26, 52])
    candidate_folds = sarima.get("cortes_validacion_interna", 3)
    candidate_min_improvement = sarima.get("mejora_minima_temporal_pct", 10.0)
    if (isinstance(sarima_min_cycles, bool) or not isinstance(sarima_min_cycles, int)
            or sarima_min_cycles < 2):
        raise ConfigError("pronostico.sarima.ciclos_estacionales_minimos debe ser un entero >= 2")
    if isinstance(sarima_maxiter, bool) or not isinstance(sarima_maxiter, int) or not 10 <= sarima_maxiter <= 500:
        raise ConfigError("pronostico.sarima.iteraciones_maximas debe ser un entero entre 10 y 500")
    if isinstance(sarima_auto_min_n, bool) or not isinstance(sarima_auto_min_n, int) or sarima_auto_min_n < 1:
        raise ConfigError("pronostico.sarima.seleccion_min_n_comun debe ser un entero positivo")
    try:
        if isinstance(sarima_auto_min_share, bool):
            raise ValueError
        sarima_auto_min_share = float(sarima_auto_min_share)
    except (TypeError, ValueError):
        raise ConfigError("pronostico.sarima.seleccion_min_proporcion_comun debe estar entre 0 y 1") from None
    if not 0 < sarima_auto_min_share <= 1:
        raise ConfigError("pronostico.sarima.seleccion_min_proporcion_comun debe estar entre 0 y 1")
    if (not isinstance(candidate_periods_value, list) or not candidate_periods_value
            or any(isinstance(value, bool) or not isinstance(value, int) or value < horizon
                   for value in candidate_periods_value)
            or len(set(candidate_periods_value)) != len(candidate_periods_value)):
        raise ConfigError("pronostico.sarima.periodos_candidatos debe ser una lista de periodos únicos >= horizonte")
    candidate_periods = tuple(sorted(candidate_periods_value))
    if seasonal_order[3] not in candidate_periods:
        candidate_periods = tuple(sorted((*candidate_periods, seasonal_order[3])))
    if isinstance(candidate_folds, bool) or not isinstance(candidate_folds, int) or candidate_folds < 2:
        raise ConfigError("pronostico.sarima.cortes_validacion_interna debe ser un entero >= 2")
    try:
        candidate_min_improvement = float(candidate_min_improvement)
    except (TypeError, ValueError):
        raise ConfigError("pronostico.sarima.mejora_minima_temporal_pct debe estar entre 0 y 100") from None
    if not 0 < candidate_min_improvement <= 100:
        raise ConfigError("pronostico.sarima.mejora_minima_temporal_pct debe estar entre 0 y 100")
    forest = _mapping(forecast.get("bosque", {}), "pronostico.bosque")
    break_cfg = _mapping(root.get("quiebres", {}), "quiebres")
    buys = _mapping(root.get("compras", {}), "compras")
    service_level = float(buys.get("nivel_servicio", 0.95))
    lead_time = float(buys.get("plazo_reposicion_semanas", 2))
    if not 0.5 < service_level < 0.999 or lead_time <= 0:
        raise ConfigError("nivel_servicio debe estar entre 0.5 y 0.999 y plazo debe ser positivo")

    output = _mapping(root.get("salida"), "salida")
    output_value = output.get("directorio")
    if not isinstance(output_value, str) or not output_value:
        raise ConfigError("salida.directorio es obligatorio")
    return ForecastConfig(
        path=config_path,
        url_env=url_env,
        schema=schema,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        sales_complete=sales_complete,
        inventory_available_asof_verified=inventory_verified,
        signals_path=Path(signals_value).resolve() if signals_value else None,
        cutoff=cutoff,
        timezone=timezone,
        output_dir=Path(output_value).resolve(),
        horizon=horizon,
        models=tuple(models_value),
        selected_model=selected,
        baseline_fallback=bool(forecast.get("respaldo_ingenuo", False)),
        min_history=int(forecast.get("historia_minima_semanas", 12)),
        history_window=int(forecast.get("ventana_historia_semanas", 26)),
        folds=int(forecast.get("cortes_temporales", 4)),
        fold_step=int(forecast.get("paso_cortes_semanas", 4)),
        ridge_alpha=float(forecast.get("ridge_alpha", 10)),
        forest_trees=int(forest.get("arboles", 50)),
        forest_depth=forest.get("profundidad_maxima", 8),
        forest_seed=int(forest.get("semilla", 23)),
        break_window=int(break_cfg.get("ventana_semanas", 8)),
        break_min_history=int(break_cfg.get("historia_minima", 6)),
        break_relative=float(break_cfg.get("cambio_relativo", 0.3)),
        break_min_units=float(break_cfg.get("cambio_minimo_unidades", 3)),
        service_level=service_level,
        lead_time_weeks=lead_time,
        min_sigma_errors=int(buys.get("minimo_errores_sigma", 2)),
        sarima_order=sarima_order,
        sarima_seasonal_order=seasonal_order,
        sarima_min_cycles=sarima_min_cycles,
        sarima_maxiter=sarima_maxiter,
        sarima_auto_min_common_n=sarima_auto_min_n,
        sarima_auto_min_common_share=sarima_auto_min_share,
        sarima_candidate_periods=candidate_periods,
        sarima_candidate_validation_folds=candidate_folds,
        sarima_candidate_min_improvement_pct=candidate_min_improvement,
    )
