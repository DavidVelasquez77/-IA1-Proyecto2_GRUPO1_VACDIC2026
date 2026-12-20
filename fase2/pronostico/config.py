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
    models_value = forecast.get("modelos", ["ingenuo", "ridge", "bosque_aleatorio"])
    if not isinstance(models_value, list) or set(models_value) != {"ingenuo", "ridge", "bosque_aleatorio"}:
        raise ConfigError("modelos debe incluir ingenuo, ridge y bosque_aleatorio exactamente")
    selected = str(forecast.get("modelo_elegido", "auto"))
    if selected not in {"auto", *models_value}:
        raise ConfigError("modelo_elegido debe ser auto o uno de los modelos configurados")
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
    )
