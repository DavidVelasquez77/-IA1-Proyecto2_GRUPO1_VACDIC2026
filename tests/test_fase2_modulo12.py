"""Regresiones del protocolo temporal y de la evidencia comercial del módulo 12."""

from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import pandas as pd

from fase2.reglas.config import load_config
from fase2.reglas.calibration import calibrate_minima
from fase2.reglas.data import historical_evaluation_split, prepare_baskets
from fase2.reglas.evaluation import build_merchandising_proposals, evaluate_top_k, explain_surprising_rule
from fase2.reglas.mining import compute_bestsellers_baseline, mine_association_rules


class Modulo12Tests(unittest.TestCase):
    def test_calibration_never_uses_outer_test(self):
        root = Path(__file__).resolve().parents[1]
        cfg = replace(load_config(root / 'fase2/reglas/config.example.yaml'),
                      cutoff=date(2026, 10, 31), eval_weeks=2, min_support=0.1, min_confidence=0.2)
        catalog = pd.DataFrame([{'producto_id': i, 'nombre': str(i)} for i in (1, 2, 3)])
        dates = ['2026-09-01', '2026-09-02', '2026-09-03', '2026-10-05', '2026-10-06', '2026-10-20']
        sales = pd.DataFrame([{'venta_id': i, 'fecha': d} for i, d in enumerate(dates, 1)])
        details = pd.DataFrame([{'venta_id': i, 'producto_id': p, 'cantidad': 1, 'precio_unitario': 10}
                                for i in range(1, 7) for p in (1, 2)])
        prepared = prepare_baskets({'producto': catalog, 'venta': sales, 'detalle_venta': details}, cfg)
        start = historical_evaluation_split(prepared, cfg)[3]
        expected = calibrate_minima(prepared, cfg, start)
        details.loc[details.venta_id == 6, 'producto_id'] = 3
        changed = prepare_baskets({'producto': catalog, 'venta': sales, 'detalle_venta': details}, cfg)
        self.assertEqual(expected, calibrate_minima(changed, cfg, start))
        self.assertEqual(expected['estado'], 'evaluado')

    def test_snapshot_excludes_quarantined_rows_and_keeps_metadata(self):
        from fase2.limpieza.analitica import MARCA, aplicar_snapshot_analitico
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'datos').mkdir()
            (root / MARCA).write_text('{}', encoding='utf8')
            pd.DataFrame([{'venta_id': 1, 'fecha': '2026-01-01'}]).to_csv(root / 'datos/ventas.csv', index=False)
            pd.DataFrame([{'detalle_id': 1, 'venta_id': 1, 'producto_id': 1, 'cantidad': 2}]).to_csv(root / 'datos/detalle.csv', index=False)
            pd.DataFrame([{'producto_id': 1, 'nombre': 'Normalizado'}]).to_csv(root / 'datos/producto.csv', index=False)
            tables = {
                'venta': pd.DataFrame([{'venta_id': 1, 'fecha': 'vieja', 'cliente_id': 15}, {'venta_id': 2, 'fecha': 'otra', 'cliente_id': 27}]),
                'detalle_venta': pd.DataFrame([{'detalle_id': 1, 'venta_id': 1, 'producto_id': 1, 'cantidad': 1}]),
                'producto': pd.DataFrame([{'producto_id': 1, 'nombre': 'Original', 'costo': 8}]),
            }
            cleaned = aplicar_snapshot_analitico(tables, root)
            self.assertEqual(cleaned['venta'].venta_id.tolist(), [1])
            self.assertEqual(cleaned['venta'].cliente_id.tolist(), [15])
            self.assertEqual(cleaned['detalle_venta'].cantidad.tolist(), [2])
            self.assertEqual(cleaned['producto'].nombre.tolist(), ['Normalizado'])
            self.assertEqual(cleaned['producto'].costo.tolist(), [8])

    def test_config_prefers_authorized_database_over_example_dump(self):
        root = Path(__file__).resolve().parents[1]
        with patch.dict('os.environ', {'FASE2_DATABASE_URL': 'postgresql://example.invalid/test'}):
            cfg = load_config(root / 'fase2/reglas/config.example.yaml')
        self.assertEqual(cfg.source_mode, 'postgres')

    def test_holdout_uses_last_weeks_and_ignores_future(self):
        root = Path(__file__).resolve().parents[1]
        cfg = replace(load_config(root / "fase2/reglas/config.example.yaml"),
                      cutoff=date(2026, 10, 31), eval_weeks=2, min_support=0.1, min_confidence=0.2)
        catalog = pd.DataFrame([
            {"producto_id": i, "nombre": f"P{i}", "precio_venta": 20, "costo": 10, "requiere_receta": False}
            for i in (1, 2, 3)
        ])
        dates = ["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04",
                 "2026-10-20", "2026-10-25", "2026-11-01"]
        baskets = [[1, 2], [1, 2], [3], [3], [1, 2], [1, 2], [3]]
        sales = pd.DataFrame([{"venta_id": i, "fecha": d} for i, d in enumerate(dates, 1)])
        details = pd.DataFrame([
            {"venta_id": i, "producto_id": p, "cantidad": 1, "precio_unitario": 20,
             "descuento": 10 if i == 1 else 0}
            for i, basket in enumerate(baskets, 1) for p in basket
        ])
        prep = prepare_baskets({"producto": catalog, "venta": sales, "detalle_venta": details}, cfg)
        train, lines, test, start = historical_evaluation_split(prep, cfg)
        self.assertEqual(start, date(2026, 10, 18))
        self.assertEqual({vid for vid, _ in train}, {1, 2, 3, 4})
        self.assertEqual({vid for vid, _ in test}, {5, 6})
        self.assertNotIn(7, set(lines["venta_id"]))
        rules = mine_association_rules(train, catalog, cfg)
        baseline = compute_bestsellers_baseline(lines, catalog)
        metrics = evaluate_top_k(test, rules, baseline)
        self.assertEqual(metrics["estado"], "evaluado")
        self.assertEqual(metrics["total_consultas_evaluadas"], 4)
        # Una venta futura no puede cambiar el ajuste ni la evaluación.
        changed = details.copy()
        changed.loc[changed["venta_id"] == 7, "producto_id"] = 1
        prep2 = prepare_baskets({"producto": catalog, "venta": sales, "detalle_venta": changed}, cfg)
        self.assertEqual((train, test), (historical_evaluation_split(prep2, cfg)[0],
                                         historical_evaluation_split(prep2, cfg)[2]))

    def test_discount_evidence_and_margin_are_observed(self):
        rules = [{"antecedentes": [1], "consecuentes": [2], "antecedentes_nombres": ["A"],
                  "consecuentes_nombres": ["B"], "tipo_regla": "simple",
                  "soporte": 0.5, "confianza": 1.0, "lift": 2.0}]
        lines = pd.DataFrame([
            {"venta_id": 1, "producto_id": 1, "descuento": 10, "fecha_dt": "2026-01-01"},
            {"venta_id": 1, "producto_id": 2, "descuento": 0, "fecha_dt": "2026-01-01"},
            {"venta_id": 2, "producto_id": 3, "descuento": 0, "fecha_dt": "2026-02-01"},
        ])
        evidence = explain_surprising_rule(rules, lines)
        self.assertEqual(evidence["canastas_con_regla"], 1)
        self.assertEqual(evidence["canastas_regla_con_descuento"], 1)
        catalog = pd.DataFrame([{"producto_id": i, "nombre": n, "precio_venta": 20, "costo": 8}
                                for i, n in ((1, "A"), (2, "B"))])
        proposals = build_merchandising_proposals(rules, catalog)
        self.assertEqual(proposals[0]["margen_unitario_conjunto_q"], 24)

    def test_no_evaluation_or_singletons_is_explicit(self):
        result = evaluate_top_k([], [], [])
        self.assertEqual(result["estado"], "sin_consultas_evaluables")
        self.assertIsNone(result["mejora_relativa_pct"])
        root = Path(__file__).resolve().parents[1]
        cfg = load_config(root / "fase2/reglas/config.example.yaml")
        catalog = pd.DataFrame([{"producto_id": 1, "nombre": "A"}, {"producto_id": 2, "nombre": "B"}])
        self.assertEqual(mine_association_rules([(1, frozenset({1})), (2, frozenset({2}))], catalog, cfg), [])
