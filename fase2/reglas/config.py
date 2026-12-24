"""Carga y validación de configuración para fase2/reglas sin secretos en Git."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

VALID_ALGORITHMS = ("fpgrowth", "apriori")
IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ConfigError(ValueError):
    """Error de configuración controlada del módulo de reglas de asociación."""


@dataclass(frozen=True)
class RulesConfig:
    path: Path
    source_mode: str  # "csv" | "sql_dump" | "postgres"
    url_env: str
    schema: str
    csv_dir: Path | None
    sql_dump: Path | None
    cutoff: date
    timezone: str
    eval_weeks: int
    run_id: str
    reglas_version: str
    schema_version: str
    es_fixture: bool
    algorithm: str
    min_support: float
    min_confidence: float
    min_lift: float
    max_len: int | None
    top_k: int
    output_dir: Path
    reports_dir: Path | None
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


def _extract_stage_and_params(root: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if isinstance(root.get("reglas"), dict):
        return {}, dict(root["reglas"])
    etapas = root.get("etapas")
    if isinstance(etapas, dict) and isinstance(etapas.get("reglas"), dict):
        stage_cfg = dict(etapas["reglas"])
        params = stage_cfg.get("parametros")
        return stage_cfg, dict(params) if isinstance(params, dict) else {}
    return {}, {}


def load_config(
    path: str | Path,
    *,
    overrides: dict[str, Any] | None = None,
) -> RulesConfig:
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

    stage_cfg, params = _extract_stage_and_params(root)
    ov = overrides or {}
    base_dir = cfg_path.parent

    origin = _mapping(root.get("origen", {}), "origen")
    postgres = origin.get("postgres") if isinstance(origin.get("postgres"), dict) else {}

    url_env = str(postgres.get("url_env", "FASE2_DATABASE_URL"))
    if not ENV_RE.fullmatch(url_env):
        raise ConfigError(f"url_env inválido: {url_env}")
    schema = str(postgres.get("esquema", "farmacia"))
    if not IDENT_RE.fullmatch(schema):
        raise ConfigError(f"esquema inválido: {schema}")

    tz_name = str(ov.get("zona_horaria") or os.environ.get("ROBOTIN_ZONA_HORARIA") or root.get("zona_horaria") or "America/Guatemala")
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise ConfigError(f"Zona horaria inválida: {tz_name}") from None

    cutoff = _parse_date(
        ov.get("fecha_corte") or os.environ.get("ROBOTIN_FECHA_CORTE") or params.get("fecha_corte") or root.get("fecha_corte"),
        "fecha_corte",
    )

    eval_weeks_raw = ov.get("semanas_evaluacion", params.get("semanas_evaluacion", 4))
    if eval_weeks_raw in (None, "", "null"):
        eval_weeks = 4
    else:
        try:
            eval_weeks = int(eval_weeks_raw)
        except (TypeError, ValueError):
            raise ConfigError(f"semanas_evaluacion inválido: {eval_weeks_raw!r}") from None
        if eval_weeks < 1:
            raise ConfigError("semanas_evaluacion debe ser >= 1 o null.")

    run_id = str(ov.get("run_id") or os.environ.get("ROBOTIN_RUN_ID") or params.get("run_id") or f"reglas-{cutoff.strftime('%Y%m%d')}-001").strip()
    if not run_id:
        raise ConfigError("run_id no puede estar vacío.")

    reglas_version = str(ov.get("reglas_version") or params.get("reglas_version") or "reglas-v1.0.0").strip()
    schema_version = str(params.get("schema_version") or "1.0.0").strip()

    if "es_fixture" in ov and ov["es_fixture"] is not None:
        es_fixture = bool(ov["es_fixture"])
    else:
        es_fixture = _infer_es_fixture(root, params)

    algorithm = str(ov.get("algoritmo") or params.get("algoritmo") or "fpgrowth").strip().lower()
    if algorithm not in VALID_ALGORITHMS:
        raise ConfigError(f"algoritmo debe ser uno de {VALID_ALGORITHMS}; recibido: {algorithm!r}")

    min_support = float(ov.get("min_support", params.get("min_support", 0.01)))
    if not (0.0 < min_support <= 1.0):
        raise ConfigError("min_support debe estar en (0, 1].")

    min_confidence = float(ov.get("min_confidence", params.get("min_confidence", 0.2)))
    if not (0.0 < min_confidence <= 1.0):
        raise ConfigError("min_confidence debe estar en (0, 1].")

    min_lift = float(ov.get("min_lift", params.get("min_lift", 1.0)))
    if min_lift < 1.0:
        raise ConfigError("min_lift debe ser >= 1.0 (reglas con lift <= 1.0 siempre se descartan).")

    max_len_raw = ov.get("max_len", params.get("max_len", 3))
    if max_len_raw in (None, "", "null"):
        max_len: int | None = None
    else:
        max_len = int(max_len_raw)
        if max_len < 2:
            raise ConfigError("max_len debe ser >= 2 o null.")

    top_k = int(ov.get("top_k", params.get("top_k", 5)))
    if top_k < 1 or top_k > 20:
        raise ConfigError("top_k debe estar entre 1 y 20.")

    # Resolución de origen de datos sin acoplamiento duro a #22:
    # 1) --csv-dir explícito
    # 2) --sql-dump explícito
    # 3) --run-dir con salida de limpieza (<run_dir>/limpieza/datos), salvo usa_postgres=true con URL definida
    # 4) origen.csv_dir / origen.sql_dump en YAML
    # 5) PostgreSQL read-only vía url_env
    csv_dir: Path | None = None
    sql_dump: Path | None = None
    run_dir_raw = ov.get("run_dir")
    run_dir = Path(run_dir_raw).resolve() if run_dir_raw else None
    uses_pg = bool(stage_cfg.get("usa_postgres", False))

    if ov.get("csv_dir"):
        csv_dir = Path(str(ov["csv_dir"])).resolve()
        source_mode = "csv"
    elif ov.get("sql_dump"):
        sql_dump = _resolve_relative(base_dir, str(ov["sql_dump"]))
        source_mode = "sql_dump"
    elif run_dir is not None and (run_dir / "limpieza" / "datos").is_dir() and not (uses_pg and os.environ.get(url_env)):
        csv_dir = (run_dir / "limpieza" / "datos").resolve()
        source_mode = "csv"
    elif origin.get("csv_dir"):
        csv_dir = _resolve_relative(base_dir, str(origin["csv_dir"]))
        source_mode = "csv"
    elif origin.get("sql_dump") and not os.environ.get(url_env):
        sql_dump = _resolve_relative(base_dir, str(origin["sql_dump"]))
        source_mode = "sql_dump"
    elif origin.get("practica") and isinstance(origin["practica"], dict) and origin["practica"].get("directorio") and not os.environ.get(url_env):
        prac_dir = _resolve_relative(base_dir, str(origin["practica"]["directorio"]))
        if (prac_dir / "venta.csv").is_file():
            csv_dir = prac_dir
            source_mode = "csv"
        else:
            source_mode = "postgres"
    else:
        source_mode = "postgres"

    if ov.get("salida"):
        output_dir = Path(str(ov["salida"])).resolve()
    elif params.get("output_models_dir"):
        output_dir = _resolve_relative(base_dir, str(params["output_models_dir"]))
    elif isinstance(root.get("salida"), dict) and root["salida"].get("directorio"):
        output_dir = _resolve_relative(base_dir, str(root["salida"]["directorio"]))
    else:
        output_dir = Path("salidas/reglas").resolve()

    if ov.get("reports_dir"):
        reports_dir: Path | None = Path(str(ov["reports_dir"])).resolve()
    elif params.get("output_reports_dir"):
        reports_dir = _resolve_relative(base_dir, str(params["output_reports_dir"]))
    elif run_dir is not None:
        reports_dir = output_dir / "reporte"
    else:
        reports_dir = Path("docs/fase-2/resultados/reglas").resolve()

    return RulesConfig(
        path=cfg_path,
        source_mode=source_mode,
        url_env=url_env,
        schema=schema,
        csv_dir=csv_dir,
        sql_dump=sql_dump,
        cutoff=cutoff,
        timezone=tz_name,
        eval_weeks=eval_weeks,
        run_id=run_id,
        reglas_version=reglas_version,
        schema_version=schema_version,
        es_fixture=es_fixture,
        algorithm=algorithm,
        min_support=min_support,
        min_confidence=min_confidence,
        min_lift=min_lift,
        max_len=max_len,
        top_k=top_k,
        output_dir=output_dir,
        reports_dir=reports_dir,
        raw_params=params,
    )
