import json
import re
import statistics
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONTRACT_MD = ROOT / "contracts" / "reglas-asociacion.md"
REGLAS_DIR = ROOT / "tests" / "fixtures" / "reglas"
MARKETING_REGLAS_EXAMPLE = ROOT / "tests" / "fixtures" / "marketing" / "reglas-ejemplo.json"

PAQUETE_JSON = REGLAS_DIR / "reglas-paquete-ejemplo.json"
METRICS_JSON = REGLAS_DIR / "metrics-ejemplo.json"
ESCENARIOS_JSON = REGLAS_DIR / "escenarios-evaluacion.json"

SECRET_OR_PII_PATTERNS = (
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"postgres(ql)?://[^\s*]+:[^\s*@]+@", re.IGNORECASE),
)
FORBIDDEN_PII_FIELDS = {"nombre", "correo", "fecha_nacimiento", "municipio"}


class ReglasAsociacionContractsTests(unittest.TestCase):
    def test_contract_document_exists_and_covers_required_methodology(self) -> None:
        self.assertTrue(CONTRACT_MD.is_file(), f"Falta el contrato: {CONTRACT_MD}")
        text = CONTRACT_MD.read_text(encoding="utf-8")
        self.assertGreater(len(text.strip()), 3000)

        for token in (
            "producto_id",
            "presencia binaria",
            "America/Guatemala",
            "cliente_id IS NULL",
            "venta.fecha::date <= fecha_corte",
            "fpgrowth",
            "lift <= 1.0",
            "acierto@5",
            "COUNT(DISTINCT venta_id)",
            "unidades_vendidas DESC",
            "canastas_insuficientes_un_item",
            "multi_antecedente",
            "solo_un_antecedente_en_consulta_simple",
            "requiere_receta == true",
            "existencias <= 0",
            "farmacia.vw_inventario_vigente",
            "python -m fase2.reglas --config config/fase2.yaml",
            "reglas_reporte.html",
            "models/manifest.json",
        ):
            self.assertIn(token, text, f"contracts/reglas-asociacion.md debe cubrir '{token}'")

    def test_fixtures_are_valid_json_marked_fixture_only_and_free_of_secrets_or_pii(self) -> None:
        expected_files = {
            "reglas-paquete-ejemplo.json",
            "metrics-ejemplo.json",
            "escenarios-evaluacion.json",
        }
        actual_files = {p.name for p in REGLAS_DIR.glob("*.json")}
        self.assertEqual(actual_files, expected_files)

        for doc_or_fixture in (CONTRACT_MD, PAQUETE_JSON, METRICS_JSON, ESCENARIOS_JSON):
            raw = doc_or_fixture.read_text(encoding="utf-8")
            for pattern in SECRET_OR_PII_PATTERNS:
                self.assertIsNone(pattern.search(raw), f"Patrón sensible encontrado en {doc_or_fixture.name}")

        for path in (PAQUETE_JSON, METRICS_JSON, ESCENARIOS_JSON):
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, path.name)
            self.assertIs(data.get("fixture_only"), True, f"{path.name} debe declarar fixture_only: true")
            self.assertTrue(FORBIDDEN_PII_FIELDS.isdisjoint(data.keys()))

    def test_paquete_and_metrics_align_with_each_other_and_marketing_schema(self) -> None:
        paquete = json.loads(PAQUETE_JSON.read_text(encoding="utf-8"))
        metrics = json.loads(METRICS_JSON.read_text(encoding="utf-8"))
        marketing_ref = json.loads(MARKETING_REGLAS_EXAMPLE.read_text(encoding="utf-8"))

        for meta_key in ("schema_version", "reglas_version", "run_id", "fecha_corte", "es_fixture", "parametros"):
            self.assertEqual(paquete[meta_key], metrics[meta_key], f"Desalineación en '{meta_key}'")

        # Compatibilidad de claves requeridas por Marketing (#10/#20)
        for mkt_key in ("schema_version", "reglas_version", "run_id", "fecha_corte", "es_fixture", "parametros", "reglas"):
            self.assertIn(mkt_key, marketing_ref)
            self.assertIn(mkt_key, paquete)
        self.assertTrue(paquete["parametros"]["solo_un_antecedente_en_consulta_simple"])

        reglas = paquete["reglas"]
        self.assertGreaterEqual(len(reglas), 4)
        for r in reglas:
            for req_field in (
                "antecedentes",
                "antecedentes_nombres",
                "consecuentes",
                "consecuentes_nombres",
                "soporte",
                "confianza",
                "lift",
                "tipo_regla",
            ):
                self.assertIn(req_field, r)
            self.assertGreater(r["soporte"], 0.0)
            self.assertLessEqual(r["soporte"], 1.0)
            self.assertGreater(r["confianza"], 0.0)
            self.assertLessEqual(r["confianza"], 1.0)
            self.assertGreater(r["lift"], 1.0)
            self.assertIn(r["tipo_regla"], {"simple", "multi_antecedente"})
            if r["tipo_regla"] == "simple":
                self.assertEqual(len(r["antecedentes"]), 1)
            else:
                self.assertGreater(len(r["antecedentes"]), 1)

        perfiles = {r.get("perfil_ejemplo") for r in reglas}
        self.assertTrue(
            {"candidato_permitido", "candidato_con_receta", "candidato_sin_stock"} <= perfiles,
            "El paquete de ejemplo debe cubrir permitido, con receta y sin stock",
        )
        self.assertTrue(any(r["tipo_regla"] == "multi_antecedente" for r in reglas))

        # Orden determinista: lift DESC, confianza DESC, soporte DESC, consecuente_id ASC
        sort_keys = [
            (-r["lift"], -r["confianza"], -r["soporte"], r["consecuentes"][0], len(r["antecedentes"]), tuple(r["antecedentes"]))
            for r in reglas
        ]
        self.assertEqual(sort_keys, sorted(sort_keys), "Las reglas deben venir ordenadas determinísticamente")

        resumen = metrics["resumen_reglas"]
        self.assertEqual(resumen["total_reglas_exportadas"], len(reglas))
        self.assertEqual(resumen["reglas_simples"], sum(1 for r in reglas if r["tipo_regla"] == "simple"))
        self.assertEqual(resumen["reglas_multi_antecedente"], sum(1 for r in reglas if r["tipo_regla"] == "multi_antecedente"))
        lifts = [r["lift"] for r in reglas]
        self.assertAlmostEqual(resumen["lift_max"], max(lifts), places=6)
        self.assertAlmostEqual(resumen["lift_mediana"], statistics.median(lifts), places=6)

        datos = metrics["datos"]
        self.assertEqual(
            datos["canastas_prueba_totales"],
            datos["canastas_evaluables_prueba"] + datos["canastas_insuficientes_un_item_prueba"],
        )
        ev = metrics["evaluacion_top_5"]
        self.assertEqual(
            datos["total_consultas_evaluadas"],
            ev["consultas_con_candidatos_reglas"] + ev["consultas_sin_candidatos_reglas"],
        )
        self.assertAlmostEqual(
            ev["cobertura_reglas"],
            ev["consultas_con_candidatos_reglas"] / datos["total_consultas_evaluadas"],
            places=6,
        )
        expected_mejora = ((ev["acierto_reglas"] - ev["acierto_baseline_mas_vendidos"]) / ev["acierto_baseline_mas_vendidos"]) * 100.0
        self.assertAlmostEqual(ev["mejora_relativa_pct"], expected_mejora, places=4)

    def test_escenarios_evaluacion_arithmetic_and_edge_cases(self) -> None:
        data = json.loads(ESCENARIOS_JSON.read_text(encoding="utf-8"))
        top_k = data["top_k"]
        self.assertEqual(top_k, 5)

        esc = data["escenarios_nombrados"]
        self.assertTrue(
            {"recomendacion_valida", "consulta_sin_recomendacion", "canasta_insuficiente", "regla_multi_antecedente_no_aplicable"}
            <= set(esc.keys())
        )
        self.assertFalse(esc["canasta_insuficiente"]["evaluable"])
        self.assertEqual(esc["canasta_insuficiente"]["consultas_generadas"], 0)
        self.assertFalse(esc["consulta_sin_recomendacion"]["tiene_candidatos_reglas"])
        self.assertEqual(esc["consulta_sin_recomendacion"]["hit_reglas"], 0)
        self.assertFalse(esc["regla_multi_antecedente_no_aplicable"]["aplicada_a_consulta_simple"])

        # Recalcular ranking baseline: COUNT(DISTINCT venta_id) DESC, unidades DESC, producto_id ASC
        baseline_sorted = sorted(
            data["baseline_entrenamiento"],
            key=lambda row: (-row["ventas_distintas"], -row["unidades_vendidas"], row["producto_id"]),
        )
        self.assertEqual([r["producto_id"] for r in baseline_sorted], [r["producto_id"] for r in data["baseline_entrenamiento"]])
        baseline_ids = [r["producto_id"] for r in baseline_sorted]

        # Recalcular consultas generadas a partir de canastas evaluables (|B| >= 2)
        baskets_by_id = {b["venta_id"]: b for b in data["canastas_prueba"]}
        expected_queries = []
        for b in data["canastas_prueba"]:
            if not b["evaluable"]:
                self.assertEqual(len(b["items"]), 1)
                continue
            self.assertGreaterEqual(len(b["items"]), 2)
            for item in sorted(b["items"]):
                expected_queries.append((b["venta_id"], item))

        actual_queries = [(q["venta_id"], q["consulta_producto_id"]) for q in data["consultas_evaluadas"]]
        self.assertEqual(actual_queries, expected_queries)

        # Verificar que ninguna consulta simple dispare reglas multi_antecedente y recalcular hits
        simple_rules = sorted(
            [r for r in data["reglas_disponibles"] if r["tipo_regla"] == "simple" and r["lift"] > 1.0],
            key=lambda r: (-r["lift"], -r["confianza"], -r["soporte"], r["consecuentes"][0]),
        )
        multi_products = {
            r["consecuentes"][0]
            for r in data["reglas_disponibles"]
            if r["tipo_regla"] == "multi_antecedente" and 107 in r["antecedentes"]
        }

        rule_hits = 0
        baseline_hits = 0
        covered = 0
        for q in data["consultas_evaluadas"]:
            pid = q["consulta_producto_id"]
            target = set(baskets_by_id[q["venta_id"]]["items"]) - {pid}
            self.assertEqual(set(q["objetivos_esperados"]), target)

            recs = []
            for r in simple_rules:
                if r["antecedentes"] == [pid]:
                    cand = r["consecuentes"][0]
                    if cand != pid and cand not in recs:
                        recs.append(cand)
            recs = recs[:top_k]
            self.assertEqual(q["recomendaciones_reglas"], recs)
            if pid == 107:
                self.assertTrue(multi_products.isdisjoint(set(recs)), "Consulta simple no debe usar regla multi_antecedente")

            expected_hit_r = 1 if (set(recs) & target) else 0
            self.assertEqual(q["hit_reglas"], expected_hit_r)
            rule_hits += expected_hit_r
            if recs:
                covered += 1

            expected_base = [x for x in baseline_ids if x != pid][:top_k]
            self.assertEqual(q["recomendaciones_baseline"], expected_base)
            expected_hit_b = 1 if (set(expected_base) & target) else 0
            self.assertEqual(q["hit_baseline"], expected_hit_b)
            baseline_hits += expected_hit_b

        total_q = len(data["consultas_evaluadas"])
        res = data["resumen_aritmetico"]
        self.assertEqual(res["total_canastas_prueba"], len(data["canastas_prueba"]))
        self.assertEqual(res["canastas_evaluables"], sum(1 for b in data["canastas_prueba"] if b["evaluable"]))
        self.assertEqual(res["canastas_insuficientes_un_item"], sum(1 for b in data["canastas_prueba"] if not b["evaluable"]))
        self.assertEqual(res["total_consultas"], total_q)
        self.assertEqual(res["consultas_con_candidatos_reglas"], covered)
        self.assertEqual(res["consultas_sin_candidatos_reglas"], total_q - covered)
        self.assertAlmostEqual(res["cobertura_reglas"], covered / total_q, places=6)
        self.assertAlmostEqual(res["acierto_reglas"], rule_hits / total_q, places=6)
        self.assertAlmostEqual(res["acierto_top_5_sobre_cubiertas"], rule_hits / covered, places=6)
        self.assertAlmostEqual(res["acierto_baseline_mas_vendidos"], baseline_hits / total_q, places=6)
        expected_mejora = ((rule_hits / total_q) - (baseline_hits / total_q)) / (baseline_hits / total_q) * 100.0
        self.assertAlmostEqual(res["mejora_relativa_pct"], expected_mejora, places=4)


if __name__ == "__main__":
    unittest.main()
