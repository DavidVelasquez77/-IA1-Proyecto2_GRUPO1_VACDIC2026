"""Exportación atómica de reglas.json y metrics.json conformes al contrato #14/#20."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import RulesConfig
from .mining import RULE_ORDER_SPEC


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _shared_metadata(config: RulesConfig) -> dict[str, Any]:
    return {
        "schema_version": config.schema_version,
        "reglas_version": config.reglas_version,
        "run_id": config.run_id,
        "fecha_corte": config.cutoff.isoformat(),
        "es_fixture": config.es_fixture,
        "parametros": {
            "algoritmo": config.algorithm,
            "granularidad": "producto_id",
            "min_support": config.min_support,
            "min_confidence": config.min_confidence,
            "min_lift": config.min_lift,
            "max_len": config.max_len,
            "semanas_evaluacion": config.eval_weeks,
            "solo_un_antecedente_en_consulta_simple": True,
            "orden": list(RULE_ORDER_SPEC),
        },
    }


def export_rules_and_metrics(
    output_dir: Path,
    *,
    config: RulesConfig,
    rules: list[dict[str, Any]],
    audit: dict[str, int],
    eval_metrics: dict[str, Any],
    summary_rules: dict[str, Any],
    proposals: list[dict[str, Any]],
    baseline_ranking: list[dict[str, Any]],
    evaluation_protocol: dict[str, Any] | None = None,
    surprising_rule: dict[str, Any] | None = None,
) -> tuple[Path, Path, dict[str, Any], dict[str, Any]]:
    meta = _shared_metadata(config)

    reglas_payload = {
        **meta,
        "reglas": rules,
    }

    datos_payload = {
        **audit,
        "total_consultas_evaluadas": eval_metrics["total_consultas_evaluadas"],
    }
    eval_payload = {
        "top_k": eval_metrics["top_k"],
        "estado": eval_metrics["estado"],
        "acierto_reglas": eval_metrics["acierto_reglas"],
        "acierto_top_5_sobre_cubiertas": eval_metrics["acierto_top_5_sobre_cubiertas"],
        "acierto_baseline_mas_vendidos": eval_metrics["acierto_baseline_mas_vendidos"],
        "mejora_relativa_pct": eval_metrics["mejora_relativa_pct"],
        "cobertura_reglas": eval_metrics["cobertura_reglas"],
        "consultas_con_candidatos_reglas": eval_metrics["consultas_con_candidatos_reglas"],
        "consultas_sin_candidatos_reglas": eval_metrics["consultas_sin_candidatos_reglas"],
    }

    metrics_payload = {
        **meta,
        "datos": datos_payload,
        "evaluacion_top_5": eval_payload,
        "resumen_reglas": summary_rules,
        "baseline_top_10": baseline_ranking[:10],
        "propuestas_comerciales": proposals,
        "protocolo_evaluacion": evaluation_protocol,
        "regla_destacada": surprising_rule,
    }

    reglas_path = _write_json(output_dir / "reglas.json", reglas_payload)
    metrics_path = _write_json(output_dir / "metrics.json", metrics_payload)
    return reglas_path, metrics_path, reglas_payload, metrics_payload
