import csv
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ABANDONO_VARS_MD = ROOT / "docs" / "fase-2" / "abandono-variables-y-etiqueta.md"
ABANDONO_DESIGN_MD = ROOT / "docs" / "fase-2" / "diseno-clasificacion-abandono.md"
ABANDONO_ONNX_MD = ROOT / "contracts" / "abandono-onnx.md"
COST_CSV = ROOT / "docs" / "fase-2" / "fixtures" / "abandono-tabla-costos-ejemplo.csv"
METRICS_JSON = ROOT / "tests" / "fixtures" / "marketing" / "abandono-metrics-ejemplo.json"
VECTOR_JSON = ROOT / "tests" / "fixtures" / "marketing" / "abandono-vector-ejemplo.json"

FORBIDDEN_PII_FEATURES = {"cliente_id", "nombre", "correo", "fecha_nacimiento", "municipio"}


class AbandonoDesignContractsTests(unittest.TestCase):
    def test_design_documents_exist_and_cover_required_topics(self) -> None:
        for path in (ABANDONO_VARS_MD, ABANDONO_DESIGN_MD, ABANDONO_ONNX_MD):
            self.assertTrue(path.is_file(), f"Falta documento requerido: {path}")
            self.assertGreater(len(path.read_text(encoding="utf-8").strip()), 1500)

        vars_text = ABANDONO_VARS_MD.read_text(encoding="utf-8")
        for token in ("cliente_id IS NOT NULL", "60", "90", "America/Guatemala", "K-means", "PII"):
            self.assertIn(token, vars_text)

        design_text = ABANDONO_DESIGN_MD.read_text(encoding="utf-8")
        for token in (
            "LogisticRegression",
            "DecisionTreeClassifier",
            "RandomForestClassifier",
            "ROC-AUC",
            "45",
            "class_weight",
            "fase2/abandono/",
            "ahorro_vs_no_actuar",
        ):
            self.assertIn(token, design_text)

        onnx_text = ABANDONO_ONNX_MD.read_text(encoding="utf-8")
        for token in ("skl2onnx", "onnxruntime-node", "zipmap", "indice_probabilidad_positiva", "10^{-5}"):
            self.assertIn(token, onnx_text)

    def test_metrics_and_vector_fixtures_align_and_exclude_pii(self) -> None:
        metrics = json.loads(METRICS_JSON.read_text(encoding="utf-8"))
        vector = json.loads(VECTOR_JSON.read_text(encoding="utf-8"))

        self.assertTrue(metrics["fixture_only"])
        self.assertTrue(vector["fixture_only"])
        self.assertEqual(metrics["horizonte_dias"], 60)
        self.assertEqual(metrics["ventana_features_dias"], 90)
        self.assertEqual(metrics["clase_positiva"], 1)

        required_top_keys = {
            "version_modelo",
            "run_id",
            "fecha_corte",
            "horizonte_dias",
            "clasificador",
            "clase_positiva",
            "indice_probabilidad_positiva",
            "umbral",
            "metricas",
            "matriz_confusion",
            "features",
            "onnx",
        }
        self.assertTrue(required_top_keys.issubset(metrics.keys()))

        feature_names = [f["nombre"] for f in metrics["features"]]
        self.assertEqual(feature_names, metrics["onnx"]["features_order"])
        self.assertEqual(len(feature_names), metrics["onnx"]["input_shape"][1])
        self.assertTrue(FORBIDDEN_PII_FEATURES.isdisjoint(set(feature_names)))

        # Consistency between vector example and metrics feature order
        self.assertEqual(list(vector["features_crudas"].keys()), feature_names)
        self.assertEqual(len(vector["onnx_input"]["values"]), len(feature_names))
        self.assertEqual(vector["onnx_input"]["shape"], metrics["onnx"]["input_shape"])
        idx_pos = metrics["indice_probabilidad_positiva"]
        prob_pos = vector["onnx_expected_output"]["output_probability"][idx_pos]
        self.assertAlmostEqual(prob_pos, vector["onnx_expected_output"]["probabilidad_abandono"], places=6)
        self.assertEqual(
            vector["onnx_expected_output"]["en_riesgo"],
            prob_pos >= metrics["umbral"],
        )

    def test_cost_table_fixture_columns_and_math_are_consistent(self) -> None:
        self.assertTrue(COST_CSV.is_file(), f"Falta CSV de costos: {COST_CSV}")
        with COST_CSV.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            expected_cols = [
                "umbral",
                "precision",
                "recall",
                "f1",
                "tp",
                "fp",
                "fn",
                "tn",
                "costo_total",
                "ahorro_vs_no_actuar",
            ]
            self.assertEqual(reader.fieldnames, expected_cols)
            rows = list(reader)

        self.assertGreaterEqual(len(rows), 5)
        for row in rows:
            tp = int(row["tp"])
            fp = int(row["fp"])
            fn = int(row["fn"])
            tn = int(row["tn"])
            precision = tp / (tp + fp)
            recall = tp / (tp + fn)
            f1 = 2 * precision * recall / (precision + recall)
            self.assertAlmostEqual(float(row["precision"]), precision, places=3)
            self.assertAlmostEqual(float(row["recall"]), recall, places=3)
            self.assertAlmostEqual(float(row["f1"]), f1, places=3)
            expected_cost = (tp + fp) * 15.0 + fn * 42.0
            self.assertAlmostEqual(float(row["costo_total"]), expected_cost, places=2)
            self.assertAlmostEqual(
                float(row["ahorro_vs_no_actuar"]),
                (tp + fn) * 42.0 - expected_cost,
                places=2,
            )


if __name__ == "__main__":
    unittest.main()
