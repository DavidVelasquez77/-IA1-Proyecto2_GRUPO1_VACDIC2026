"""Carga y validación de la configuración del pipeline (contracts/pipeline.md §3)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_SOURCE = 3
EXIT_STAGE = 4
EXIT_OUTPUT = 5

MODES = {"real", "simulada"}
STAGE_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_STAGES = {"paquete", "paquete_tmp", "logs", "empaquetar"}
IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class PipelineError(Exception):
    """Error controlado con el código de salida del contrato."""

    def __init__(self, message: str, exit_code: int, etapa: str | None = None) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.etapa = etapa


class ConfigError(PipelineError):
    def __init__(self, message: str) -> None:
        super().__init__(message, EXIT_CONFIG)


class SourceError(PipelineError):
    def __init__(self, message: str) -> None:
        super().__init__(message, EXIT_SOURCE)


@dataclass(frozen=True)
class Stage:
    nombre: str
    modo: str
    depende_de: tuple[str, ...]
    salidas_obligatorias: tuple[str, ...]
    comando: tuple[str, ...] = ()
    fixture_dir: Path | None = None
    usa_postgres: bool = False
    timeout_s: int | None = None
    parametros: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    path: Path
    raw: dict[str, Any]
    url_env: str | None
    esquema: str
    tablas: tuple[str, ...]
    practica_dir: Path | None
    formatos_fecha: tuple[str, ...]
    salida_dir: Path
    fecha_corte: date
    zona_horaria: str
    etapas: tuple[Stage, ...]

    def stage(self, nombre: str) -> Stage:
        for stage in self.etapas:
            if stage.nombre == nombre:
                return stage
        raise KeyError(nombre)

    @property
    def usa_postgres(self) -> bool:
        return any(stage.usa_postgres for stage in self.etapas)


def _require(mapping: Any, key: str, label: str) -> Any:
    if not isinstance(mapping, dict) or key not in mapping or mapping[key] in (None, ""):
        raise ConfigError(f"Falta el campo obligatorio '{label}'")
    return mapping[key]


def _str_list(value: Any, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ConfigError(f"'{label}' debe ser una lista de textos")
    return tuple(value)


def _parse_stage(nombre: Any, data: Any) -> Stage:
    if not isinstance(nombre, str) or not STAGE_NAME.fullmatch(nombre):
        raise ConfigError(f"Nombre de etapa inválido: {nombre!r}")
    if nombre in RESERVED_STAGES:
        raise ConfigError(f"'{nombre}' es un nombre reservado por el runner")
    if not isinstance(data, dict):
        raise ConfigError(f"La etapa '{nombre}' debe ser un mapping")
    modo = _require(data, "modo", f"etapas.{nombre}.modo")
    if modo not in MODES:
        raise ConfigError(f"etapas.{nombre}.modo debe ser 'real' o 'simulada'")
    if "salidas_obligatorias" not in data:
        raise ConfigError(f"Falta el campo obligatorio 'etapas.{nombre}.salidas_obligatorias'")
    salidas = _str_list(data.get("salidas_obligatorias"), f"etapas.{nombre}.salidas_obligatorias")
    for salida in salidas:
        if Path(salida).is_absolute() or ".." in Path(salida).parts:
            raise ConfigError(f"etapas.{nombre}: la salida '{salida}' debe ser relativa a la carpeta de la etapa")
    parametros = data.get("parametros") or {}
    if not isinstance(parametros, dict):
        raise ConfigError(f"etapas.{nombre}.parametros debe ser un mapping")
    timeout = data.get("timeout_s")
    if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
        raise ConfigError(f"etapas.{nombre}.timeout_s debe ser un entero positivo")
    usa_postgres = data.get("usa_postgres", False)
    if not isinstance(usa_postgres, bool):
        raise ConfigError(f"etapas.{nombre}.usa_postgres debe ser booleano")

    comando: tuple[str, ...] = ()
    fixture_dir: Path | None = None
    if modo == "real":
        comando = _str_list(_require(data, "comando", f"etapas.{nombre}.comando"), f"etapas.{nombre}.comando")
        if not comando:
            raise ConfigError(f"etapas.{nombre}.comando no puede estar vacío")
    else:
        fixture_dir = Path(str(_require(data, "fixture_dir", f"etapas.{nombre}.fixture_dir"))).resolve()
        if not fixture_dir.is_dir():
            raise ConfigError(f"etapas.{nombre}.fixture_dir no existe: {fixture_dir}")
        usa_postgres = False  # Una etapa simulada nunca abre la base.
    return Stage(
        nombre=nombre,
        modo=modo,
        depende_de=_str_list(data.get("depende_de"), f"etapas.{nombre}.depende_de"),
        salidas_obligatorias=salidas,
        comando=comando,
        fixture_dir=fixture_dir,
        usa_postgres=usa_postgres,
        timeout_s=timeout,
        parametros=parametros,
    )


def _check_dependencies(etapas: tuple[Stage, ...]) -> None:
    names = [stage.nombre for stage in etapas]
    seen: set[str] = set()
    for stage in etapas:
        for dep in stage.depende_de:
            if dep not in names:
                raise ConfigError(f"La etapa '{stage.nombre}' depende de '{dep}', que no está declarada")
            if dep not in seen:
                # El orden del archivo es el orden de ejecución: una dependencia
                # debe aparecer antes (por ejemplo, pronostico antes de compras).
                raise ConfigError(f"La etapa '{stage.nombre}' debe declararse después de '{dep}'")
        seen.add(stage.nombre)


def load_config(path: str | Path) -> Config:
    """Lee el YAML y valida campos, tipos, rutas y dependencias. No abre la base."""
    config_path = Path(path)
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"No existe el archivo de configuración: {config_path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido en {config_path}: {exc}") from None
    if not isinstance(raw, dict):
        raise ConfigError("La raíz de la configuración debe ser un mapping")

    if _require(raw, "version", "version") != 1:
        raise ConfigError("Versión de configuración no soportada; se espera version: 1")

    origen = _require(raw, "origen", "origen")
    postgres = _require(origen, "postgres", "origen.postgres")
    practica = _require(origen, "practica", "origen.practica")
    url_env = _require(postgres, "url_env", "origen.postgres.url_env")
    if not isinstance(url_env, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", url_env):
        raise ConfigError("origen.postgres.url_env debe ser el nombre de una variable de entorno")
    esquema = str(postgres.get("esquema", "farmacia"))
    tablas = _str_list(postgres.get("tablas"), "origen.postgres.tablas")
    for nombre in (esquema, *tablas):
        if not IDENT.fullmatch(nombre):
            raise ConfigError(f"Identificador de PostgreSQL inválido: {nombre!r}")
    practica_dir = Path(str(_require(practica, "directorio", "origen.practica.directorio"))).resolve()
    formatos = _str_list(practica.get("formatos_fecha"), "origen.practica.formatos_fecha")

    salida_dir = Path(str(_require(_require(raw, "salida", "salida"), "directorio", "salida.directorio"))).resolve()

    fecha_raw = _require(raw, "fecha_corte", "fecha_corte")
    try:
        fecha_corte = fecha_raw if isinstance(fecha_raw, date) else date.fromisoformat(str(fecha_raw))
    except ValueError:
        raise ConfigError("fecha_corte debe tener el formato YYYY-MM-DD") from None

    zona = _require(raw, "zona_horaria", "zona_horaria")
    try:
        ZoneInfo(str(zona))
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"zona_horaria desconocida: {zona}") from None

    etapas_raw = _require(raw, "etapas", "etapas")
    if not isinstance(etapas_raw, dict) or not etapas_raw:
        raise ConfigError("'etapas' debe ser un mapping con al menos una etapa")
    etapas = tuple(_parse_stage(nombre, data) for nombre, data in etapas_raw.items())
    _check_dependencies(etapas)

    return Config(
        path=config_path,
        raw=raw,
        url_env=url_env,
        esquema=esquema,
        tablas=tablas,
        practica_dir=practica_dir,
        formatos_fecha=formatos,
        salida_dir=salida_dir,
        fecha_corte=fecha_corte,
        zona_horaria=str(zona),
        etapas=etapas,
    )


def check_sources(config: Config, connect=None) -> dict[str, Any]:
    """Comprueba fuentes y destino. Devuelve el origen sin secretos para run.json."""
    origen: dict[str, Any] = {}
    if config.practica_dir is not None:
        if not config.practica_dir.is_dir():
            raise SourceError(f"No existe la carpeta de práctica: {config.practica_dir}")
        origen["practica"] = {"directorio": str(config.practica_dir)}

    try:
        config.salida_dir.mkdir(parents=True, exist_ok=True)
        probe = config.salida_dir / ".escritura"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise ConfigError(f"No se puede escribir en salida.directorio ({config.salida_dir}): {exc.strerror}") from None

    if config.usa_postgres:
        url = os.environ.get(config.url_env or "")
        if not url:
            raise SourceError(f"La variable de entorno {config.url_env} no está definida")
        parts = urlsplit(url)
        leidas: dict[str, int] = {}
        if connect is None:
            try:
                import psycopg
            except ImportError:
                raise SourceError("Falta el paquete psycopg para leer PostgreSQL (requirements-fase2.txt)") from None
            connect = psycopg.connect
        try:
            with connect(url, connect_timeout=10) as conn:
                with conn.cursor() as cur:
                    cur.execute("SET TRANSACTION READ ONLY")
                    if config.tablas:
                        # Identificadores ya validados con IDENT: se pueden citar sin riesgo.
                        for tabla in config.tablas:
                            cur.execute(f'SELECT count(*) FROM "{config.esquema}"."{tabla}"')
                            leidas[tabla] = int(cur.fetchone()[0])
                    else:
                        cur.execute(
                            "SELECT count(*) FROM information_schema.tables WHERE table_schema = %s",
                            (config.esquema,),
                        )
                        if not cur.fetchone()[0]:
                            raise SourceError(f"El esquema '{config.esquema}' no tiene tablas legibles")
        except SourceError:
            raise
        except Exception as exc:  # noqa: BLE001 - nunca se muestra la URL
            raise SourceError(f"No se pudo leer PostgreSQL en {parts.hostname}: {type(exc).__name__}") from None
        origen["postgres"] = {
            "host": parts.hostname,
            "base": parts.path.lstrip("/") or None,
            "leido_en": datetime.now(ZoneInfo(config.zona_horaria)).replace(microsecond=0).isoformat(),
            "tablas": leidas,
        }
    return origen


def validate_run_id(run_id: str) -> str:
    if not RUN_ID.fullmatch(run_id):
        raise ConfigError("--run-id solo admite letras, números, punto, guion y guion bajo")
    return run_id
