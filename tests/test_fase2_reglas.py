"""Pruebas unitarias e integración local para fase2/reglas (#18)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from fase2.reglas.__main__ import main as reglas_main
from fase2.reglas.config import load_config
from fase2.reglas.data import prepare_baskets, read_tables
from fase2.reglas.evaluation import (
    build_merchandising_proposals,
    evaluate_top_k,
    recommend_top_k_from_rules,
)
from fase2.reglas.mining import compute_bestsellers_baseline, mine_association_rules
from fase2.reglas.report import write_reports

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sample_yaml(directory: Path, *, cutoff: str = "2026-10-31", extra: str = "") -> Path:
    cfg_path = directory / "config.yaml"
    cfg_path.write_text(
        f"""version: 1
origen:
  postgres:
    url_env: FASE2_DATABASE_URL
    esquema: farmacia
salida:
  directorio: {(directory / 'out').as_posix()}
fecha_corte: "{cutoff}"
zona_horaria: America/Guatemala
reglas:
  run_id: "test-reglas-001"
  reglas_version: "reglas-v1.0.0-test"
  es_fixture: false
  algoritmo: fpgrowth
  min_support: 0.15
  min_confidence: 0.50
  min_lift: 1.0
  max_len: 3
  top_k: 5
  semanas_evaluacion: 4
{extra}
""",
        encoding="utf-8",
    )
    return cfg_path


class Fase2ReglasTests(unittest.TestCase):
    def test_basket_dedup_anonymous_and_exclusions_match_contract_14(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(_make_sample_yaml(Path(tmp), cutoff="2026-10-31"))
            producto = pd.DataFrame(
                [
                    {"producto_id": 1, "nombre": "A", "principio_activo": "pa", "presentacion": "t", "categoria": "c", "precio_venta": 20.0, "costo": 10.0, "requiere_receta": False},
                    {"producto_id": 2, "nombre": "B", "principio_activo": "pb", "presentacion": "t", "categoria": "c", "precio_venta": 30.0, "costo": 12.0, "requiere_receta": False},
                ]
            )
            venta = pd.DataFrame(
                [
                    {"venta_id": 10, "fecha": "2026-10-30 10:00:00", "sucursal_id": 1, "cliente_id": None},  # anónima con ítem repetido
                    {"venta_id": 11, "fecha": "2026-10-30 11:00:00", "sucursal_id": 1, "cliente_id": 5},     # 1 ítem en train
                    {"venta_id": 12, "fecha": "2026-10-30 12:00:00", "sucursal_id": 1, "cliente_id": 6},     # queda vacía tras excluir línea inválida
                    {"venta_id": None, "fecha": "2026-10-30 12:00:00", "sucursal_id": 1, "cliente_id": 7},   # venta_id nulo -> excluida
                    {"venta_id": 20, "fecha": "2026-11-05 10:00:00", "sucursal_id": 1, "cliente_id": 8},     # test evaluable (2 ítems)
                    {"venta_id": 21, "fecha": "2026-11-05 11:00:00", "sucursal_id": 1, "cliente_id": 9},     # test insuficiente (1 ítem)
                ]
            )
            detalle = pd.DataFrame(
                [
                    {"detalle_id": 1, "venta_id": 10, "producto_id": 1, "cantidad": 2, "precio_unitario": 20.0, "descuento": 0},
                    {"detalle_id": 2, "venta_id": 10, "producto_id": 1, "cantidad": 3, "precio_unitario": 20.0, "descuento": 0},  # duplicado mismo ticket
                    {"detalle_id": 3, "venta_id": 10, "producto_id": 2, "cantidad": 1, "precio_unitario": 30.0, "descuento": 0},
                    {"detalle_id": 4, "venta_id": 11, "producto_id": 1, "cantidad": 1, "precio_unitario": 20.0, "descuento": 0},
                    {"detalle_id": 5, "venta_id": 12, "producto_id": 2, "cantidad": 0, "precio_unitario": 30.0, "descuento": 0},   # cantidad <= 0
                    {"detalle_id": 6, "venta_id": 10, "producto_id": 999, "cantidad": 1, "precio_unitario": 10.0, "descuento": 0}, # huérfano
                    {"detalle_id": 7, "venta_id": 20, "producto_id": 1, "cantidad": 1, "precio_unitario": 20.0, "descuento": 0},
                    {"detalle_id": 8, "venta_id": 20, "producto_id": 2, "cantidad": 1, "precio_unitario": 30.0, "descuento": 0},
                    {"detalle_id": 9, "venta_id": 21, "producto_id": 1, "cantidad": 1, "precio_unitario": 20.0, "descuento": 0},
                ]
            )

            prep = prepare_baskets({"producto": producto, "venta": venta, "detalle_venta": detalle}, cfg)
            self.assertEqual(prep.audit["ventas_totales_leidas"], 6)
            self.assertEqual(prep.audit["registros_invalidos_excluidos"], 2)  # venta_id nulo + producto_id 999
            self.assertEqual(prep.audit["lineas_invalidas_excluidas"], 1)     # cantidad=0
            self.assertEqual(prep.audit["canastas_vacias_excluidas"], 1)      # venta 12
            self.assertEqual(prep.audit["canastas_anonimas"], 1)              # venta 10 incluida
            self.assertEqual(prep.audit["canastas_train"], 2)                 # ventas 10 y 11
            self.assertEqual(prep.audit["canastas_un_item_train"], 1)         # venta 11
            self.assertEqual(prep.audit["canastas_evaluables_prueba"], 1)     # venta 20
            self.assertEqual(prep.audit["canastas_insuficientes_un_item_prueba"], 1)  # venta 21

            # Venta 10 colapsada a presencia binaria {1, 2}, mientras baseline suma 2+3+1=6 unidades para producto 1
            baskets_by_id = dict(prep.train_baskets)
            self.assertEqual(baskets_by_id[10], frozenset({1, 2}))
            baseline = compute_bestsellers_baseline(prep.train_lines, prep.catalog)
            self.assertEqual(baseline[0]["producto_id"], 1)
            self.assertEqual(baseline[0]["ventas"], 2)
            self.assertEqual(baseline[0]["unidades"], 6)

    def test_strict_lift_gt_one_and_timezone_no_leakage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(_make_sample_yaml(Path(tmp), cutoff="2026-10-31"))
            producto = pd.DataFrame(
                [
                    {"producto_id": pid, "nombre": f"Prod {pid}", "principio_activo": "x", "presentacion": "p", "categoria": "c", "precio_venta": 15.0, "costo": 5.0, "requiere_receta": False}
                    for pid in (1, 2, 3, 4)
                ]
            )
            # En entrenamiento (<= 2026-10-31):
            # - producto 1 y 2 aparecen siempre juntos cuando hay 1 (4/8) y producto 2 siempre con 1 (4/8), mientras 3 y 4 son independientes:
            # 1,2: 3 tickets | 1,3: 1 ticket | 2,4: 1 ticket | 3: 2 tickets | 4: 2 tickets (N=9 -> 1,2 tienen lift > 1)
            # Además probamos cruce horario UTC -> America/Guatemala (UTC-6):
            # "2026-11-01T04:00:00Z" equivale a 2026-10-31 22:00:00-06:00 (ENTRENAMIENTO)
            # "2026-11-01T07:00:00Z" equivale a 2026-11-01 01:00:00-06:00 (PRUEBA)
            sales_rows = [
                {"venta_id": 1, "fecha": "2026-10-10T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 1},
                {"venta_id": 2, "fecha": "2026-10-12T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 2},
                {"venta_id": 3, "fecha": "2026-10-15T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 3},
                {"venta_id": 4, "fecha": "2026-11-01T04:00:00Z", "sucursal_id": 1, "cliente_id": 4},       # 2026-10-31 local!
                {"venta_id": 5, "fecha": "2026-10-20T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 5},
                {"venta_id": 6, "fecha": "2026-10-21T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 6},
                {"venta_id": 7, "fecha": "2026-10-22T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 7},
                {"venta_id": 8, "fecha": "2026-10-23T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 8},
                # Canastas futuras (prueba)
                {"venta_id": 100, "fecha": "2026-11-01T07:00:00Z", "sucursal_id": 1, "cliente_id": 10},    # 2026-11-01 local!
                {"venta_id": 101, "fecha": "2026-11-03T12:00:00-06:00", "sucursal_id": 1, "cliente_id": 11},
            ]
            det_rows = [
                {"detalle_id": 1, "venta_id": 1, "producto_id": 1, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 2, "venta_id": 1, "producto_id": 2, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 3, "venta_id": 2, "producto_id": 1, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 4, "venta_id": 2, "producto_id": 2, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 5, "venta_id": 3, "producto_id": 1, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 6, "venta_id": 3, "producto_id": 2, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 7, "venta_id": 4, "producto_id": 1, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 8, "venta_id": 4, "producto_id": 2, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                # 5..8 tienen pares independientes 3, 4 que no forman lift > 1 con {1, 2}
                {"detalle_id": 9, "venta_id": 5, "producto_id": 3, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 10, "venta_id": 5, "producto_id": 1, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 11, "venta_id": 6, "producto_id": 3, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 12, "venta_id": 7, "producto_id": 4, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 13, "venta_id": 8, "producto_id": 4, "cantidad": 1, "precio_unitario": 15, "descuento": 0},
                # Futuras (prueba) fuertemente sesgadas a {3, 4} para detectar fuga si entraran a train
                {"detalle_id": 14, "venta_id": 100, "producto_id": 3, "cantidad": 50, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 15, "venta_id": 100, "producto_id": 4, "cantidad": 50, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 16, "venta_id": 101, "producto_id": 3, "cantidad": 50, "precio_unitario": 15, "descuento": 0},
                {"detalle_id": 17, "venta_id": 101, "producto_id": 4, "cantidad": 50, "precio_unitario": 15, "descuento": 0},
            ]

            prep_base = prepare_baskets(
                {"producto": producto, "venta": pd.DataFrame(sales_rows), "detalle_venta": pd.DataFrame(det_rows)},
                cfg,
            )
            self.assertEqual(prep_base.audit["canastas_train"], 8)
            self.assertEqual(prep_base.audit["canastas_prueba_totales"], 2)
            rules_base = mine_association_rules(prep_base.train_baskets, prep_base.catalog, cfg)
            base_rank = compute_bestsellers_baseline(prep_base.train_lines, prep_base.catalog)

            self.assertTrue(rules_base)
            self.assertTrue(all(r["lift"] > 1.0 for r in rules_base))

            # Invariante anti-fuga: agregar/modificar tickets futuros masivos NO debe alterar ni reglas ni baseline
            extra_sales = sales_rows + [
                {"venta_id": vid, "fecha": "2026-11-10T10:00:00-06:00", "sucursal_id": 1, "cliente_id": 99}
                for vid in range(200, 220)
            ]
            extra_dets = det_rows + [
                {"detalle_id": 1000 + vid, "venta_id": vid, "producto_id": 4, "cantidad": 100, "precio_unitario": 15, "descuento": 0}
                for vid in range(200, 220)
            ]
            prep_mut = prepare_baskets(
                {"producto": producto, "venta": pd.DataFrame(extra_sales), "detalle_venta": pd.DataFrame(extra_dets)},
                cfg,
            )
            rules_mut = mine_association_rules(prep_mut.train_baskets, prep_mut.catalog, cfg)
            mut_rank = compute_bestsellers_baseline(prep_mut.train_lines, prep_mut.catalog)
            self.assertEqual(rules_base, rules_mut)
            self.assertEqual(base_rank, mut_rank)

            # Descarte estricto lift <= 1.0 incluso cuando soporte y confianza SÍ superan los umbrales:
            # Con 4 canastas ({1,2}, {1}, {2}, {3}) y min_support=0.20, min_confidence=0.40:
            # P(1)=0.5, P(2)=0.5, P(1,2)=0.25 -> conf(1->2)=0.50 >= 0.40 pero lift = 1.00 (independencia) -> DEBE descartarse.
            # Si añadimos {2} extra (5 canastas: {1,2}, {1}, {2}, {2}, {3}): conf(1->2)=0.50 >= 0.40, P(2)=0.60, lift=0.833 < 1.0 -> DEBE descartarse.
            cfg_indep = load_config(_make_sample_yaml(Path(tmp), cutoff="2026-10-31", extra=""))
            baskets_exact_one = [
                (1, frozenset({1, 2})),
                (2, frozenset({1})),
                (3, frozenset({2})),
                (4, frozenset({3})),
            ]
            baskets_below_one = baskets_exact_one + [(5, frozenset({2}))]
            self.assertEqual(mine_association_rules(baskets_exact_one, prep_base.catalog, cfg_indep), [])
            self.assertEqual(mine_association_rules(baskets_below_one, prep_base.catalog, cfg_indep), [])

            # Clasificación dinámica de receta médica en propuestas comerciales (sin hardcodeo)
            cat_rx = pd.DataFrame(
                [
                    {"producto_id": 1, "nombre": "RX Med", "principio_activo": "x", "presentacion": "cap", "categoria": "c", "precio_venta": 50.0, "costo": 20.0, "requiere_receta": True},
                    {"producto_id": 2, "nombre": "OTC Pad", "principio_activo": "y", "presentacion": "unid", "categoria": "c", "precio_venta": 10.0, "costo": 4.0, "requiere_receta": False},
                ]
            )
            props_rx = build_merchandising_proposals(
                [
                    {
                        "antecedentes": [1],
                        "antecedentes_nombres": ["RX Med"],
                        "consecuentes": [2],
                        "consecuentes_nombres": ["OTC Pad"],
                        "soporte": 0.4,
                        "confianza": 0.8,
                        "lift": 2.0,
                        "tipo_regla": "simple",
                    }
                ],
                cat_rx,
            )
            self.assertTrue(props_rx[0]["requiere_receta_alguno"])
            self.assertIn("receta", props_rx[0]["accion_comercial"].lower())

    def test_multi_antecedente_ignored_and_empty_rules_edge_case(self) -> None:
        # Consulta simple nunca incluye reglas multi_antecedente
        synthetic_rules = [
            {
                "antecedentes": [1, 2],
                "antecedentes_nombres": ["A", "B"],
                "consecuentes": [3],
                "consecuentes_nombres": ["C"],
                "soporte": 0.4,
                "confianza": 0.9,
                "lift": 9.0,
                "tipo_regla": "multi_antecedente",
            },
            {
                "antecedentes": [1],
                "antecedentes_nombres": ["A"],
                "consecuentes": [4],
                "consecuentes_nombres": ["D"],
                "soporte": 0.2,
                "confianza": 0.5,
                "lift": 2.0,
                "tipo_regla": "simple",
            },
        ]
        self.assertEqual(recommend_top_k_from_rules(1, synthetic_rules, top_k=5), [4])

        # Caso de borde: dataset pequeño con soporte mínimo alto -> exporta reglas: [] sin fallar
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            run_dir = tmp_dir / "run-001"
            datos_dir = run_dir / "limpieza" / "datos"
            datos_dir.mkdir(parents=True)
            muestras = REPO_ROOT / "fase2" / "docs" / "muestras" / "limpia"
            for fname in ("venta.csv", "detalle_venta.csv", "producto.csv"):
                (datos_dir / fname).write_text((muestras / fname).read_text(encoding="utf-8"), encoding="utf-8")

            salida_dir = run_dir / "reglas"
            cfg_path = _make_sample_yaml(tmp_dir, cutoff="2026-11-05")
            code = reglas_main([
                "--config", str(cfg_path),
                "--run-dir", str(run_dir),
                "--salida", str(salida_dir),
                "--reports-dir", str(salida_dir / "reporte"),
                "--min-support", "0.99",
            ])
            self.assertEqual(code, 0)
            reglas_json = json.loads((salida_dir / "reglas.json").read_text(encoding="utf-8"))
            metrics_json = json.loads((salida_dir / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(reglas_json["reglas"], [])
            self.assertEqual(metrics_json["resumen_reglas"]["total_reglas_exportadas"], 0)
            self.assertGreater(metrics_json["datos"]["canastas_train"], 0)

    def test_standalone_run_against_official_example_sql_dump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            salida = tmp_dir / "models" / "reglas"
            reports = tmp_dir / "reports"
            cfg = REPO_ROOT / "fase2" / "reglas" / "config.example.yaml"
            code = reglas_main([
                "--config", str(cfg),
                "--salida", str(salida),
                "--reports-dir", str(reports),
            ])
            self.assertEqual(code, 0)
            reglas_doc = json.loads((salida / "reglas.json").read_text(encoding="utf-8"))
            metrics_doc = json.loads((salida / "metrics.json").read_text(encoding="utf-8"))

            for key in ("schema_version", "reglas_version", "run_id", "fecha_corte", "es_fixture", "parametros", "reglas"):
                self.assertIn(key, reglas_doc)
            self.assertGreaterEqual(len(reglas_doc["reglas"]), 8)
            self.assertTrue(all(r["lift"] > 1.0 for r in reglas_doc["reglas"]))
            self.assertEqual(metrics_doc["datos"]["canastas_train"], 5781)
            self.assertGreater(metrics_doc["datos"]["total_consultas_evaluadas"], 250)
            self.assertEqual(len(metrics_doc["propuestas_comerciales"]), 3)
            self.assertTrue((reports / "reglas_reporte.md").is_file())
            self.assertTrue((reports / "reglas_reporte.html").is_file())

            # Verificar evaluación consistente de acierto@5
            ev = evaluate_top_k(
                [(1, [5, 7])],
                reglas_doc["reglas"],
                metrics_doc["baseline_top_10"],
                top_k=5,
            )
            self.assertEqual(ev["acierto_reglas"], 1.0)

    def test_postgres_gerente_joins_cost_view_without_reading_base_producto(self) -> None:
        executed_sql: list[str] = []

        class _FakeCursor:
            def __init__(self, *, has_cost_view: bool) -> None:
                self._has_cost_view = has_cost_view
                self._rows: list[dict] = []

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql: str, params=None) -> None:
                executed_sql.append(sql)
                if "FROM \"farmacia\".producto" in sql or "FROM farmacia.producto" in sql:
                    raise AssertionError("No debe intentar leer farmacia.producto cuando usa vistas de gerente")
                if "FROM information_schema.views" in sql and "table_name = ANY" in sql:
                    self._rows = [
                        {"table_name": "vw_ventas_resumen"},
                        {"table_name": "vw_detalle_ventas"},
                        {"table_name": "vw_catalogo_farmaceutico"},
                    ]
                elif "FROM information_schema.columns" in sql and "vw_catalogo_farmaceutico" in sql:
                    self._rows = [
                        {"column_name": c}
                        for c in ("producto_id", "nombre", "principio_activo", "presentacion", "categoria", "precio_venta", "requiere_receta")
                    ]
                elif "has_table_privilege" in sql:
                    self._rows = [{"table_name": "vw_producto_costo"}] if self._has_cost_view else []
                elif "FROM \"farmacia\".vw_ventas_resumen" in sql:
                    self._rows = [{"venta_id": 1, "fecha": "2026-10-10 10:00:00", "sucursal_id": 1, "cliente_id": 1, "total": 45.0}]
                elif "FROM \"farmacia\".vw_detalle_ventas" in sql:
                    self._rows = [
                        {"detalle_id": 1, "venta_id": 1, "producto_id": 1, "cantidad": 1, "precio_unitario": 25.0, "descuento": 0},
                        {"detalle_id": 2, "venta_id": 1, "producto_id": 2, "cantidad": 1, "precio_unitario": 20.0, "descuento": 0},
                    ]
                elif "FROM \"farmacia\".vw_catalogo_farmaceutico" in sql:
                    self._rows = [
                        {"producto_id": 1, "nombre": "Prod A", "principio_activo": "pa", "presentacion": "tab", "categoria": "otc", "precio_venta": 25.0, "requiere_receta": False},
                        {"producto_id": 2, "nombre": "Prod B", "principio_activo": "pb", "presentacion": "tab", "categoria": "otc", "precio_venta": 20.0, "requiere_receta": False},
                    ]
                elif "vw_producto_costo" in sql:
                    # Falta costo para producto 2 para comprobar manejo de costo faltante
                    self._rows = [{"producto_id": 1, "costo": 10.0}]
                else:
                    self._rows = []

            def fetchall(self) -> list[dict]:
                return list(self._rows)

        def _fake_psycopg_module(has_cost_view: bool):
            fake_psycopg = types.ModuleType("psycopg")
            fake_rows = types.ModuleType("psycopg.rows")
            fake_rows.dict_row = object()

            class _FakeConn:
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def cursor(self):
                    return _FakeCursor(has_cost_view=has_cost_view)

            fake_psycopg.connect = lambda *args, **kwargs: _FakeConn()
            return fake_psycopg, fake_rows

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "pg_config.yaml"
            cfg_path.write_text(
                f"""version: 1
origen:
  postgres:
    url_env: FASE2_DATABASE_URL
    esquema: farmacia
salida:
  directorio: {(Path(tmp) / 'out').as_posix()}
fecha_corte: "2026-10-31"
zona_horaria: America/Guatemala
reglas:
  run_id: "test-pg-gerente"
  min_support: 0.1
  min_confidence: 0.2
""",
                encoding="utf-8",
            )
            cfg = load_config(cfg_path)

            # Caso 1: existe vista de costos, falta costo de producto 2 -> margen del combo no disponible
            fake_pg, fake_rows = _fake_psycopg_module(has_cost_view=True)
            with mock.patch.dict(os.environ, {"FASE2_DATABASE_URL": "postgresql://robotin_gerente:dummy@localhost:5433/farmacia"}):
                with mock.patch.dict(sys.modules, {"psycopg": fake_pg, "psycopg.rows": fake_rows}):
                    tables = read_tables(cfg)

            self.assertFalse(any(".producto " in q or ".producto\n" in q for q in executed_sql))
            prep = prepare_baskets(tables, cfg)
            c1 = float(prep.catalog.loc[prep.catalog["producto_id"] == 1, "costo"].iloc[0])
            c2 = prep.catalog.loc[prep.catalog["producto_id"] == 2, "costo"].iloc[0]
            self.assertEqual(c1, 10.0)
            self.assertTrue(pd.isna(c2))

            props = build_merchandising_proposals(
                [
                    {
                        "antecedentes": [1],
                        "antecedentes_nombres": ["Prod A"],
                        "consecuentes": [2],
                        "consecuentes_nombres": ["Prod B"],
                        "soporte": 0.5,
                        "confianza": 1.0,
                        "lift": 2.0,
                        "tipo_regla": "simple",
                    }
                ],
                prep.catalog,
            )
            self.assertEqual(len(props), 1)
            self.assertFalse(props[0]["margen_disponible"])
            self.assertIsNone(props[0]["costo_conjunto_q"])
            self.assertIsNone(props[0]["margen_unitario_conjunto_q"])
            self.assertEqual(props[0]["productos"][0]["margen_unitario"], 15.0)
            self.assertIsNone(props[0]["productos"][1]["costo"])
            self.assertIsNone(props[0]["productos"][1]["margen_unitario"])

            md_path, html_path = write_reports(
                Path(tmp) / "reports",
                config=cfg,
                reglas_payload={"reglas": []},
                metrics_payload={
                    "datos": prep.audit | {"total_consultas_evaluadas": 0},
                    "evaluacion_top_5": {
                        "acierto_reglas": 0.0,
                        "acierto_top_5_sobre_cubiertas": 0.0,
                        "acierto_baseline_mas_vendidos": 0.0,
                        "mejora_relativa_pct": 0.0,
                        "cobertura_reglas": 0.0,
                        "consultas_con_candidatos_reglas": 0,
                        "consultas_sin_candidatos_reglas": 0,
                    },
                    "resumen_reglas": {"total_reglas_exportadas": 0, "reglas_simples": 0, "reglas_multi_antecedente": 0, "lift_max": 0.0, "lift_mediana": 0.0},
                    "baseline_top_10": [],
                    "propuestas_comerciales": props,
                },
                min_observed="2026-10-10",
                max_observed="2026-10-10",
            )
            self.assertIn("margen no disponible", md_path.read_text(encoding="utf-8").lower())
            self.assertIn("no disponible", html_path.read_text(encoding="utf-8").lower())

            # Caso 2: tampoco hay vista de costos aún -> no lee farmacia.producto y deja costo NaN
            executed_sql.clear()
            fake_pg2, fake_rows2 = _fake_psycopg_module(has_cost_view=False)
            with mock.patch.dict(os.environ, {"FASE2_DATABASE_URL": "postgresql://robotin_gerente:dummy@localhost:5433/farmacia"}):
                with mock.patch.dict(sys.modules, {"psycopg": fake_pg2, "psycopg.rows": fake_rows2}):
                    tables2 = read_tables(cfg)
            self.assertFalse(any(".producto " in q or ".producto\n" in q for q in executed_sql))
            prep2 = prepare_baskets(tables2, cfg)
            self.assertTrue(prep2.catalog["costo"].isna().all())
