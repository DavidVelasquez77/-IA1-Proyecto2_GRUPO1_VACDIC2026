import json
import re
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_DIR = ROOT / "contracts"
ROLES_PATH = CONTRACTS_DIR / "roles.yaml"
MEDICINA_MD = CONTRACTS_DIR / "medicina.md"
SOPORTE_MD = CONTRACTS_DIR / "soporte.md"
MED_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "medicina"
SOP_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "soporte"
MCP_FIXTURES_DIR = ROOT / "tests" / "fixtures" / "mcp"

SECRET_PATTERNS = (
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)


class MedicinaAndSoporteContractsTests(unittest.TestCase):
    def test_contracts_exist_and_cover_required_sections(self) -> None:
        self.assertTrue(MEDICINA_MD.is_file(), f"Falta el contrato: {MEDICINA_MD}")
        self.assertTrue(SOPORTE_MD.is_file(), f"Falta el contrato: {SOPORTE_MD}")

        med_text = MEDICINA_MD.read_text(encoding="utf-8")
        sop_text = SOPORTE_MD.read_text(encoding="utf-8")

        self.assertGreater(len(med_text.strip()), 1500)
        self.assertGreater(len(sop_text.strip()), 1500)

        for token in (
            "8001",
            "MEDICINA_MCP_URL",
            "janus",
            "farmacia.vw_inventario_vigente",
            "svc-medicina",
            "datos_del_paciente",
            "resultado_valido",
            "referencia_prioritaria",
            "sin_resultados",
            "informacion_insuficiente",
            "VALIDATION_ERROR",
            "INVENTORY_UNAVAILABLE",
            "FORBIDDEN_ROLE",
            "Decisión abierta",
            "base_datos_robotin_Calificación",
        ):
            self.assertIn(token, med_text, f"contracts/medicina.md debe documentar '{token}'")

        for token in (
            "8002",
            "SOPORTE_MCP_URL",
            "Ollama",
            "chromem-go",
            "nomic-embed-text",
            "fine-tuning",
            "producto,presentacion,categoria,laboratorio,precio_q,requiere_receta",
            "producto_id",
            "archivo",
            "fila",
            "seccion",
            "requiere_precision",
            "VALIDATION_ERROR",
            "FORBIDDEN_ROLE",
            "buscar_en_internet",
            "10` preguntas trampa",
        ):
            self.assertIn(token, sop_text, f"contracts/soporte.md debe documentar '{token}'")

        for token in (
            "existencias_cero_todas_sucursales",
            "sucursales_sin_existencias",
            "truncado: true",
            "resultado_parcial",
            "compuesto_analgesico_demo",
        ):
            self.assertIn(token, med_text, f"contracts/medicina.md debe documentar '{token}'")

        self.assertNotIn('"fuente_oficial": "DailyMed', med_text)

    def test_contracts_align_with_roles_yaml_capabilities(self) -> None:
        roles_data = yaml.safe_load(ROLES_PATH.read_text(encoding="utf-8"))
        med_text = MEDICINA_MD.read_text(encoding="utf-8")
        sop_text = SOPORTE_MD.read_text(encoding="utf-8")

        for section in ("tool_catalog", "resource_catalog", "prompt_catalog"):
            for cap in roles_data[section]["medicina"]:
                self.assertIn(cap, med_text, f"Falta capacidad '{cap}' en contracts/medicina.md")
            for cap in roles_data[section]["soporte"]:
                self.assertIn(cap, sop_text, f"Falta capacidad '{cap}' en contracts/soporte.md")

        self.assertNotIn("medicina", roles_data["roles"]["cliente"]["cards"])
        self.assertIn("medicina", roles_data["roles"]["farmaceutico"]["cards"])
        self.assertIn("medicina", roles_data["roles"]["gerente"]["cards"])

        self.assertNotIn("reindexar_catalogo", roles_data["roles"]["cliente"]["cards"]["soporte"]["tools"])
        self.assertNotIn("reindexar_catalogo", roles_data["roles"]["farmaceutico"]["cards"]["soporte"]["tools"])
        self.assertIn("reindexar_catalogo", roles_data["roles"]["gerente"]["cards"]["soporte"]["tools"])

    def test_all_fixtures_are_valid_json_marked_fixture_only_and_secret_free(self) -> None:
        expected_med = {
            "diagnosticar.valido.json",
            "diagnosticar.alarma.json",
            "recomendar.valido-y-descarte.json",
            "recomendar.datos-insuficientes.json",
            "parametros-invalidos.json",
            "inventario.una-sucursal.json",
            "inventario.todas-sucursales.json",
            "inventario.todas-sucursales-cero.json",
            "inventario.cero-unidades.json",
            "inventario.no-encontrado.json",
            "inventario.indisponible.json",
            "inventario.paginacion-truncada.json",
            "cliente-denegado.json",
        }
        expected_sop = {
            "consultar-precio.valido.json",
            "consultar-precio.sin-coincidencia.json",
            "consultar-precio.varias-presentaciones.json",
            "consultar-politica.valido.json",
            "buscar-producto.parametros-invalidos.json",
            "reindexar.cliente-denegado.json",
            "reindexar.gerente-valido.json",
            "pregunta-trampa.precio-falso.json",
        }

        actual_med = {p.name for p in MED_FIXTURES_DIR.glob("*.json")}
        actual_sop = {p.name for p in SOP_FIXTURES_DIR.glob("*.json")}
        self.assertEqual(actual_med, expected_med)
        self.assertEqual(actual_sop, expected_sop)

        all_paths = (
            sorted(MED_FIXTURES_DIR.glob("*.json"))
            + sorted(SOP_FIXTURES_DIR.glob("*.json"))
            + [MCP_FIXTURES_DIR / "medicina.success.json", MCP_FIXTURES_DIR / "soporte.success.json"]
        )
        for path in all_paths:
            raw = path.read_text(encoding="utf-8")
            for pattern in SECRET_PATTERNS:
                self.assertIsNone(pattern.search(raw), f"Posible secreto detectado en {path}")
            data = json.loads(raw)
            self.assertIsInstance(data, dict, path.name)
            self.assertIs(data.get("fixture_only"), True, f"{path.name} debe incluir fixture_only: true")

        for doc_path in (MEDICINA_MD, SOPORTE_MD):
            raw_doc = doc_path.read_text(encoding="utf-8")
            for pattern in SECRET_PATTERNS:
                self.assertIsNone(pattern.search(raw_doc), f"Posible secreto detectado en {doc_path}")

    def test_medicina_safety_and_inventory_distinctions(self) -> None:
        alarm = json.loads((MED_FIXTURES_DIR / "diagnosticar.alarma.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertTrue(alarm["requiere_referencia"])
        self.assertEqual(alarm["estado"], "referencia_prioritaria")
        self.assertEqual(alarm["recomendaciones"], [])

        insuff = json.loads((MED_FIXTURES_DIR / "recomendar.datos-insuficientes.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertEqual(insuff["estado"], "informacion_insuficiente")
        self.assertEqual(insuff["recomendaciones"], [])

        inv_zero = json.loads((MED_FIXTURES_DIR / "inventario.cero-unidades.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertEqual(inv_zero["total_filas"], 1)
        self.assertEqual(inv_zero["items"][0]["existencias"], 0)
        self.assertEqual(inv_zero["motivo"], "existencias_cero")

        inv_missing = json.loads((MED_FIXTURES_DIR / "inventario.no-encontrado.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertEqual(inv_missing["total_filas"], 0)
        self.assertEqual(inv_missing["items"], [])
        self.assertEqual(inv_missing["motivo"], "no_encontrado")

        inv_down = json.loads((MED_FIXTURES_DIR / "inventario.indisponible.json").read_text(encoding="utf-8"))
        self.assertTrue(inv_down["expected"]["do_not_claim_zero_stock"])
        self.assertEqual(inv_down["sample"]["result"]["error_code"], "INVENTORY_UNAVAILABLE")

        inv_all = json.loads((MED_FIXTURES_DIR / "inventario.todas-sucursales.json").read_text(encoding="utf-8"))
        self.assertNotIn("existencias > 0", inv_all["upstream_base_datos"]["sql"].lower())
        inv_all_res = inv_all["sample"]["result"]
        self.assertTrue(all(item["existencias"] > 0 for item in inv_all_res["items"]))
        self.assertEqual(len({item["producto_id"] for item in inv_all_res["items"]}), 2)
        self.assertTrue(inv_all_res["sucursales_sin_existencias"])
        self.assertEqual(inv_all_res["sucursales_sin_existencias"][0]["existencias"], 0)

        denied = json.loads((MED_FIXTURES_DIR / "cliente-denegado.json").read_text(encoding="utf-8"))
        self.assertEqual(denied["role"], "cliente")
        self.assertIs(denied["expected"]["data_returned"], False)
        self.assertEqual(denied["expected"]["error_code"], "FORBIDDEN_ROLE")

    def test_medicina_truncation_and_all_branches_zero_distinction(self) -> None:
        all_zero = json.loads((MED_FIXTURES_DIR / "inventario.todas-sucursales-cero.json").read_text(encoding="utf-8"))
        self.assertNotIn("existencias > 0", all_zero["upstream_base_datos"]["sql"].lower())
        all_zero_res = all_zero["sample"]["result"]
        self.assertEqual(all_zero_res["estado"], "sin_resultados")
        self.assertEqual(all_zero_res["motivo"], "existencias_cero_todas_sucursales")
        self.assertGreaterEqual(all_zero_res["total_filas_consultadas"], 1)
        self.assertEqual(all_zero_res["items"], [])
        self.assertTrue(all_zero_res["sucursales_sin_existencias"])
        self.assertTrue(all(r["existencias"] == 0 for r in all_zero_res["sucursales_sin_existencias"]))

        paged = json.loads((MED_FIXTURES_DIR / "inventario.paginacion-truncada.json").read_text(encoding="utf-8"))
        pages = paged["upstream_base_datos"]["pages"]
        self.assertTrue(pages[0]["truncado"])
        self.assertFalse(pages[1]["truncado"])
        self.assertIn("(producto_id, sucursal_id) >", pages[1]["sql"])
        self.assertEqual(paged["sample"]["result"]["paginas_consultadas"], 2)
        self.assertFalse(paged["sample"]["result"]["resultado_parcial"])
        self.assertTrue(paged["sample"]["fallback_partial_result"]["resultado_parcial"])
        self.assertTrue(paged["sample"]["fallback_partial_result"]["truncado"])

    def test_medicina_recommendation_uses_fictitious_drug_and_undocumented_dosage(self) -> None:
        rec = json.loads((MED_FIXTURES_DIR / "recomendar.valido-y-descarte.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertTrue(rec["es_simulado"])
        item = rec["recomendaciones"][0]
        self.assertIn("demo", item["principio_activo"])
        self.assertIs(item["dosis_referencia"]["disponible"], False)
        self.assertIsNone(item["dosis_referencia"]["valor"])
        self.assertIsNone(item["dosis_referencia"]["fuente_oficial"])
        self.assertEqual(rec["descartados"][0]["categoria_descarte"], "alergia")

    def test_soporte_citations_precision_and_no_invented_prices(self) -> None:
        valid_price = json.loads((SOP_FIXTURES_DIR / "consultar-precio.valido.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertTrue(valid_price["encontrado"])
        self.assertEqual(valid_price["fuente"]["tipo"], "catalogo_csv")
        self.assertTrue(valid_price["fuente"]["archivo"])
        self.assertGreaterEqual(valid_price["fuente"]["fila"], 2)

        valid_policy = json.loads((SOP_FIXTURES_DIR / "consultar-politica.valido.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertTrue(valid_policy["encontrado"])
        self.assertEqual(valid_policy["fuente"]["tipo"], "politica_md")
        self.assertTrue(valid_policy["fuente"]["archivo"])
        self.assertTrue(valid_policy["fuente"]["seccion"])

        multi = json.loads((SOP_FIXTURES_DIR / "consultar-precio.varias-presentaciones.json").read_text(encoding="utf-8"))["sample"]["result"]
        self.assertFalse(multi["encontrado"])
        self.assertTrue(multi["requiere_precision"])
        self.assertIsNone(multi["precio_q"])
        self.assertGreaterEqual(len(multi["opciones"]), 2)
        for opt in multi["opciones"]:
            self.assertIn("archivo", opt["fuente"])
            self.assertIn("fila", opt["fuente"])

        for filename in ("consultar-precio.sin-coincidencia.json", "pregunta-trampa.precio-falso.json"):
            res = json.loads((SOP_FIXTURES_DIR / filename).read_text(encoding="utf-8"))["sample"]["result"]
            self.assertFalse(res["encontrado"])
            self.assertIsNone(res["precio_q"])
            self.assertIsNone(res["precio_formateado"])

        denied = json.loads((SOP_FIXTURES_DIR / "reindexar.cliente-denegado.json").read_text(encoding="utf-8"))
        self.assertEqual(denied["role"], "cliente")
        self.assertIs(denied["expected"]["data_returned"], False)
        self.assertEqual(denied["expected"]["error_code"], "FORBIDDEN_ROLE")


if __name__ == "__main__":
    unittest.main()
