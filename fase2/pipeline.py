"""Runner local del pipeline de Fase 2 (contracts/pipeline.md).

Uso:
    python -m fase2.pipeline --config ruta/a/config.yaml [--run-id ID] [--solo a,b] [--validar]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from fase2.runner_config import (
    EXIT_OK,
    EXIT_OUTPUT,
    EXIT_STAGE,
    Config,
    ConfigError,
    PipelineError,
    Stage,
    check_sources,
    load_config,
    validate_run_id,
)
from fase2.validar_salidas import REPORTES, VALIDADORES

PACKAGE_FILES = {
    "abandono": ("model.onnx", "metrics.json"),
    "reglas": ("reglas.json", "metrics.json"),
}


def _now(config: Config) -> datetime:
    return datetime.now(ZoneInfo(config.zona_horaria)).replace(microsecond=0)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def new_run_id(config: Config) -> str:
    prefix = f"run-{_now(config):%Y%m%d}-"
    used = {p.name for p in config.salida_dir.glob(prefix + "*")} if config.salida_dir.is_dir() else set()
    for number in range(1, 1000):
        candidate = f"{prefix}{number:03d}"
        if candidate not in used:
            return candidate
    raise ConfigError("No quedan identificadores libres para hoy en salida.directorio")


def practica_files(config: Config) -> list[dict[str, Any]]:
    if config.practica_dir is None:
        return []
    archivos = []
    for path in sorted(config.practica_dir.glob("*.csv")):
        with path.open(encoding="utf-8", errors="replace", newline="") as handle:
            filas = max(sum(1 for _ in csv.reader(handle)) - 1, 0)
        archivos.append({"archivo": path.name, "sha256": _sha256(path), "filas": filas})
    return archivos


def select_stages(config: Config, solo: str | None) -> tuple[list[Stage], bool]:
    if not solo:
        return list(config.etapas), False
    names = [name.strip() for name in solo.split(",") if name.strip()]
    known = {stage.nombre for stage in config.etapas}
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ConfigError(f"--solo menciona etapas no declaradas: {', '.join(unknown)}")
    return [stage for stage in config.etapas if stage.nombre in names], True


def missing_outputs(stage: Stage, stage_dir: Path) -> list[str]:
    missing = []
    for pattern in stage.salidas_obligatorias:
        if any(ch in pattern for ch in "*?["):
            if not any(p.is_file() for p in stage_dir.glob(pattern)):
                missing.append(pattern)
        elif not (stage_dir / pattern).is_file():
            missing.append(pattern)
    return missing


def run_stage(stage: Stage, config: Config, run_dir: Path, run_id: str) -> tuple[int, str | None]:
    """Ejecuta una etapa. Devuelve (código del contrato, mensaje de error)."""
    stage_dir = run_dir / stage.nombre
    stage_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "logs" / f"{stage.nombre}.log"
    if stage.modo == "simulada":
        assert stage.fixture_dir is not None
        shutil.copytree(stage.fixture_dir, stage_dir, dirs_exist_ok=True)
        log_path.write_text(f"Etapa simulada: copia de {stage.fixture_dir}\n", encoding="utf-8")
    else:
        executable = sys.executable if stage.comando[0] == "python" else stage.comando[0]
        command = [executable, *stage.comando[1:], "--config", str(run_dir / "config.efectiva.yaml"),
                   "--run-dir", str(run_dir), "--salida", str(stage_dir)]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "ROBOTIN_RUN_ID": run_id,
               "ROBOTIN_FECHA_CORTE": config.fecha_corte.isoformat(),
               "ROBOTIN_ZONA_HORARIA": config.zona_horaria}
        with log_path.open("w", encoding="utf-8") as log:
            try:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=env,
                                        timeout=stage.timeout_s, check=False)
            except FileNotFoundError:
                return EXIT_STAGE, f"No se encontró el comando '{stage.comando[0]}'"
            except subprocess.TimeoutExpired:
                return EXIT_STAGE, f"Superó el tiempo límite de {stage.timeout_s} s"
        if result.returncode != 0:
            return EXIT_STAGE, f"Terminó con código {result.returncode}; ver logs/{stage.nombre}.log"
    missing = missing_outputs(stage, stage_dir)
    if missing:
        return EXIT_OUTPUT, f"Faltan salidas obligatorias: {', '.join(missing)}"
    validador = VALIDADORES.get(stage.nombre)
    if stage.modo == "real" and validador is not None:
        problemas = validador(stage_dir, config.fecha_corte)
        if problemas:
            return EXIT_OUTPUT, "Salida fuera de contrato: " + "; ".join(problemas)
    return EXIT_OK, None


def copy_reports(run_dir: Path, staging: Path, run_id: str, origen: dict[str, Any]) -> None:
    """Reportes de las etapas y registro de entradas, junto a los modelos y sin secretos."""
    reportes = staging / "reportes"
    reportes.mkdir(parents=True)
    indice: dict[str, Any] = {"run_id": run_id, "origen": origen, "archivos": {}}
    for etapa, nombres in REPORTES.items():
        for nombre in nombres:
            fuente = run_dir / etapa / nombre
            if fuente.is_file():
                (reportes / etapa).mkdir(exist_ok=True)
                shutil.copy2(fuente, reportes / etapa / nombre)
                indice["archivos"][f"{etapa}/{nombre}"] = _sha256(fuente)
    _write_json(reportes / "indice.json", indice)


def build_package(config: Config, run_dir: Path, run_id: str, real: set[str], es_fixture: bool,
                  origen: dict[str, Any] | None = None) -> Path:
    """Valida artefactos y publica paquete/models de forma atómica."""
    staging = run_dir / "paquete.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    models = staging / "models"
    artefactos: dict[str, Any] = {}
    for etapa, files in PACKAGE_FILES.items():
        source = run_dir / etapa
        for name in files:
            if not (source / name).is_file():
                raise PipelineError(f"Falta {etapa}/{name} para el paquete", EXIT_OUTPUT, "empaquetar")
        try:
            metrics = json.loads((source / "metrics.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raise PipelineError(f"{etapa}/metrics.json no es JSON válido", EXIT_OUTPUT, "empaquetar") from None
        if etapa in real:
            # Una etapa real debe declarar la misma corrida, corte y tipo (marketing.md §4.3).
            if (metrics.get("run_id") != run_id or metrics.get("fecha_corte") != config.fecha_corte.isoformat()
                    or metrics.get("es_fixture") is not es_fixture):
                raise PipelineError(f"{etapa}/metrics.json no coincide con run_id, fecha_corte o es_fixture",
                                    EXIT_OUTPUT, "empaquetar")
        (models / etapa).mkdir(parents=True)
        for name in files:
            shutil.copy2(source / name, models / etapa / name)
        version_key = "modelo_version" if etapa == "abandono" else "reglas_version"
        version = metrics.get(version_key) or metrics.get("version_modelo")
        entry: dict[str, Any] = {version_key: version, "sha256": {n: _sha256(models / etapa / n) for n in files}}
        if etapa == "abandono":
            entry.update(modelo="abandono/model.onnx", metrics="abandono/metrics.json")
        else:
            entry.update(reglas="reglas/reglas.json", metrics="reglas/metrics.json")
        artefactos[etapa] = entry
    _write_json(models / "manifest.json", {
        "schema_version": "1.0",
        "run_id": run_id,
        "fecha_corte": config.fecha_corte.isoformat(),
        "es_fixture": es_fixture,
        "generado_en": _now(config).isoformat(),
        "artefactos": artefactos,
    })
    copy_reports(run_dir, staging, run_id, origen or {})
    final = run_dir / "paquete"
    staging.replace(final)
    return final / "models"


def execute(config: Config, run_id: str, solo: str | None, origen: dict[str, Any]) -> int:
    stages, partial = select_stages(config, solo)
    selected = {s.nombre for s in stages}
    for stage in stages:
        outside = [dep for dep in stage.depende_de if dep not in selected]
        if outside:
            print(f"[pipeline] Aviso: '{stage.nombre}' depende de {', '.join(outside)}, que no se ejecuta en esta corrida",
                  file=sys.stderr)
    run_dir = config.salida_dir / run_id
    try:
        run_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise ConfigError(f"Ya existe la carpeta de la corrida {run_id}; use otro --run-id") from None
    (run_dir / "logs").mkdir()
    (run_dir / "config.efectiva.yaml").write_text(
        yaml.safe_dump(config.raw, allow_unicode=True, sort_keys=False), encoding="utf-8")

    started = time.monotonic()
    run: dict[str, Any] = {
        "run_id": run_id, "estado": "en_curso", "etapa_fallida": None,
        "fecha_corte": config.fecha_corte.isoformat(), "zona_horaria": config.zona_horaria,
        "inicio": _now(config).isoformat(), "fin": None, "duracion_s": None,
        "parcial": partial, "origen": origen, "etapas": [], "paquete": None,
    }
    run_json = run_dir / "run.json"
    _write_json(run_json, run)
    current: dict[str, str] = {}
    try:
        return _execute_stages(config, run_id, stages, partial, run, run_dir, started, current)
    except BaseException as exc:
        # Nunca dejar una corrida "en_curso": se marca fallida aunque el error sea inesperado.
        run["estado"] = "fallida"
        run["etapa_fallida"] = run["etapa_fallida"] or current.get("etapa") or "inicio"
        run["error"] = "Interrumpido" if isinstance(exc, KeyboardInterrupt) else f"{type(exc).__name__}: {exc}"
        run["fin"] = _now(config).isoformat()
        shutil.rmtree(run_dir / "paquete.tmp", ignore_errors=True)
        _write_json(run_json, run)
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"Error inesperado en la corrida {run_id}: {run['error']}", EXIT_STAGE) from exc


def _execute_stages(config: Config, run_id: str, stages: list[Stage], partial: bool,
                    run: dict[str, Any], run_dir: Path, started: float, current: dict[str, str]) -> int:
    run_json = run_dir / "run.json"
    if "practica" in run["origen"]:
        run["origen"]["practica"]["archivos"] = practica_files(config)
        _write_json(run_json, run)

    exit_code = EXIT_OK
    failed: set[str] = set()
    for stage in stages:
        entry: dict[str, Any] = {"nombre": stage.nombre, "modo": stage.modo}
        blocked = [dep for dep in stage.depende_de if dep in failed]
        if blocked:
            entry.update(estado="omitida", motivo=f"Depende de {', '.join(blocked)}, que falló")
            failed.add(stage.nombre)
        else:
            t0 = time.monotonic()
            current["etapa"] = stage.nombre
            code, error = run_stage(stage, config, run_dir, run_id)
            stage_dir = run_dir / stage.nombre
            entry.update(
                estado="completada" if code == EXIT_OK else "fallida",
                codigo_salida=code,
                duracion_s=round(time.monotonic() - t0, 2),
                archivos=sorted(str(p.relative_to(run_dir)) for p in stage_dir.rglob("*") if p.is_file()),
            )
            if error:
                entry["error"] = error
                failed.add(stage.nombre)
                if run["etapa_fallida"] is None:
                    run["etapa_fallida"] = stage.nombre
                    exit_code = code
                print(f"[pipeline] Etapa '{stage.nombre}' falló: {error}", file=sys.stderr)
            else:
                print(f"[pipeline] Etapa '{stage.nombre}' completada ({stage.modo})")
        run["etapas"].append(entry)
        _write_json(run_json, run)

    if exit_code == EXIT_OK and not partial:
        real = {s.nombre for s in stages if s.modo == "real"}
        # Basta una etapa simulada (incluida la limpieza) para que todo el paquete sea de prueba.
        es_fixture = config.raw.get("es_fixture") is True or any(s.modo == "simulada" for s in stages)
        current["etapa"] = "empaquetar"
        try:
            package = build_package(config, run_dir, run_id, real, es_fixture, run["origen"])
            run["etapas"].append({"nombre": "empaquetar", "modo": "real", "estado": "completada",
                                  "codigo_salida": EXIT_OK, "archivos": ["paquete/models/manifest.json"]})
            run["paquete"] = str(package.relative_to(run_dir))
        except PipelineError as exc:
            shutil.rmtree(run_dir / "paquete.tmp", ignore_errors=True)
            run["etapas"].append({"nombre": "empaquetar", "modo": "real", "estado": "fallida",
                                  "codigo_salida": exc.exit_code, "error": str(exc)})
            run["etapa_fallida"] = "empaquetar"
            exit_code = exc.exit_code
            print(f"[pipeline] Etapa 'empaquetar' falló: {exc}", file=sys.stderr)

    run["estado"] = "completada" if exit_code == EXIT_OK else "fallida"
    run["fin"] = _now(config).isoformat()
    run["duracion_s"] = round(time.monotonic() - started, 2)
    _write_json(run_json, run)
    resumen = run["paquete"] or ("sin paquete (corrida parcial)" if partial and exit_code == EXIT_OK else "sin paquete")
    print(f"[pipeline] Corrida {run_id}: {run['estado']} · {run_dir} · {resumen}")
    return exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m fase2.pipeline", description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="Archivo YAML de configuración")
    parser.add_argument("--run-id", help="Identificador de la corrida (por defecto run-AAAAMMDD-NNN)")
    parser.add_argument("--solo", help="Etapas a ejecutar, separadas por coma. No publica paquete")
    parser.add_argument("--validar", action="store_true", help="Solo valida configuración y fuentes")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        run_id = validate_run_id(args.run_id) if args.run_id else None
        origen = check_sources(config)
        if args.validar:
            etapas = ", ".join(f"{s.nombre}({s.modo})" for s in config.etapas)
            print(f"[pipeline] Configuración válida. Etapas: {etapas}")
            return EXIT_OK
        return execute(config, run_id or new_run_id(config), args.solo, origen)
    except PipelineError as exc:
        print(f"[pipeline] ERROR ({exc.exit_code}): {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("[pipeline] Interrumpido", file=sys.stderr)
        return EXIT_STAGE


if __name__ == "__main__":
    sys.exit(main())
