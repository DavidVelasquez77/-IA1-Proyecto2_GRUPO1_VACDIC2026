import json
import math
import re
import statistics
import unittest
from collections import Counter
from copy import deepcopy
from itertools import combinations, permutations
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
        self._validate_escenarios_from_explicit_baskets(data)

    def _validate_escenarios_from_explicit_baskets(self, data: dict) -> None:
        """Valida escenarios derivando conteos, baseline y reglas simples desde canastas_entrenamiento."""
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

        # 1. Derivar conteos y unidades directamente desde las canastas explícitas
        baskets = data["canastas_entrenamiento"]
        n_total = len(baskets)
        respaldo = data["respaldo_transaccional_sintetico"]
        self.assertEqual(respaldo["total_canastas_entrenamiento"], n_total)
        venta_ids = [b["venta_id"] for b in baskets]
        self.assertEqual(len(venta_ids), len(set(venta_ids)), "venta_id repetido en canastas_entrenamiento")

        basket_sets: list[set[int]] = []
        item_sales: Counter[int] = Counter()
        item_units: Counter[int] = Counter()
        for b in baskets:
            cant = b["cantidades"]
            self.assertGreater(len(cant), 0)
            items_in_basket: set[int] = set()
            for k, qty in cant.items():
                pid = int(k)
                self.assertGreater(qty, 0)
                items_in_basket.add(pid)
                item_sales[pid] += 1
                item_units[pid] += qty
            basket_sets.append(items_in_basket)

        # Verificar conteos declarados contra las canastas explícitas
        conteos = respaldo["conteos_conjuntos"]
        for key_str, declared_count in conteos.items():
            req_items = {int(x) for x in key_str.split("+")}
            actual_count = sum(1 for s in basket_sets if req_items.issubset(s))
            self.assertEqual(declared_count, actual_count, f"Conteo {key_str} no coincide con canastas_entrenamiento")

        # Recalcular ranking baseline desde cero: COUNT(DISTINCT venta_id) DESC, unidades DESC, producto_id ASC
        derived_baseline = [
            {"producto_id": pid, "ventas_distintas": item_sales[pid], "unidades_vendidas": item_units[pid]}
            for pid in sorted(item_sales.keys(), key=lambda p: (-item_sales[p], -item_units[p], p))
        ]
        declared_baseline = data["baseline_entrenamiento"]
        self.assertGreater(len(declared_baseline), 0)
        for idx, row in enumerate(declared_baseline):
            self.assertEqual(row["producto_id"], derived_baseline[idx]["producto_id"])
            self.assertEqual(row["ventas_distintas"], derived_baseline[idx]["ventas_distintas"])
            self.assertEqual(row["unidades_vendidas"], derived_baseline[idx]["unidades_vendidas"])
        baseline_ids = [r["producto_id"] for r in derived_baseline]

        # 2. Derivar exhaustivamente TODAS las reglas simples elegibles (incluidas inversas)
        min_sup = respaldo["min_support"]
        min_conf = respaldo["min_confidence"]
        min_lift = respaldo["min_lift"]
        expected_simple_rules: dict[tuple[int, int], tuple[float, float, float]] = {}
        for a, b in permutations(sorted(item_sales.keys()), 2):
            c_a = item_sales[a]
            c_b = item_sales[b]
            c_ab = sum(1 for s in basket_sets if a in s and b in s)
            if c_ab == 0:
                continue
            sop = c_ab / n_total
            conf = c_ab / c_a
            lift = (c_ab * n_total) / (c_a * c_b)
            if sop >= min_sup and conf >= min_conf and lift > min_lift:
                expected_simple_rules[(a, b)] = (sop, conf, lift)

        actual_simple_rules = {
            (r["antecedentes"][0], r["consecuentes"][0]): r
            for r in data["reglas_disponibles"]
            if r["tipo_regla"] == "simple"
        }
        self.assertEqual(
            set(actual_simple_rules.keys()),
            set(expected_simple_rules.keys()),
            "reglas_disponibles debe contener exactamente todas las reglas simples elegibles derivadas de canastas_entrenamiento",
        )
        for pair, (sop, conf, lift) in expected_simple_rules.items():
            r = actual_simple_rules[pair]
            self.assertTrue(math.isclose(r["soporte"], sop, abs_tol=1e-4))
            self.assertTrue(math.isclose(r["confianza"], conf, abs_tol=1e-4))
            self.assertTrue(math.isclose(r["lift"], lift, abs_tol=1e-4))

        # Verificar también las reglas multi_antecedente declaradas contra canastas_entrenamiento
        for r in data["reglas_disponibles"]:
            if r["tipo_regla"] == "multi_antecedente":
                ant_set = set(r["antecedentes"])
                cons_set = set(r["consecuentes"])
                c_ant = sum(1 for s in basket_sets if ant_set.issubset(s))
                c_cons = sum(1 for s in basket_sets if cons_set.issubset(s))
                c_all = sum(1 for s in basket_sets if (ant_set | cons_set).issubset(s))
                self.assertTrue(math.isclose(r["soporte"], c_all / n_total, abs_tol=1e-4))
                self.assertTrue(math.isclose(r["confianza"], c_all / c_ant, abs_tol=1e-4))
                self.assertTrue(math.isclose(r["lift"], (c_all * n_total) / (c_ant * c_cons), abs_tol=1e-4))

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

        # Consistencia entre baseline_entrenamiento y respaldo_transaccional_sintetico
        conteos = data["respaldo_transaccional_sintetico"]["conteos_conjuntos"]
        for row in data["baseline_entrenamiento"]:
            key = str(row["producto_id"])
            if key in conteos:
                self.assertEqual(row["ventas_distintas"], conteos[key])

    def _assert_rule_dataset_mathematically_consistent(
        self,
        rules: list[dict],
        respaldo: dict,
        min_support: float,
        min_confidence: float,
        min_lift: float,
        dataset_name: str,
        abs_tol: float = 1e-4,
    ) -> None:
        """Verifica fórmulas desde conteos, realizabilidad, consistencia P(A)/P(B) y simetría inversa."""
        n_total = respaldo["total_canastas_entrenamiento"]
        counts = respaldo["conteos_conjuntos"]
        self.assertGreater(n_total, 0)

        def key_for(items: list[int] | tuple[int, ...]) -> str:
            return "+".join(str(x) for x in sorted(items))

        # 1. Orden determinista
        sort_keys = [
            (-r["lift"], -r["confianza"], -r["soporte"], r["consecuentes"][0], len(r["antecedentes"]), tuple(r["antecedentes"]))
            for r in rules
        ]
        self.assertEqual(sort_keys, sorted(sort_keys), f"{dataset_name}: orden determinista inválido")

        by_antecedent: dict[tuple[int, ...], list[tuple[float, float]]] = {}
        by_consequent: dict[tuple[int, ...], list[tuple[float, float, float]]] = {}
        pair_map: dict[tuple[tuple[int, ...], tuple[int, ...]], dict] = {}

        for r in rules:
            ant = tuple(sorted(r["antecedentes"]))
            cons = tuple(sorted(r["consecuentes"]))
            union_items = sorted(set(ant) | set(cons))
            self.assertTrue(set(ant).isdisjoint(set(cons)), f"{dataset_name}: antecedente y consecuente traslapados")

            k_ant, k_cons, k_union = key_for(ant), key_for(cons), key_for(union_items)
            self.assertIn(k_ant, counts, f"{dataset_name}: falta conteo de {k_ant}")
            self.assertIn(k_cons, counts, f"{dataset_name}: falta conteo de {k_cons}")
            self.assertIn(k_union, counts, f"{dataset_name}: falta conteo de {k_union}")

            c_ant = counts[k_ant]
            c_cons = counts[k_cons]
            c_union = counts[k_union]

            # Realizabilidad por inclusión-exclusión en N canastas
            self.assertGreater(c_union, 0)
            self.assertLessEqual(c_union, min(c_ant, c_cons))
            self.assertLessEqual(c_ant + c_cons - c_union, n_total)
            if len(union_items) >= 3:
                for pair in combinations(union_items, 2):
                    pk = key_for(pair)
                    if pk in counts:
                        self.assertLessEqual(c_union, counts[pk], f"{dataset_name}: c({k_union}) > c({pk})")

            # Recálculo exacto desde N y conteos enteros
            expected_sop = c_union / n_total
            expected_conf = c_union / c_ant
            expected_lift = (c_union * n_total) / (c_ant * c_cons)

            self.assertTrue(math.isclose(r["soporte"], expected_sop, abs_tol=abs_tol), f"{dataset_name} {ant}->{cons} soporte")
            self.assertTrue(math.isclose(r["confianza"], expected_conf, abs_tol=abs_tol), f"{dataset_name} {ant}->{cons} confianza")
            self.assertTrue(math.isclose(r["lift"], expected_lift, abs_tol=abs_tol), f"{dataset_name} {ant}->{cons} lift")

            self.assertGreaterEqual(r["soporte"], min_support)
            self.assertGreaterEqual(r["confianza"], min_confidence)
            self.assertGreater(r["lift"], min_lift)

            p_a_inferred = r["soporte"] / r["confianza"]
            p_b_inferred = r["confianza"] / r["lift"]
            self.assertTrue(0.0 < p_a_inferred <= 1.0 + abs_tol)
            self.assertTrue(0.0 < p_b_inferred <= 1.0 + abs_tol)
            self.assertLessEqual(r["soporte"], min(p_a_inferred, p_b_inferred) + abs_tol)

            by_antecedent.setdefault(ant, []).append((p_a_inferred, c_ant / n_total))
            by_consequent.setdefault(cons, []).append((p_b_inferred, c_cons / n_total, r["soporte"]))
            pair_map[(ant, cons)] = r

        # 2. Consistencia de P(A) y P(B) al compartir antecedente o consecuente
        for ant, entries in by_antecedent.items():
            ref_pa, expected_pa = entries[0]
            for pa, exp in entries:
                self.assertTrue(math.isclose(pa, ref_pa, abs_tol=abs_tol), f"{dataset_name}: P({ant}) inconsistente")
                self.assertTrue(math.isclose(pa, expected_pa, abs_tol=abs_tol))

        for cons, entries in by_consequent.items():
            ref_pb, expected_pb, _ = entries[0]
            for pb, exp, sop in entries:
                self.assertTrue(math.isclose(pb, ref_pb, abs_tol=abs_tol), f"{dataset_name}: P({cons}) inconsistente")
                self.assertTrue(math.isclose(pb, expected_pb, abs_tol=abs_tol))
                self.assertLessEqual(sop, pb + abs_tol)

        # 3. Simetría exacta de soporte y lift en todos los pares inversos
        inverse_pairs_checked = 0
        for (ant, cons), r_ab in pair_map.items():
            if (cons, ant) in pair_map and ant < cons:
                r_ba = pair_map[(cons, ant)]
                inverse_pairs_checked += 1
                self.assertTrue(math.isclose(r_ab["soporte"], r_ba["soporte"], abs_tol=abs_tol))
                self.assertTrue(math.isclose(r_ab["lift"], r_ba["lift"], abs_tol=abs_tol))
                expected_sym_lift = (r_ab["confianza"] * r_ba["confianza"]) / r_ab["soporte"]
                self.assertTrue(math.isclose(r_ab["lift"], expected_sym_lift, abs_tol=abs_tol))

        self.assertGreaterEqual(inverse_pairs_checked, 1, f"{dataset_name}: debe incluir al menos un par inverso verificable")

        # 4. Ninguna regla simple realizable desde conteos_conjuntos puede omitirse si supera umbrales
        single_items = sorted(int(k) for k in counts if "+" not in k)
        for a, b in permutations(single_items, 2):
            pair_key = key_for([a, b])
            if pair_key not in counts:
                continue
            c_a = counts[str(a)]
            c_b = counts[str(b)]
            c_ab = counts[pair_key]
            sop = c_ab / n_total
            conf = c_ab / c_a
            lift = (c_ab * n_total) / (c_a * c_b)
            if sop >= min_support and conf >= min_confidence and lift > min_lift:
                self.assertIn(
                    ((a,), (b,)),
                    pair_map,
                    f"{dataset_name}: falta regla simple elegible {a} -> {b} (sop={sop:.4f}, conf={conf:.4f}, lift={lift:.4f})",
                )

    def test_omitting_eligible_simple_rule_changing_top5_fails(self) -> None:
        original = json.loads(ESCENARIOS_JSON.read_text(encoding="utf-8"))

        # Caso A: se omite 107 -> 109 (cambia top-5 de [109, 108] a [108]) sin ajustar consultas
        mutated_without_query_update = deepcopy(original)
        mutated_without_query_update["reglas_disponibles"] = [
            r
            for r in mutated_without_query_update["reglas_disponibles"]
            if not (r["antecedentes"] == [107] and r["consecuentes"] == [109])
        ]
        with self.assertRaises(AssertionError):
            self._validate_escenarios_from_explicit_baskets(mutated_without_query_update)

        # Caso B: incluso si se recalcularan las recomendaciones al top-5 reducido [108],
        # la derivación exhaustiva desde canastas_entrenamiento detecta la omisión de 107 -> 109.
        mutated_with_query_update = deepcopy(mutated_without_query_update)
        for q in mutated_with_query_update["consultas_evaluadas"]:
            if q["consulta_producto_id"] == 107:
                q["recomendaciones_reglas"] = [108]
                q["hit_reglas"] = 0
        with self.assertRaises(AssertionError):
            self._validate_escenarios_from_explicit_baskets(mutated_with_query_update)

    def test_paquete_and_escenarios_satisfy_exact_formulas_and_inverse_symmetry(self) -> None:
        paquete = json.loads(PAQUETE_JSON.read_text(encoding="utf-8"))
        p_params = paquete["parametros"]
        self._assert_rule_dataset_mathematically_consistent(
            rules=paquete["reglas"],
            respaldo=paquete["respaldo_transaccional_sintetico"],
            min_support=p_params["min_support"],
            min_confidence=p_params["min_confidence"],
            min_lift=p_params["min_lift"],
            dataset_name="reglas-paquete-ejemplo.json",
        )

        esc = json.loads(ESCENARIOS_JSON.read_text(encoding="utf-8"))
        e_respaldo = esc["respaldo_transaccional_sintetico"]
        self._assert_rule_dataset_mathematically_consistent(
            rules=esc["reglas_disponibles"],
            respaldo=e_respaldo,
            min_support=e_respaldo["min_support"],
            min_confidence=e_respaldo["min_confidence"],
            min_lift=e_respaldo["min_lift"],
            dataset_name="escenarios-evaluacion.json",
        )


if __name__ == "__main__":
    unittest.main()
