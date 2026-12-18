"""Runner local del pipeline de Fase 2 (contracts/pipeline.md).

Uso:
    python -m fase2.pipeline --config ruta/a/config.yaml [--run-id ID] [--solo a,b] [--validar]
"""

from __future__ import annotations

import argparse
import sys

from fase2.runner_config import (
    EXIT_OK,
    PipelineError,
    check_sources,
    load_config,
    validate_run_id,
)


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
        if args.run_id:
            validate_run_id(args.run_id)
        check_sources(config)
    except PipelineError as exc:
        print(f"[pipeline] ERROR ({exc.exit_code}): {exc}", file=sys.stderr)
        return exc.exit_code
    etapas = ", ".join(f"{s.nombre}({s.modo})" for s in config.etapas)
    print(f"[pipeline] Configuración válida. Etapas: {etapas}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
