"""Exportación skl2onnx sin ZipMap, inspección real de tensores y escritura de metrics.json."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import onnx
import onnxruntime as ort
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType

from .config import ChurnConfig
from .segmentation import MODEL_FEATURE_NAMES
from .modeling import TrainedCandidate


def _onnx_parity_vectors(
    candidate: TrainedCandidate,
    session: ort.InferenceSession,
    input_name: str,
    output_prob_name: str,
    threshold: float,
    tolerance: float,
    sample_row_high: np.ndarray,
    sample_row_low: np.ndarray | None = None,
) -> dict[str, Any]:
    """Evalúa paridad sklearn vs onnxruntime (Python) en vector completo (alto riesgo) y con NaN (bajo riesgo)."""
    def _clean_finite(row: np.ndarray) -> np.ndarray:
        vec = np.asarray(row, dtype=np.float32).reshape(1, -1).copy()
        for j in range(vec.shape[1]):
            if not np.isfinite(vec[0, j]):
                vec[0, j] = float(candidate.train_medians[MODEL_FEATURE_NAMES[j]])
        return vec

    vec_full = _clean_finite(sample_row_high)
    nan_idx = list(MODEL_FEATURE_NAMES).index("antiguedad_dias")
    vec_nan = _clean_finite(sample_row_low if sample_row_low is not None else sample_row_high)
    vec_nan[0, nan_idx] = np.nan

    def check_vec(vec: np.ndarray) -> dict[str, Any]:
        p_sk = float(candidate.pipeline.predict_proba(vec)[0, candidate.positive_index])
        ort_out = session.run([output_prob_name], {input_name: vec})[0]
        p_ort = float(ort_out[0, candidate.positive_index])
        diff = abs(p_sk - p_ort)
        if diff > tolerance:
            raise RuntimeError(
                f"Paridad sklearn vs ONNX Python superó tolerancia ({diff:.3e} > {tolerance:.3e})."
            )
        json_vals: list[float | None] = [
            None if not np.isfinite(float(v)) else float(v) for v in vec[0]
        ]
        return {
            "values": json_vals,
            "prob_sklearn": round(p_sk, 8),
            "prob_onnx_py": round(p_ort, 8),
            "diff_abs": float(f"{diff:.3e}"),
            "en_riesgo": bool(p_ort >= threshold),
        }

    return {
        "tolerancia": tolerance,
        "vector_completo": check_vec(vec_full),
        "vector_con_nan_antiguedad": check_vec(vec_nan),
    }


def export_model_and_metrics(
    candidate: TrainedCandidate,
    output_dir: Path,
    *,
    config: ChurnConfig,
    threshold: float,
    threshold_reason: str,
    test_metrics_dict: dict[str, Any],
    test_confusion_dict: dict[str, int],
    cost_summary: dict[str, Any],
    cost_scenarios: list[dict[str, Any]],
    features_meta: list[dict[str, Any]],
    importance_info: dict[str, Any],
    cutoff_summary: list[dict[str, Any]],
    sample_vector: np.ndarray,
    rubric_status: str,
    selection_reason: str,
    audit: dict[str, Any],
    model_comparison: list[dict[str, Any]],
    sample_vector_low: np.ndarray | None = None,
    operational_cutoff: date | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    """Convierte el pipeline a model.onnx, inspecciona tensores reales y genera metrics.json."""
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    model_path = output_dir / "model.onnx"
    metrics_path = output_dir / "metrics.json"

    n_features = len(MODEL_FEATURE_NAMES)
    clf = candidate.pipeline.named_steps["clf"]
    initial_types = [("float_input", FloatTensorType([None, n_features]))]
    options = {type(clf): {"zipmap": False}}

    onnx_model = convert_sklearn(
        candidate.pipeline,
        initial_types=initial_types,
        options=options,
    )
    onnx.checker.check_model(onnx_model)
    model_bytes = onnx_model.SerializeToString()
    model_path.write_bytes(model_bytes)

    # Inspección real del grafo y sesión ONNX (nunca asumir nombres/formas ni índice de clase).
    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    in_meta = session.get_inputs()[0]
    out_metas = session.get_outputs()
    label_meta = out_metas[0]
    prob_meta = out_metas[1] if len(out_metas) > 1 else out_metas[0]
    for om in out_metas:
        if "prob" in om.name.lower():
            prob_meta = om
        elif "label" in om.name.lower():
            label_meta = om

    opset_imports = [op.version for op in onnx_model.opset_import if op.domain in ("", "ai.onnx")]
    opset_main = int(opset_imports[0]) if opset_imports else None

    parity = _onnx_parity_vectors(
        candidate,
        session,
        input_name=in_meta.name,
        output_prob_name=prob_meta.name,
        threshold=threshold,
        tolerance=config.parity_tolerance,
        sample_row_high=sample_vector,
        sample_row_low=sample_vector_low,
    )

    warnings: list[str] = []
    if test_metrics_dict.get("advertencia_una_clase"):
        warnings.append("El corte de prueba contiene una sola clase; ROC-AUC es nulo y no se recomienda promoción automática.")
    if audit.get("cortes_descartados_incompletos"):
        warnings.append(
            f"Cortes descartados por ventana futura incompleta: {', '.join(audit['cortes_descartados_incompletos'])}."
        )

    metrics_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "version_modelo": config.version_modelo,
        "modelo_version": config.version_modelo,
        "run_id": config.run_id,
        "fecha_corte": config.cutoff.isoformat(),
        "corte_operativo": (operational_cutoff or config.cutoff).isoformat(),
        "horizonte_dias": config.horizon_days,
        "ventana_features_dias": config.feature_window_days,
        "es_fixture": config.es_fixture,
        "clasificador": candidate.class_name,
        "hiperparametros": candidate.best_params,
        "razon_seleccion_modelo": selection_reason,
        "clase_positiva": 1,
        "clases": candidate.classes,
        "indice_probabilidad_positiva": candidate.positive_index,
        "umbral": round(float(threshold), 4),
        "razon_umbral": threshold_reason,
        "nivel_rubrica": rubric_status,
        "metricas": test_metrics_dict,
        "matriz_confusion": test_confusion_dict,
        "costos": cost_summary,
        "escenarios_costo": cost_scenarios,
        "comparacion_modelos": model_comparison,
        "resumen_cortes": cutoff_summary,
        "auditoria_datos": audit,
        "interpretabilidad_global": importance_info,
        "features": features_meta,
        "segmentacion_features": candidate.segmentador,
        "onnx": {
            "input_name": in_meta.name,
            "input_dtype": "float32" if "float" in in_meta.type else in_meta.type,
            "input_shape": [1, n_features],
            "output_label_name": label_meta.name,
            "output_prob_name": prob_meta.name,
            "output_prob_shape": [1, len(candidate.classes)],
            "zipmap": False,
            "opset": opset_main,
            "features_order": list(MODEL_FEATURE_NAMES),
        },
        "paridad_python": parity,
        "advertencias": warnings,
    }
    metrics_path.write_text(
        json.dumps(metrics_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return model_path, metrics_path, metrics_payload
