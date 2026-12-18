import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "contracts"
BD_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "basedatos"
MKT_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "marketing"


class FarmaciaAndMarketingContractsTests(unittest.TestCase):
    def test_contract_docs_exist(self) -> None:
        for name in ("farmacia.md", "base-datos.md", "marketing.md"):
            path = CONTRACTS_DIR / name
            self.assertTrue(path.is_file(), f"Falta el contrato: {path}")
            self.assertGreater(len(path.read_text(encoding="utf-8").strip()), 200)

    def test_all_new_fixtures_are_valid_json_and_marked_fixture_only(self) -> None:
        paths = sorted(BD_FIXTURES_DIR.glob("*.json")) + sorted(MKT_FIXTURES_DIR.glob("*.json"))
        self.assertGreaterEqual(len(paths), 10)
        for path in paths:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, path.name)
            self.assertTrue(data.get("fixture_only"), f"{path.name} debe incluir fixture_only: true")

    def test_inventory_fixtures_cover_required_cases(self) -> None:
        required = {
            "inventario.una-sucursal.json": 1,
            "inventario.varias-sucursales.json": 4,
            "inventario.cero-unidades.json": 1,
            "inventario.no-encontrado.json": 0,
        }
        for filename, expected_rows in required.items():
            data = json.loads((BD_FIXTURES_DIR / filename).read_text(encoding="utf-8"))
            sql = data["operation"]["arguments"]["sql"]
            self.assertIn("farmacia.vw_inventario_vigente", sql)
            result = data["sample"]["result"]
            self.assertEqual(result["total_filas"], expected_rows)
            self.assertEqual(len(result["filas"]), expected_rows)
            self.assertFalse(result["truncado"])

        zero_data = json.loads((BD_FIXTURES_DIR / "inventario.cero-unidades.json").read_text(encoding="utf-8"))
        self.assertEqual(zero_data["sample"]["result"]["filas"][0][-1], 0)

    def test_marketing_rfm_has_no_pii_and_cliente_excludes_prescription(self) -> None:
        rfm = json.loads((MKT_FIXTURES_DIR / "rfm-clientes.json").read_text(encoding="utf-8"))
        for row in rfm["rows"]:
            self.assertNotIn("nombre", row)
            self.assertNotIn("correo", row)

        prod_rel = json.loads(
            (MKT_FIXTURES_DIR / "productos-relacionados.cliente-vs-gerente.json").read_text(encoding="utf-8")
        )
        cliente_recs = prod_rel["samples_by_role"]["cliente"]["recomendaciones"]
        self.assertTrue(cliente_recs)
        for rec in cliente_recs:
            self.assertFalse(rec["requiere_receta"])
            self.assertTrue(rec["disponible"])

        reglas = json.loads((MKT_FIXTURES_DIR / "reglas-ejemplo.json").read_text(encoding="utf-8"))
        self.assertTrue(all(r["lift"] > 1.0 for r in reglas["reglas"]))

        metrics = json.loads((MKT_FIXTURES_DIR / "abandono-metrics-ejemplo.json").read_text(encoding="utf-8"))
        self.assertEqual(metrics["horizonte_dias"], 60)
        self.assertEqual(metrics["ventana_features_dias"], 90)
        self.assertEqual(len(metrics["onnx"]["features_order"]), metrics["onnx"]["input_shape"][1])


if __name__ == "__main__":
    unittest.main()
