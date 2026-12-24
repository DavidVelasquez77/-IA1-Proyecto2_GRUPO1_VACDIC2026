"""Pruebas automatizadas de no-fuga, validación temporal, costos, ONNX y paridad Python-TS (#19)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import yaml

from fase2.abandono.config import ConfigError, load_config
from fase2.abandono.data import (
    FEATURE_NAMES,
    build_dataset_for_cutoff,
    build_temporal_splits,
    compute_features_at_cutoff,
    read_tables,
    resolve_cutoffs,
)
from fase2.abandono.evaluation import (
    build_cost_table,
    select_candidate_by_validation_cost,
    select_threshold,
)
from fase2.abandono.modeling import safe_binary_metrics
from fase2.abandono.segmentation import MODEL_FEATURE_NAMES, add_segment_feature, fit_segmenter
from fase2.abandono.__main__ import run as run_abandono

ROOT = Path(__file__).resolve().parents[1]


def _make_synthetic_tables(seed: int = 19) -> dict[str, pd.DataFrame]:
    """Genera un mini-dataset determinista realista con 2 clases y ventanas completas."""
    rng = np.random.default_rng(seed)
    start = date(2025, 1, 1)
    n_clients = 60

    clientes = pd.DataFrame([
        {
            "cliente_id": cid,
            "nombre": f"PII_NO_USAR_{cid}",
            "correo": f"pii{cid}@example.test",
            "afiliado_lealtad": cid % 2 == 0,
            "fecha_registro": (start + timedelta(days=int(cid % 25))).isoformat(),
        }
        for cid in range(1, n_clients + 1)
    ])
    productos = pd.DataFrame([
        {"producto_id": 1, "categoria": "analgesicos", "principio_activo": "ibuprofeno"},
        {"producto_id": 2, "categoria": "vitaminas", "principio_activo": "acido ascorbico"},
        {"producto_id": 3, "categoria": "higiene", "principio_activo": "no aplica"},
    ])
    sucursales = pd.DataFrame([
        {"sucursal_id": 1, "nombre": "Zona 1", "region": "Metropolitana"},
        {"sucursal_id": 2, "nombre": "Zona 10", "region": "Metropolitana"},
    ])

    ventas = []
    detalles = []
    vid = 1
    did = 1
    for cid in range(1, n_clients + 1):
        reg = start + timedelta(days=int(cid % 25))
        # Mitad con abandono progresivo en distintos meses; mitad activos hasta el final.
        churn_day = 200 + (cid * 15) if cid % 2 == 0 else 720
        cur = reg + timedelta(days=int(rng.integers(1, 12)))
        while cur <= date(2026, 10, 31) and (cur - start).days <= churn_day:
            ventas.append({
                "venta_id": vid,
                "fecha": cur.isoformat() + " 10:00:00",
                "sucursal_id": 1 if cid % 3 else 2,
                "cliente_id": cid,
                "total": 100.0,
            })
            pid = int(rng.integers(1, 4))
            qty = int(rng.integers(1, 4))
            price = 35.0 + pid * 10.0
            disc = 10.0 if rng.random() < 0.35 else 0.0
            detalles.append({
                "detalle_id": did,
                "venta_id": vid,
                "producto_id": pid,
                "cantidad": qty,
                "precio_unitario": price,
                "descuento": disc,
            })
            vid += 1
            did += 1
            gap = int(rng.integers(10, 32)) if cid % 2 == 1 else int(rng.integers(18, 52))
            cur += timedelta(days=gap)

    # Añadir ventas anónimas (cliente_id nulo) que deben excluirse siempre.
    for extra in range(10):
        ventas.append({
            "venta_id": vid,
            "fecha": (date(2026, 6, 1) + timedelta(days=extra * 3)).isoformat() + " 12:00:00",
            "sucursal_id": 1,
            "cliente_id": None,
            "total": 999.0,
        })
        detalles.append({
            "detalle_id": did,
            "venta_id": vid,
            "producto_id": 1,
            "cantidad": 5,
            "precio_unitario": 200.0,
            "descuento": 0.0,
        })
        vid += 1
        did += 1

    return {
        "venta": pd.DataFrame(ventas),
        "detalle_venta": pd.DataFrame(detalles),
        "producto": productos,
        "cliente": clientes,
        "sucursal": sucursales,
    }


def _write_csv_dir(tables: dict[str, pd.DataFrame], target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(target / f"{name}.csv", index=False)
    return target


class TestFase2Abandono(unittest.TestCase):
    def test_operational_cutoff_excludes_later_sales_from_all_splits(self) -> None:
        tables = _make_synthetic_tables()
        observed = pd.to_datetime(tables["venta"]["fecha"]).dt.date
        cutoff = max(d for d in observed if d <= date(2026, 8, 31))
        cfg = replace(
            load_config(ROOT / "fase2/abandono/config.example.yaml"),
            cutoff=cutoff, prod_cutoff=cutoff, max_observed_date=None,
        )
        truncated = {k: v.copy() for k, v in tables.items()}
        truncated["venta"] = truncated["venta"].loc[observed <= cutoff].copy()
        full = build_temporal_splits(tables, cfg)
        past = build_temporal_splits(truncated, cfg)
        self.assertEqual(full.max_observed_date, cutoff)
        for name in ("train", "val", "test", "prod"):
            pd.testing.assert_frame_equal(getattr(full, name), getattr(past, name))

    def test_segmenter_frozen_on_training_and_node_parity(self) -> None:
        train = pd.DataFrame({
            "recencia_dias": [1, 2, 50, 52, 100, 110],
            "frecuencia_90d": [10, 9, 3, 2, 0, 0],
            "monto_90d": [500, 480, 100, 90, 0, 0],
        })
        segmenter = fit_segmenter(train, 3, 19)
        original = json.dumps(segmenter, sort_keys=True)
        query = pd.DataFrame({
            "recencia_dias": [2.0, 53.0, 109.0, np.nan],
            "frecuencia_90d": [9.0, 2.0, 0.0, 1.0],
            "monto_90d": [480.0, 90.0, 0.0, 10.0],
        })
        expected = add_segment_feature(query, segmenter)["segmento_kmeans"].astype(int).tolist()
        self.assertEqual(expected[:3], [0, 1, 2])
        self.assertEqual(json.dumps(segmenter, sort_keys=True), original)
        dist = ROOT / "servers/marketing/dist/artifacts.js"
        if shutil.which("node") and dist.is_file():
            rows = query.astype(object).where(pd.notna(query), None).to_dict("records")
            # JSON null se omite para representar una variable faltante en TypeScript.
            rows = [{k: v for k, v in row.items() if v is not None} for row in rows]
            js = (
                f"import {{ applyChurnSegment }} from {json.dumps(dist.as_uri())};"
                f"const s = {json.dumps(segmenter)}; const rows = {json.dumps(rows)};"
                "console.log(JSON.stringify(rows.map(r => applyChurnSegment(r, s))));"
            )
            proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), expected)

    def test_future_sale_only_changes_label_never_features(self) -> None:
        tables = _make_synthetic_tables()
        cutoff = date(2026, 6, 30)
        base_ds, base_aud = build_dataset_for_cutoff(
            tables, cutoff, horizon_days=60, window_days=90, max_observed_date=date(2026, 10, 31)
        )
        # Elegir un cliente cuya etiqueta al corte sea abandono = 1.
        churners = base_ds.loc[base_ds["abandono"] == 1]
        self.assertFalse(churners.empty, "El fixture sintético debe contener al menos un abandono.")
        target_cid = int(churners.iloc[0]["cliente_id"])
        before_feats = base_ds.loc[base_ds["cliente_id"] == target_cid, list(FEATURE_NAMES)].iloc[0]

        # Insertar una compra FUTURA (cutoff + 12d) para ese cliente y una venta anónima futura.
        mutated = {k: v.copy() for k, v in tables.items()}
        new_vid = int(mutated["venta"]["venta_id"].max()) + 1
        new_did = int(mutated["detalle_venta"]["detalle_id"].max()) + 1
        mutated["venta"] = pd.concat([
            mutated["venta"],
            pd.DataFrame([
                {"venta_id": new_vid, "fecha": (cutoff + timedelta(days=12)).isoformat() + " 09:00:00", "sucursal_id": 1, "cliente_id": target_cid, "total": 500.0},
                {"venta_id": new_vid + 1, "fecha": (cutoff + timedelta(days=5)).isoformat() + " 11:00:00", "sucursal_id": 1, "cliente_id": None, "total": 800.0},
            ]),
        ], ignore_index=True)
        mutated["detalle_venta"] = pd.concat([
            mutated["detalle_venta"],
            pd.DataFrame([
                {"detalle_id": new_did, "venta_id": new_vid, "producto_id": 2, "cantidad": 10, "precio_unitario": 50.0, "descuento": 25.0},
                {"detalle_id": new_did + 1, "venta_id": new_vid + 1, "producto_id": 1, "cantidad": 8, "precio_unitario": 100.0, "descuento": 0.0},
            ]),
        ], ignore_index=True)

        after_ds, after_aud = build_dataset_for_cutoff(
            mutated, cutoff, horizon_days=60, window_days=90, max_observed_date=date(2026, 10, 31)
        )
        after_feats = after_ds.loc[after_ds["cliente_id"] == target_cid, list(FEATURE_NAMES)].iloc[0]

        # TODAS las 11 variables al corte deben ser idénticas (diferencia == 0.0)
        np.testing.assert_array_equal(
            before_feats.to_numpy(dtype=float),
            after_feats.to_numpy(dtype=float),
        )
        # Y únicamente la etiqueta cambia de 1 -> 0
        self.assertEqual(int(after_ds.loc[after_ds["cliente_id"] == target_cid, "abandono"].iloc[0]), 0)
        # Las ventas anónimas siguen excluidas del cálculo
        self.assertEqual(after_aud["ventas_anonimas_excluidas"], base_aud["ventas_anonimas_excluidas"] + 1)

    def test_incomplete_cutoff_and_pii_exclusion(self) -> None:
        tables = _make_synthetic_tables()
        with self.assertRaises(ValueError):
            build_dataset_for_cutoff(
                tables,
                date(2026, 10, 15),
                horizon_days=60,
                max_observed_date=date(2026, 10, 31),
            )

        feat_df, _ = compute_features_at_cutoff(tables, date(2026, 6, 30))
        self.assertTrue({"nombre", "correo", "fecha_nacimiento", "municipio"}.isdisjoint(feat_df.columns))
        self.assertNotIn("cliente_id", FEATURE_NAMES)

    def test_temporal_split_ordering_and_leak_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cfg.yaml"
            cfg_path.write_text(yaml.safe_dump({
                "version": 1,
                "fecha_corte": "2026-10-31",
                "zona_horaria": "America/Guatemala",
                "abandono": {
                    "horizonte_dias": 60,
                    "cortes": {
                        "modo": "explicit",
                        "entrenamiento": ["2026-06-01"],
                        "validacion": "2026-07-01",  # FUGA: 2026-06-01 + 60d > 2026-07-01
                        "prueba": "2026-09-01",
                    },
                },
            }))
            cfg = load_config(cfg_path)
            with self.assertRaises(ConfigError):
                resolve_cutoffs(cfg, date(2025, 1, 1), date(2026, 10, 31))

    def test_single_class_roc_auc_edge_case(self) -> None:
        m = safe_binary_metrics(np.array([1, 1, 1, 1]), np.array([1, 0, 1, 1]), np.array([0.8, 0.3, 0.7, 0.9]))
        self.assertIsNone(m.roc_auc)
        self.assertTrue(m.advertencia_una_clase)

    def test_cost_table_math_and_threshold_selection(self) -> None:
        y_true = np.array([1, 1, 0, 0, 1, 0])
        y_prob = np.array([0.9, 0.7, 0.6, 0.2, 0.4, 0.1])
        tbl = build_cost_table(y_true, y_prob, costo_contacto=15.0, perdida_abandono=120.0, tasa_rescate=0.35)
        self.assertEqual(
            list(tbl.columns),
            ["umbral", "precision", "recall", "f1", "tp", "fp", "fn", "tn", "costo_total", "ahorro_vs_no_actuar"],
        )
        loss_fn = 120.0 * 0.35
        for _, row in tbl.iterrows():
            expected_cost = (row["tp"] + row["fp"]) * 15.0 + row["fn"] * loss_fn
            expected_save = (row["tp"] + row["fn"]) * loss_fn - expected_cost
            self.assertAlmostEqual(row["costo_total"], expected_cost, places=2)
            self.assertAlmostEqual(row["ahorro_vs_no_actuar"], expected_save, places=2)

    def test_candidates_use_same_validation_cost_rule_and_thresholds(self) -> None:
        y_val = np.array([1, 1, 1, 1, 0, 0, 0, 0])
        candidates = [
            SimpleNamespace(
                key="random_forest",
                class_name="RandomForestClassifier",
                val_probs=np.array([0.91, 0.82, 0.71, 0.61, 0.63, 0.52, 0.41, 0.32]),
            ),
            SimpleNamespace(
                key="logistic_regression",
                class_name="LogisticRegression",
                val_probs=np.array([0.84, 0.77, 0.68, 0.58, 0.74, 0.70, 0.43, 0.29]),
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.yaml"
            cfg_path.write_text(yaml.safe_dump({
                "version": 1,
                "fecha_corte": "2026-10-31",
                "zona_horaria": "America/Guatemala",
                "abandono": {
                    "clasificador": "auto",
                    "umbral": "auto",
                    "costos": {
                        "costo_contacto": 15.0,
                        "perdida_abandono": 120.0,
                        "tasa_rescate": 0.35,
                    },
                },
            }), encoding="utf-8")
            cfg = load_config(cfg_path)

        selected, outcomes, reason = select_candidate_by_validation_cost(candidates, y_val, cfg)

        self.assertIn("costo de retención en validación", reason)
        self.assertEqual(set(outcomes), {candidate.key for candidate in candidates})
        for candidate in candidates:
            outcome = outcomes[candidate.key]
            cost_table = build_cost_table(
                y_val,
                candidate.val_probs,
                costo_contacto=cfg.contact_cost,
                perdida_abandono=cfg.churn_loss,
                tasa_rescate=cfg.rescue_rate,
            )
            threshold, _, _ = select_threshold(cost_table, cfg)
            self.assertEqual(outcome["threshold"], threshold)
            chosen = cost_table.loc[np.isclose(cost_table["umbral"], threshold)].iloc[0]
            self.assertEqual(outcome["val_cost"], float(chosen["costo_total"]))

        expected = min(candidates, key=lambda candidate: outcomes[candidate.key]["val_cost"])
        self.assertEqual(selected.key, expected.key)

        fixed_cfg = replace(cfg, threshold_mode="fixed", fixed_threshold=0.555)
        _, fixed_outcomes, _ = select_candidate_by_validation_cost(candidates, y_val, fixed_cfg)
        for candidate in candidates:
            outcome = fixed_outcomes[candidate.key]
            self.assertEqual(outcome["threshold"], 0.555)
            metrics = outcome["val_metrics"]
            expected_cost = (metrics.tp + metrics.fp) * cfg.contact_cost + metrics.fn * cfg.rescue_rate * cfg.churn_loss
            self.assertEqual(outcome["val_cost"], expected_cost)

    def test_end_to_end_csv_export_pipeline_cli_and_py_ts_parity(self) -> None:
        tables = _make_synthetic_tables()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_dir = _write_csv_dir(tables, tmp_path / "csv")
            out_dir = tmp_path / "run_out" / "abandono"
            rep_dir = tmp_path / "reporte"
            cfg_path = tmp_path / "pipeline_like.yaml"
            cfg_path.write_text(yaml.safe_dump({
                "version": 1,
                "origen": {
                    "postgres": {"url_env": "FASE2_DATABASE_URL", "esquema": "farmacia"},
                    "cobertura": {"inicio": "2025-01-01", "fin": "2026-10-31"},
                },
                "salida": {"directorio": str(tmp_path / "run_out")},
                "fecha_corte": "2026-10-31",
                "zona_horaria": "America/Guatemala",
                "etapas": {
                    "limpieza": {"modo": "real"},
                    "abandono": {
                        "modo": "real",
                        "parametros": {
                            "csv_dir": str(csv_dir),
                            "horizonte_dias": 60,
                            "clasificador": "auto",
                            "umbral": "auto",
                        },
                    },
                },
            }))

            env_patch = {
                "ROBOTIN_RUN_ID": "ci-abandono-001",
                "ROBOTIN_FECHA_CORTE": "2026-10-31",
                "ROBOTIN_ZONA_HORARIA": "America/Guatemala",
            }
            old_env = {k: os.environ.get(k) for k in env_patch}
            try:
                os.environ.update(env_patch)
                cfg = load_config(cfg_path, overrides={"salida": str(out_dir), "reports_dir": str(rep_dir)})
                res = run_abandono(cfg, run_dir=tmp_path / "run_out")
            finally:
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

            self.assertTrue((out_dir / "model.onnx").is_file())
            self.assertTrue((out_dir / "metrics.json").is_file())
            self.assertTrue((rep_dir / "abandono_reporte.html").is_file())
            metrics = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(metrics["run_id"], "ci-abandono-001")
            self.assertEqual(metrics["fecha_corte"], "2026-10-31")
            self.assertEqual(metrics["es_fixture"], False)
            self.assertEqual(metrics["version_modelo"], metrics["modelo_version"])
            self.assertEqual(metrics["onnx"]["features_order"], list(MODEL_FEATURE_NAMES))
            self.assertIn("segmentacion_features", metrics)
            self.assertEqual(metrics["onnx"]["input_shape"][1], len(MODEL_FEATURE_NAMES))

            # Paridad real Python <-> TypeScript (onnxruntime-node) si Node + deps están disponibles
            if shutil.which("node") and (ROOT / "servers/marketing/node_modules/onnxruntime-node").is_dir():
                proc = subprocess.run(
                    ["node", str(ROOT / "fase2/abandono/verify_parity.mjs"), "--models-dir", str(out_dir)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
                parity = json.loads(proc.stdout)
                self.assertTrue(parity["todos_ok"])

                # Paridad exacta de cálculo de variables al corte (Python vs TypeScript artifacts.ts)
                dist_artifacts = ROOT / "servers/marketing/dist/artifacts.js"
                if dist_artifacts.is_file():
                    vector = metrics["paridad_python"]["vector_completo"]
                    raw_features = dict(zip(metrics["onnx"]["features_order"], vector["values"]))
                    raw_features.pop("segmento_kmeans")
                    js_predict = (
                        f"import {{ ArtifactStore }} from {json.dumps(dist_artifacts.as_uri())};"
                        f"const store = new ArtifactStore({json.dumps(str(out_dir.parent))});"
                        "const report = await store.load();"
                        "if (!report.abandono.ready) throw new Error(report.abandono.error);"
                        f"const result = await store.predictClient(1, {json.dumps(raw_features)});"
                        "console.log(JSON.stringify(result));"
                    )
                    prediction = subprocess.run(
                        ["node", "--input-type=module", "-e", js_predict],
                        capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(prediction.returncode, 0, prediction.stderr or prediction.stdout)
                    result = json.loads(prediction.stdout)
                    self.assertAlmostEqual(result["probabilidad_abandono"], vector["prob_onnx_py"], places=5)
                    self.assertEqual(result["en_riesgo"], vector["en_riesgo"])

                    cid = 1
                    cut_str = "2026-06-30"
                    py_df, _ = compute_features_at_cutoff(tables, date.fromisoformat(cut_str))
                    py_row = py_df.loc[py_df["cliente_id"] == cid].iloc[0]

                    v_id = tables["venta"].loc[tables["venta"]["cliente_id"] == cid]
                    joined = tables["detalle_venta"].merge(v_id, on="venta_id", how="inner").merge(
                        tables["producto"], on="producto_id", how="left"
                    )
                    c_meta = tables["cliente"].loc[tables["cliente"]["cliente_id"] == cid].iloc[0]
                    ts_lines = [
                        {
                            "cliente_id": cid,
                            "venta_id": int(r["venta_id"]),
                            "fecha": str(r["fecha"])[:10],
                            "categoria": str(r["categoria"]),
                            "cantidad": float(r["cantidad"]),
                            "precio_unitario": float(r["precio_unitario"]),
                            "descuento": float(r["descuento"]),
                            "afiliado_lealtad": bool(c_meta["afiliado_lealtad"]),
                            "fecha_registro": str(c_meta["fecha_registro"])[:10],
                        }
                        for _, r in joined.iterrows()
                    ]
                    js = (
                        f"import {{ computeClientChurnFeatures }} from {json.dumps(dist_artifacts.as_uri())};"
                        f"const out = computeClientChurnFeatures({json.dumps(ts_lines)}, {json.dumps(cut_str)});"
                        "console.log(JSON.stringify(out));"
                    )
                    ts_proc = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=False)
                    self.assertEqual(ts_proc.returncode, 0, msg=ts_proc.stderr or ts_proc.stdout)
                    ts_feats = json.loads(ts_proc.stdout)
                    for fname in FEATURE_NAMES:
                        self.assertAlmostEqual(
                            float(py_row[fname]),
                            float(ts_feats[fname]),
                            places=6,
                            msg=f"Desalineación Python vs TS en variable {fname}",
                        )

    def test_committed_model_parity_if_present(self) -> None:
        model_dir = ROOT / "models" / "abandono"
        if not (model_dir / "model.onnx").is_file() or not shutil.which("node"):
            self.skipTest("models/abandono/model.onnx o node no disponible")
        if not (ROOT / "servers/marketing/node_modules/onnxruntime-node").is_dir():
            self.skipTest("node_modules de servers/marketing no instalado")
        proc = subprocess.run(
            ["node", str(ROOT / "fase2/abandono/verify_parity.mjs"), "--models-dir", str(model_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        parity = json.loads(proc.stdout)
        self.assertTrue(parity["todos_ok"])

    def test_live_postgres_readonly_if_configured(self) -> None:
        if not os.environ.get("FASE2_DATABASE_URL"):
            self.skipTest("FASE2_DATABASE_URL no definido en este entorno")
        cfg = load_config(ROOT / "fase2" / "abandono" / "config.example.yaml")
        tables = read_tables(cfg)
        splits = build_temporal_splits(tables, cfg)
        self.assertGreater(len(splits.train), 0)
        self.assertGreater(len(splits.val), 0)
        self.assertGreater(len(splits.test), 0)
        self.assertLessEqual(max(splits.train_cutoffs) + timedelta(days=cfg.horizon_days), splits.val_cutoff)
        self.assertLessEqual(splits.val_cutoff + timedelta(days=cfg.horizon_days), splits.test_cutoff)
        self.assertLessEqual(splits.test_cutoff + timedelta(days=cfg.horizon_days), splits.max_observed_date)


if __name__ == "__main__":
    unittest.main()
