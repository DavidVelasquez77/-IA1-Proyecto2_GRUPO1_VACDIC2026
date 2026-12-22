"""Carga y validación de configuración para fase2/compras sin secretos en Git (#32)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ConfigError(ValueError):
    """Error de configuración controlada del módulo de órdenes de compra."""


@dataclass(frozen=True)
class PurchasesConfig:
    path: Path | None
    source_mode: str  # "csv" | "sql_dump" | "postgres"
    url_env: str
    schema: str
    pronostico_csv: Path
    compras_estado_csv: Path | None
    csv_dir: Path | None
    sql_dump: Path | None
    proveedores_csv: Path | None
    cutoff: date | None
    timezone: str
    run_id: str
    compras_version: str
    es_fixture: bool
    output_dir: Path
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


def _parse_optional_date(value: Any, label: str) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not DATE_RE.fullmatch(text):
        raise ConfigError(f"{label} debe tener formato YYYY-MM-DD (recibido: {value!r}).")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ConfigError(f"{label} no es una fecha válida: {exc}") from None


def _resolve_relative(base_dir: Path, raw_path: str | Path) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    cwd_candidate = (Path.cwd() / candidate).resolve()
    if cwd_candidate.exists():
        return cwd_candidate
    cfg_candidate = (base_dir / candidate).resolve()
    if cfg_candidate.exists():
        return cfg_candidate
    return cwd_candidate


def _extract_stage_and_params(root: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    etapas = root.get("etapas")
    if isinstance(etapas, dict) and isinstance(etapas.get("compras"), dict):
        stage_cfg = dict(etapas["compras"])
        params = stage_cfg.get("parametros")
        return stage_cfg, dict(params) if isinstance(params, dict) else {}
    if isinstance(root.get("compras_orden"), dict):
        return {}, dict(root["compras_orden"])
    if isinstance(root.get("compras"), dict):
        return {}, dict(root["compras"])
    return {}, {}


def _infer_es_fixture(root: dict[str, Any], params: dict[str, Any]) -> bool:
    if "es_fixture" in params and isinstance(params["es_fixture"], bool):
        return params["es_fixture"]
    etapas = root.get("etapas")
    if isinstance(etapas, dict) and etapas:
        return any(
            isinstance(st, dict) and st.get("modo") == "simulada"
            for st in etapas.values()
        )
    return bool(root.get("es_fixture", False))


def _resolve_forecast_from_run_dir(run_dir: Path) -> tuple[Path, Path | None]:
    forecast_dir = run_dir / "pronostico"
    if not forecast_dir.is_dir():
        raise ConfigError(f"No existe la carpeta de pronóstico en el run_dir: {forecast_dir}")
    for candidate_name in ("pronostico_compras.csv", "pronostico-compras-ejemplo.csv"):
        candidate = forecast_dir / candidate_name
        if candidate.is_file():
            estado = forecast_dir / "compras_estado.csv"
            return candidate.resolve(), estado.resolve() if estado.is_file() else None
    matches = sorted(forecast_dir.glob("pronostico*compras*.csv"))
    if matches:
        estado = forecast_dir / "compras_estado.csv"
        return matches[0].resolve(), estado.resolve() if estado.is_file() else None
    raise ConfigError(f"No se encontró CSV de pronóstico de compras en {forecast_dir}")


def load_config(
    path: str | Path | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> PurchasesConfig:
    """Lee un YAML standalone, config.efectiva.yaml de fase2.pipeline o parámetros CLI."""
    ov = overrides or {}
    cfg_path: Path | None = None
    if path is not None:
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
        base_dir = cfg_path.parent
    else:
        if not ov.get("pronostico_csv") and not ov.get("run_dir"):
            raise ConfigError("Debes indicar --config o al menos --pronostico-csv.")
        root = {"version": 1, "origen": {}}
        base_dir = Path.cwd()

    stage_cfg, params = _extract_stage_and_params(root)
    origin = _mapping(root.get("origen", {}), "origen")
    postgres = origin.get("postgres") if isinstance(origin.get("postgres"), dict) else {}

    url_env = str(postgres.get("url_env", "FASE2_DATABASE_URL"))
    if not ENV_RE.fullmatch(url_env):
        raise ConfigError(f"url_env inválido: {url_env}")
    schema = str(postgres.get("esquema", "farmacia"))
    if not IDENT_RE.fullmatch(schema):
        raise ConfigError(f"esquema inválido: {schema}")

    tz_name = str(
        ov.get("zona_horaria")
        or os.environ.get("ROBOTIN_ZONA_HORARIA")
        or root.get("zona_horaria")
        or "America/Guatemala"
    )
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise ConfigError(f"Zona horaria inválida: {tz_name}") from None

    cutoff = _parse_optional_date(
        ov.get("fecha_corte")
        or os.environ.get("ROBOTIN_FECHA_CORTE")
        or params.get("fecha_corte")
        or root.get("fecha_corte"),
        "fecha_corte",
    )

    default_run_id = f"compras-{cutoff.strftime('%Y%m%d')}-001" if cutoff else "compras-manual-001"
    run_id = str(
        ov.get("run_id")
        or os.environ.get("ROBOTIN_RUN_ID")
        or params.get("run_id")
        or default_run_id
    ).strip()
    if not run_id:
        raise ConfigError("run_id no puede estar vacío.")

    compras_version = str(
        ov.get("version")
        or params.get("compras_version")
        or params.get("version_corrida")
        or "compras-v1.0.0"
    ).strip()
    if not compras_version:
        raise ConfigError("compras_version no puede estar vacío.")

    if "es_fixture" in ov and ov["es_fixture"] is not None:
        es_fixture = bool(ov["es_fixture"])
    else:
        es_fixture = _infer_es_fixture(root, params)

    run_dir_raw = ov.get("run_dir")
    run_dir = Path(run_dir_raw).resolve() if run_dir_raw else None
    uses_pg = bool(stage_cfg.get("usa_postgres", False))

    compras_estado_csv: Path | None = None
    if ov.get("pronostico_csv"):
        pronostico_csv = _resolve_relative(base_dir, str(ov["pronostico_csv"]))
        candidate_estado = pronostico_csv.parent / "compras_estado.csv"
        if candidate_estado.is_file():
            compras_estado_csv = candidate_estado.resolve()
    elif run_dir is not None:
        pronostico_csv, compras_estado_csv = _resolve_forecast_from_run_dir(run_dir)
    elif params.get("pronostico_csv"):
        pronostico_csv = _resolve_relative(base_dir, str(params["pronostico_csv"]))
        candidate_estado = pronostico_csv.parent / "compras_estado.csv"
        if candidate_estado.is_file():
            compras_estado_csv = candidate_estado.resolve()
    else:
        raise ConfigError("Falta pronostico_csv (indica --pronostico-csv, --run-dir o compras_orden.pronostico_csv).")

    if ov.get("proveedores_csv"):
        proveedores_csv: Path | None = _resolve_relative(base_dir, str(ov["proveedores_csv"]))
    elif params.get("proveedores_csv"):
        proveedores_csv = _resolve_relative(base_dir, str(params["proveedores_csv"]))
    else:
        proveedores_csv = None

    csv_dir: Path | None = None
    sql_dump: Path | None = None
    if ov.get("csv_dir"):
        csv_dir = _resolve_relative(base_dir, str(ov["csv_dir"]))
        source_mode = "csv"
    elif ov.get("sql_dump"):
        sql_dump = _resolve_relative(base_dir, str(ov["sql_dump"]))
        source_mode = "sql_dump"
    elif run_dir is not None and (run_dir / "limpieza" / "datos" / "producto.csv").is_file() and not (
        uses_pg and os.environ.get(url_env)
    ):
        csv_dir = (run_dir / "limpieza" / "datos").resolve()
        source_mode = "csv"
    elif origin.get("csv_dir"):
        csv_dir = _resolve_relative(base_dir, str(origin["csv_dir"]))
        source_mode = "csv"
    elif origin.get("sql_dump"):
        sql_dump = _resolve_relative(base_dir, str(origin["sql_dump"]))
        source_mode = "sql_dump"
    elif (
        origin.get("practica")
        and isinstance(origin["practica"], dict)
        and origin["practica"].get("directorio")
        and not os.environ.get(url_env)
    ):
        prac_dir = _resolve_relative(base_dir, str(origin["practica"]["directorio"]))
        if (prac_dir / "producto.csv").is_file():
            csv_dir = prac_dir
            source_mode = "csv"
        else:
            source_mode = "postgres"
    else:
        source_mode = "postgres"

    if ov.get("salida"):
        output_dir = Path(str(ov["salida"])).resolve()
    elif params.get("output_dir"):
        output_dir = _resolve_relative(base_dir, str(params["output_dir"]))
    elif run_dir is not None:
        output_dir = (run_dir / "compras").resolve()
    elif isinstance(root.get("salida"), dict) and root["salida"].get("directorio"):
        output_dir = _resolve_relative(base_dir, str(root["salida"]["directorio"]))
    else:
        output_dir = Path("salidas/compras").resolve()

    return PurchasesConfig(
        path=cfg_path,
        source_mode=source_mode,
        url_env=url_env,
        schema=schema,
        pronostico_csv=pronostico_csv,
        compras_estado_csv=compras_estado_csv,
        csv_dir=csv_dir,
        sql_dump=sql_dump,
        proveedores_csv=proveedores_csv,
        cutoff=cutoff,
        timezone=tz_name,
        run_id=run_id,
        compras_version=compras_version,
        es_fixture=es_fixture,
        output_dir=output_dir,
        raw_params=params,
    )
