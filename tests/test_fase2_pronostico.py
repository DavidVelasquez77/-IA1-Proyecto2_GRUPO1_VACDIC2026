from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from fase2.pronostico.config import ForecastConfig, load_config
from fase2.pronostico.data import _laboratory_dimension, build_panel, context_join_audits, read_tables
from fase2.pronostico.decisions import _normalize_active, build_decisions
from fase2.pronostico.report import _monthly_break_ticks
from fase2.pronostico.modeling import (
    break_table, compare_models, feature_row, forecast_current, make_estimator, series_scope_at_cutoff, training_rows,
)
from fase2.pronostico.purchases import CSV_COLUMNS, build_purchase_output
from fase2.pronostico.__main__ import _write_csv, build_parser


def config(**overrides) -> ForecastConfig:
    values = dict(
        path=Path("config.example.yaml"), url_env="FASE2_DATABASE_URL", schema="farmacia",
        coverage_start=date(2026, 1, 6), coverage_end=date(2026, 2, 1),
        sales_complete=True, inventory_available_asof_verified=True,
        cutoff=date(2026, 1, 18), timezone="America/Guatemala", output_dir=Path("out"),
        horizon=4, models=("ingenuo", "ridge", "bosque_aleatorio"), selected_model="ridge",
        baseline_fallback=True, min_history=8, history_window=16, folds=3, fold_step=4,
        ridge_alpha=10.0, forest_trees=20, forest_depth=5, forest_seed=23,
        break_window=8, break_min_history=6, break_relative=0.3, break_min_units=3.0,
        service_level=0.95, lead_time_weeks=2.0, min_sigma_errors=4,
    )
    values.update(overrides)
    return ForecastConfig(**values)


def small_tables() -> dict[str, pd.DataFrame]:
    return {
        "ventas": pd.DataFrame([
            {"venta_id": 1, "fecha": pd.Timestamp("2026-01-08 10:00:00"), "sucursal_id": 1, "total": 20.0},
            {"venta_id": 2, "fecha": pd.Timestamp("2026-01-13 10:00:00"), "sucursal_id": 1, "total": 30.0},
        ]),
        "detalle": pd.DataFrame([
            {"detalle_id": 1, "venta_id": 1, "producto_id": 1, "cantidad": 2, "precio_unitario": 10.0, "descuento": 0.0},
            {"detalle_id": 2, "venta_id": 2, "producto_id": 1, "cantidad": 3, "precio_unitario": 10.0, "descuento": 0.0},
        ]),
        "producto": pd.DataFrame([{"producto_id": 1, "nombre": "Producto Demo", "principio_activo": "Activo Demo", "laboratorio_id": 1, "categoria": "Demo", "precio_venta": 10.0, "costo": 5.0}]),
        "laboratorio": pd.DataFrame([{"laboratorio_id": 1, "nombre": "Lab Demo", "tipo": "generico"}]),
        "sucursal": pd.DataFrame([{"sucursal_id": 1, "nombre": "Sucursal Demo", "region": "Región Demo", "estado": "abierta", "fecha_apertura": date(2024, 1, 1)}]),
        "inventario": pd.DataFrame([{"inventario_id": 1, "producto_id": 1, "sucursal_id": 1, "fecha": date(2026, 1, 20), "existencias": 8}]),
        "promocion": pd.DataFrame(columns=["promocion_id", "producto_id", "categoria", "sucursal_id", "fecha_inicio", "fecha_fin", "descuento_pct"]),
        "abastecimiento": pd.DataFrame(columns=["abastecimiento_id", "laboratorio_id", "producto_id", "sucursal_id", "fecha_pedido", "fecha_entrega", "cantidad_pedida", "cantidad_entregada", "estado"]),
        "evento": pd.DataFrame(columns=["evento_id", "sucursal_id", "tipo", "fecha_inicio", "fecha_fin"]),
        "epidemiologia": pd.DataFrame(columns=["reporte_id", "region", "semana_inicio", "casos_ira"]),
    }


def synthetic_panel(weeks: int = 40) -> pd.DataFrame:
    start = date(2025, 1, 6)
    rows = []
    for index in range(weeks):
        rows.append({
            "producto_id": 1, "sucursal_id": 1, "week_start": start + timedelta(weeks=index),
            "week_end": start + timedelta(weeks=index, days=6),
            "units": float(10 + index % 6), "importe_neto": float((10 + index % 6) * 3), "demand_eligible": True,
            "observation_status": "venta_observada",
            "inventario_fecha_semana": None, "existencias_foto_semana": np.nan,
            "categoria": "Demo", "principio_activo": "Activo", "tipo_laboratorio": "generico", "region": "Región", "region_norm": "region",
        })
    return pd.DataFrame(rows)


class PronosticoDataTests(unittest.TestCase):
    def test_read_tables_uses_authorized_views_and_preserves_source_grains(self) -> None:
        columns = {
            "vw_ventas_resumen": ["venta_id", "fecha", "sucursal_id", "total"],
            "vw_detalle_ventas": ["detalle_id", "venta_id", "producto_id", "cantidad", "precio_unitario", "descuento"],
            "vw_catalogo_farmaceutico": ["producto_id", "nombre", "principio_activo", "categoria", "laboratorio_id", "laboratorio", "tipo_laboratorio"],
            "vw_sucursales_publicas": ["sucursal_id", "nombre", "region", "estado"],
            "vw_inventario_historico": ["inventario_id", "producto_id", "sucursal_id", "fecha", "existencias"],
            "vw_promociones": ["promocion_id", "producto_id", "categoria", "sucursal_id", "fecha_inicio", "fecha_fin", "descuento_pct"],
            "vw_abastecimiento": ["abastecimiento_id", "laboratorio_id", "producto_id", "sucursal_id", "fecha_pedido", "fecha_entrega", "cantidad_pedida", "cantidad_entregada", "estado"],
            "vw_eventos_sucursal": ["evento_id", "sucursal_id", "tipo", "fecha_inicio", "fecha_fin"],
            "vw_reporte_epidemiologico": ["reporte_id", "region", "semana_inicio", "casos_ira"],
        }
        rows = {
            "vw_ventas_resumen": [{"venta_id": 7, "fecha": date(2026, 1, 8), "sucursal_id": 2, "total": 30.0}],
            "vw_detalle_ventas": [
                {"detalle_id": 70, "venta_id": 7, "producto_id": 900001, "cantidad": 2, "precio_unitario": 10.0, "descuento": 0.0},
                {"detalle_id": 71, "venta_id": 7, "producto_id": 900002, "cantidad": 1, "precio_unitario": 10.0, "descuento": 0.0},
            ],
            "vw_catalogo_farmaceutico": [
                {"producto_id": 900001, "nombre": "Producto A", "principio_activo": "Activo A", "categoria": "Demo", "laboratorio_id": 80, "laboratorio": "Lab Demo", "tipo_laboratorio": "marca"},
                {"producto_id": 900002, "nombre": "Producto B", "principio_activo": "Activo B", "categoria": "Demo", "laboratorio_id": 80, "laboratorio": "Lab Demo", "tipo_laboratorio": "marca"},
            ],
            "vw_sucursales_publicas": [{"sucursal_id": 2, "nombre": "Sucursal Demo", "region": "Centro", "estado": "abierta"}],
            "vw_inventario_historico": [{"inventario_id": 1, "producto_id": 900001, "sucursal_id": 2, "fecha": date(2026, 1, 4), "existencias": 15}],
            "vw_promociones": [],
            "vw_abastecimiento": [],
            "vw_eventos_sucursal": [],
            "vw_reporte_epidemiologico": [],
        }

        class FakeCursor:
            def __init__(self) -> None:
                self.queries: list[str] = []
                self.description = None
                self.result: list[dict[str, object]] = []

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def execute(self, sql: str) -> None:
                self.queries.append(sql)
                if sql == "SET TRANSACTION READ ONLY":
                    return
                view = next((name for name in rows if f'"farmacia".{name}' in sql), None)
                if view is None:
                    raise AssertionError(f"Consulta fuera del conjunto de vistas autorizadas: {sql}")
                self.result = rows[view]
                self.description = [SimpleNamespace(name=name) for name in columns[view]]

            def fetchall(self):
                return self.result

        class FakeConnection:
            def __init__(self) -> None:
                self.fake_cursor = FakeCursor()

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def cursor(self):
                return self.fake_cursor

        connection = FakeConnection()
        with patch.dict("os.environ", {"FASE2_DATABASE_URL": "postgresql://fixture/readonly"}), \
             patch("fase2.pronostico.data.psycopg.connect", return_value=connection):
            tables = read_tables(config())

        expected_views = set(columns)
        queried_views = {name for name in expected_views if any(f'"farmacia".{name}' in sql for sql in connection.fake_cursor.queries)}
        self.assertEqual(queried_views, expected_views)
        self.assertEqual(len(tables["ventas"]), 1)
        self.assertEqual(float(tables["ventas"]["total"].sum()), 30.0)
        self.assertEqual(len(tables["detalle"]), 2)
        self.assertNotIn("total_venta", tables["detalle"].columns)
        self.assertEqual(len(tables["laboratorio"]), 1)
        self.assertFalse(tables["producto"].columns.isin(["costo"]).any())
        self.assertFalse(tables["sucursal"].columns.isin(["fecha_apertura"]).any())
        self.assertIn("promocion_id", tables["promocion"].columns)

        rows["vw_ventas_resumen"] = rows["vw_ventas_resumen"] * 2
        duplicate_connection = FakeConnection()
        with patch.dict("os.environ", {"FASE2_DATABASE_URL": "postgresql://fixture/readonly"}), \
             patch("fase2.pronostico.data.psycopg.connect", return_value=duplicate_connection):
            with self.assertRaisesRegex(ValueError, "una sola fila por venta_id"):
                read_tables(config())

        inconsistent = pd.DataFrame([
            {"laboratorio_id": 80, "laboratorio": "Lab Demo", "tipo_laboratorio": "marca"},
            {"laboratorio_id": 80, "laboratorio": "Lab Demo", "tipo_laboratorio": "generico"},
        ])
        with self.assertRaisesRegex(ValueError, "laboratorio_id no determina"):
            _laboratory_dimension(inconsistent)

    def test_no_aplica_products_use_volume_fallback_not_brand_generic_pair(self) -> None:
        for placeholder in (None, "", "  ", "no aplica", "desconocido"):
            self.assertIsNone(_normalize_active(placeholder))

        base = synthetic_panel(24)
        base["week_complete"] = True
        base["precio_unitario_medio"] = 10.0
        base["descuento_pct_medio"] = 0.0
        tissues = base.copy()
        tissues["producto_id"] = 1
        tissues["nombre"] = "Pañuelos"
        tissues["principio_activo"] = " No aplica "
        tissues["tipo_laboratorio"] = "marca"
        sunscreen = base.copy()
        sunscreen["producto_id"] = 2
        sunscreen["nombre"] = "Bloqueador"
        sunscreen["principio_activo"] = "NO APLICA"
        sunscreen["tipo_laboratorio"] = "generico"
        sunscreen["units"] = sunscreen["units"] / 2
        sunscreen["importe_neto"] = sunscreen["importe_neto"] / 2
        panel = pd.concat([tissues, sunscreen], ignore_index=True)
        cutoff = panel["week_end"].max()
        no_promotions = pd.DataFrame(columns=[
            "promocion_id", "producto_id", "categoria", "sucursal_id", "fecha_inicio", "fecha_fin", "descuento_pct",
        ])

        decisions = build_decisions(panel, no_promotions, cutoff)
        third = decisions.loc[decisions["decision_id"] == "precio-02"].iloc[0]
        self.assertEqual(third["tipo"], "promocion")
        self.assertIn("Bloqueador", third["accion"])
        self.assertIn("menor volumen observado", third["evidencia"])
        self.assertFalse(decisions["evidencia"].str.contains("marca 18", regex=False).any())

    def test_break_plot_month_labels_keep_weekly_tick_positions(self) -> None:
        positions, labels = _monthly_break_ticks(["2026-01-05", "2026-01-12", "2026-02-02"])
        self.assertEqual(positions, [0.5, 2.0])
        self.assertEqual(labels, ["2026-01", "2026-02"])

    def test_campaign_week_is_not_counted_in_both_before_and_during_groups(self) -> None:
        panel = synthetic_panel(12)
        panel["units"] = 10.0
        panel["importe_neto"] = 100.0
        panel.loc[8, "units"] = 100.0
        panel.loc[8, "importe_neto"] = 1000.0
        panel["week_complete"] = True
        panel["nombre"] = "Producto Demo"
        panel["precio_unitario_medio"] = 10.0
        panel["descuento_pct_medio"] = 0.0
        campaign_week = panel.loc[8, "week_start"]
        cutoff = panel.loc[10, "week_end"]
        promotions = pd.DataFrame([{
            "promocion_id": 71, "producto_id": 1, "categoria": None, "sucursal_id": 1,
            "fecha_inicio": campaign_week + timedelta(days=2),
            "fecha_fin": campaign_week + timedelta(days=6), "descuento_pct": 15.0,
        }])

        decisions = build_decisions(panel, promotions, cutoff)
        evidence = decisions.loc[decisions["decision_id"] == "promo-01", "evidencia"].iloc[0]
        self.assertIn("1 semana(s) completa(s) durante la campaña", evidence)
        self.assertIn("4 semana(s) completas previas sin solapamiento, media 10.00 u.", evidence)
        self.assertIn("media 100.00 u.", evidence)

    def test_future_promotion_and_sales_do_not_change_cutoff_decisions(self) -> None:
        cutoff = date(2026, 10, 25)
        base = synthetic_panel(42)
        year_shift = timedelta(weeks=52)
        base["week_start"] = base["week_start"].map(lambda value: value + year_shift)
        base["week_end"] = base["week_end"].map(lambda value: value + year_shift)
        base["week_complete"] = True
        base["nombre"] = "Producto Demo"
        base["precio_unitario_medio"] = 10.0
        base["descuento_pct_medio"] = 0.0
        no_promotions = pd.DataFrame(columns=[
            "promocion_id", "producto_id", "categoria", "sucursal_id", "fecha_inicio", "fecha_fin", "descuento_pct",
        ])
        original = build_decisions(base, no_promotions, cutoff)

        future_week = date(2026, 11, 2)
        future_sale = base.iloc[-1].copy()
        future_sale["week_start"] = future_week
        future_sale["week_end"] = future_week + timedelta(days=6)
        future_sale["units"] = 99.0
        future_sale["importe_neto"] = 990.0
        after = pd.concat([base, pd.DataFrame([future_sale])], ignore_index=True)
        future_promotion = pd.DataFrame([{
            "promocion_id": 55, "producto_id": 1, "categoria": None, "sucursal_id": 1,
            "fecha_inicio": cutoff + timedelta(days=1), "fecha_fin": future_week, "descuento_pct": 20.0,
        }])
        with_future = build_decisions(after, future_promotion, cutoff)

        pd.testing.assert_frame_equal(original, with_future)
        self.assertFalse(with_future["evidencia"].str.contains("55", regex=False).any())

    def test_general_config_is_conservative_and_synthetic_demo_is_explicit(self) -> None:
        general = load_config("fase2/config.example.yaml")
        demo = load_config("fase2/pronostico/config.example.yaml")
        self.assertFalse(general.sales_complete)
        self.assertFalse(general.inventory_available_asof_verified)
        self.assertTrue(demo.sales_complete)
        self.assertTrue(demo.inventory_available_asof_verified)

    def test_partial_week_unknown_zero_and_inventory_supported_zero(self) -> None:
        panel, audits, quality = build_panel(config(), small_tables())
        self.assertEqual(panel["week_start"].tolist(), [date(2026, 1, 12), date(2026, 1, 19), date(2026, 1, 26)])
        self.assertEqual(float(panel.iloc[1]["units"]), 0.0)
        self.assertEqual(panel.iloc[1]["observation_status"], "cero_con_cobertura_y_foto_positiva")
        self.assertTrue(pd.isna(panel.iloc[2]["units"]))
        self.assertEqual(panel.iloc[2]["observation_status"], "sin_venta_no_distinguible_de_faltante")
        self.assertEqual(quality["filas_semanales_ventas_excluidas_por_semana_incompleta"], 1)
        self.assertTrue(all(row["filas_antes"] == row["filas_despues"] for row in audits))

    def test_unverified_inventory_does_not_turn_missing_sales_into_zero(self) -> None:
        conservative = config(inventory_available_asof_verified=False)
        panel, _, _ = build_panel(conservative, small_tables())
        row = panel[panel["week_start"] == date(2026, 1, 19)].iloc[0]
        self.assertTrue(pd.isna(row["units"]))
        self.assertFalse(bool(row["possible_stockout"]))
        self.assertEqual(row["observation_status"], "sin_venta_no_distinguible_de_faltante")

        inventory = pd.DataFrame([{
            "producto_id": 1, "sucursal_id": 1, "fecha": date(2026, 1, 18), "existencias": 7,
        }])
        forecasts = pd.DataFrame([
            {"producto_id": 1, "sucursal_id": 1, "horizonte": h,
             "semana_inicio": (conservative.cutoff + timedelta(days=1 + 7 * (h - 1))).isoformat(),
             "unidades_pronosticadas": 2.0}
            for h in range(1, 5)
        ])
        backtest = pd.DataFrame([
            {"producto_id": 1, "sucursal_id": 1, "horizonte": 1, "modelo": "ridge", "real": 2.0, "pronosticado": 2.0}
            for _ in range(2)
        ])
        purchases, _ = build_purchase_output(panel, inventory, forecasts, backtest, "ridge", conservative)
        self.assertTrue(purchases["existencias_al_corte"].isna().all())
        self.assertTrue(purchases["cantidad_sugerida_total_4_semanas"].isna().all())

    def test_context_joins_aggregate_duplicate_signals_without_multiplying_sales(self) -> None:
        panel, _, _ = build_panel(config(), small_tables())
        tables = small_tables()
        tables["promocion"] = pd.DataFrame([
            {"promocion_id": 10, "producto_id": 1, "categoria": None, "sucursal_id": 1, "fecha_inicio": date(2026, 1, 12), "fecha_fin": date(2026, 1, 25), "descuento_pct": 10.0},
            {"promocion_id": 11, "producto_id": 1, "categoria": None, "sucursal_id": 1, "fecha_inicio": date(2026, 1, 12), "fecha_fin": date(2026, 1, 25), "descuento_pct": 5.0},
        ])
        tables["evento"] = pd.DataFrame([
            {"evento_id": 1, "sucursal_id": 1, "tipo": "remodelacion", "fecha_inicio": date(2026, 1, 12), "fecha_fin": date(2026, 1, 19)},
            {"evento_id": 2, "sucursal_id": 1, "tipo": "cambio_horario", "fecha_inicio": date(2026, 1, 12), "fecha_fin": date(2026, 1, 19)},
        ])
        audits = context_join_audits(panel, tables)
        self.assertEqual(len(audits), 4)
        self.assertTrue(all(row["filas_antes"] == row["filas_despues"] for row in audits))
        promo = next(row for row in audits if row["join"].startswith("promocion"))
        self.assertGreater(promo["llaves_duplicadas_lado_dimension"], 0)
        self.assertEqual(promo["unidades_antes"], promo["unidades_despues"])

    def test_break_records_unit_and_net_impact_when_context_is_absent(self) -> None:
        panel = synthetic_panel(40)
        panel.loc[32, "units"] = 35.0
        panel.loc[32, "importe_neto"] = 105.0
        alerts = break_table(panel, small_tables(), config(
            coverage_start=panel.iloc[0]["week_start"],
            coverage_end=panel.iloc[-1]["week_end"],
            cutoff=panel.iloc[-1]["week_end"],
            break_window=8,
            break_min_history=6,
            break_min_units=3,
            break_relative=0.3,
        ))
        target = alerts[alerts["semana_inicio"] == panel.iloc[32]["week_start"].isoformat()].iloc[0]
        self.assertAlmostEqual(float(target["delta_unidades"]), 35 - np.median(panel.iloc[24:32]["units"]))
        self.assertAlmostEqual(float(target["delta_importe_neto"]), 105 - np.median(panel.iloc[24:32]["importe_neto"]))


class PronosticoLeakAndPurchaseTests(unittest.TestCase):
    def test_future_first_seen_series_does_not_change_current_forecast_or_purchase_keys(self) -> None:
        base = synthetic_panel()
        origin = base.iloc[32]["week_start"]
        cutoff = origin + timedelta(days=6)
        cfg = config(
            coverage_start=base.iloc[0]["week_start"],
            coverage_end=base.iloc[-1]["week_end"],
            cutoff=cutoff,
            min_history=8,
            history_window=16,
            folds=1,
            fold_step=1,
            forest_trees=3,
            inventory_available_asof_verified=True,
        )
        future_start = origin + timedelta(weeks=3)
        future_photo = future_start + timedelta(days=2)
        future_row = {
            "producto_id": 2, "sucursal_id": 1, "week_start": future_start,
            "week_end": future_start + timedelta(days=6), "units": np.nan, "importe_neto": np.nan,
            "demand_eligible": False, "observation_status": "sin_venta_no_distinguible_de_faltante",
            "inventario_fecha_semana": future_photo, "existencias_foto_semana": 12,
            "categoria": "Demo", "principio_activo": "Activo nuevo", "tipo_laboratorio": "generico",
            "region": "Región", "region_norm": "region",
        }
        with_future_photo = pd.concat([base, pd.DataFrame([future_row])], ignore_index=True)

        original_forecast = forecast_current(base, cfg, "ingenuo")
        future_forecast = forecast_current(with_future_photo, cfg, "ingenuo")
        pd.testing.assert_frame_equal(original_forecast, future_forecast)
        eligible, scope = series_scope_at_cutoff(with_future_photo, cutoff, cfg)
        self.assertEqual(eligible, {(1, 1)})
        self.assertEqual(scope["series_primera_aparicion_posterior"], 1)
        _, backtest, folds, _, per_cut_scope = compare_models(with_future_photo, cfg)
        self.assertEqual(len(folds), 1)
        self.assertEqual(int(per_cut_scope.iloc[0]["series_elegibles_al_corte"]), 1)
        self.assertEqual(int(per_cut_scope.iloc[0]["series_primera_aparicion_posterior"]), 1)
        self.assertEqual(set(backtest["producto_id"]), {1})

        no_verified_inventory = config(
            coverage_start=cfg.coverage_start, coverage_end=cfg.coverage_end, cutoff=cutoff,
            min_history=8, history_window=16, inventory_available_asof_verified=False,
        )
        eligible_without_inventory, unverified_scope = series_scope_at_cutoff(with_future_photo, cutoff, no_verified_inventory)
        self.assertEqual(eligible_without_inventory, {(1, 1)})
        self.assertEqual(unverified_scope["series_sin_evidencia_temporal_verificada"], 1)

        inventory = pd.DataFrame([{
            "producto_id": 2, "sucursal_id": 1, "fecha": future_photo, "existencias": 12,
        }])
        empty_backtest = pd.DataFrame()
        base_csv, _ = build_purchase_output(base, pd.DataFrame(columns=inventory.columns), original_forecast,
                                            empty_backtest, "ingenuo", cfg)
        future_csv, _ = build_purchase_output(with_future_photo, inventory, future_forecast,
                                              empty_backtest, "ingenuo", cfg)
        pd.testing.assert_frame_equal(base_csv, future_csv)
        self.assertEqual(set(future_csv["producto_id"]), {1})

    def test_future_changes_do_not_change_training_features_or_prediction(self) -> None:
        base = synthetic_panel()
        origin = base.iloc[24]["week_start"]
        cutoff = origin + timedelta(days=6)
        cfg = config(coverage_start=base.iloc[0]["week_start"], coverage_end=base.iloc[-1]["week_start"] + timedelta(days=6),
                     cutoff=cutoff, min_history=8, history_window=16)
        train_x, train_y, train_meta = training_rows(base, cutoff, 1, cfg)
        self.assertTrue(all(target + timedelta(days=6) <= cutoff for target in train_meta["semana_objetivo"]))
        series = base[(base["producto_id"] == 1) & (base["sucursal_id"] == 1)]
        target_week = origin + timedelta(weeks=1)
        test_x = pd.DataFrame([feature_row(base, series, origin, target_week, 1, cfg)])
        model = make_estimator("ridge", cfg).fit(train_x, train_y)
        prediction = float(model.predict(test_x)[0])

        altered = base.copy()
        altered.loc[altered["week_start"] > cutoff, "units"] *= 100
        x_after, y_after, _ = training_rows(altered, cutoff, 1, cfg)
        series_after = altered[(altered["producto_id"] == 1) & (altered["sucursal_id"] == 1)]
        test_x_after = pd.DataFrame([feature_row(altered, series_after, origin, target_week, 1, cfg)])
        model_after = make_estimator("ridge", cfg).fit(x_after, y_after)
        prediction_after = float(model_after.predict(test_x_after)[0])
        pd.testing.assert_frame_equal(train_x, x_after)
        pd.testing.assert_series_equal(train_y, y_after)
        pd.testing.assert_frame_equal(test_x, test_x_after)
        self.assertAlmostEqual(prediction, prediction_after, places=10)

    def test_current_forecast_has_four_mondays_after_sunday_cut(self) -> None:
        panel = synthetic_panel()
        origin = panel.iloc[24]["week_start"]
        cutoff = origin + timedelta(days=6)
        cfg = config(
            coverage_start=panel.iloc[0]["week_start"],
            coverage_end=panel.iloc[-1]["week_start"] + timedelta(days=6),
            cutoff=cutoff,
            min_history=8,
            history_window=16,
        )
        forecast = forecast_current(panel, cfg, "ingenuo")
        self.assertEqual(len(forecast), 4)
        self.assertEqual(
            forecast["semana_inicio"].tolist(),
            [(origin + timedelta(weeks=h)).isoformat() for h in range(1, 5)],
        )
        self.assertTrue(forecast["unidades_pronosticadas"].notna().all())

    def test_purchase_contract_repeats_total_and_nulls_incomplete_cases(self) -> None:
        cfg = config(cutoff=date(2026, 1, 4), min_sigma_errors=4)
        panel = pd.DataFrame([{"producto_id": 900001, "sucursal_id": 9901}])
        inventory = pd.DataFrame([{"producto_id": 900001, "sucursal_id": 9901, "fecha": date(2026, 1, 4), "existencias": 18}])
        forecast = pd.DataFrame([
            {"producto_id": 900001, "sucursal_id": 9901, "horizonte": h, "semana_inicio": f"2026-01-{5 + 7 * (h - 1):02d}", "unidades_pronosticadas": value}
            for h, value in enumerate([10.0, 12.0, 14.0, 14.0], start=1)
        ])
        backtest = pd.DataFrame([
            {"producto_id": 900001, "sucursal_id": 9901, "horizonte": 1, "modelo": "ridge", "real": real, "pronosticado": pred}
            for real, pred in [(4, 3), (5, 6), (6, 6), (7, 5)]
        ])
        purchases, audit = build_purchase_output(panel, inventory, forecast, backtest, "ridge", cfg)
        self.assertEqual(len(purchases), 4)
        self.assertEqual(purchases["cantidad_sugerida_total_4_semanas"].nunique(), 1)
        expected = int(np.ceil(max(0, 50 + int(audit.iloc[0]["stock_seguridad_unidades"]) - 18)))
        self.assertEqual(int(purchases.iloc[0]["cantidad_sugerida_total_4_semanas"]), expected)

        incomplete = forecast[forecast["horizonte"] != 3]
        purchases_missing, audit_missing = build_purchase_output(panel, inventory, incomplete, backtest, "ridge", cfg)
        self.assertTrue(purchases_missing["cantidad_sugerida_total_4_semanas"].isna().all())
        self.assertIn("falta al menos un pronóstico", audit_missing.iloc[0]["motivo"])

    def test_purchase_csv_uses_nullable_integers_on_disk_and_keeps_zero_distinct(self) -> None:
        cfg = config(cutoff=date(2026, 1, 4), min_sigma_errors=2)
        panel = pd.DataFrame([
            {"producto_id": 1, "sucursal_id": 1},
            {"producto_id": 2, "sucursal_id": 1},
        ])
        inventory = pd.DataFrame([{
            "producto_id": 1, "sucursal_id": 1, "fecha": date(2026, 1, 4), "existencias": 0,
        }])
        forecasts = pd.DataFrame([
            {"producto_id": product, "sucursal_id": 1, "horizonte": horizon,
             "semana_inicio": (cfg.cutoff + timedelta(days=1 + 7 * (horizon - 1))).isoformat(),
             "unidades_pronosticadas": 0.0 if product == 1 else 3.0}
            for product in (1, 2) for horizon in range(1, 5)
        ])
        backtest = pd.DataFrame([
            {"producto_id": 1, "sucursal_id": 1, "horizonte": 1, "modelo": "ridge", "real": 0.0, "pronosticado": 0.0}
            for _ in range(2)
        ])
        purchases, _ = build_purchase_output(panel, inventory, forecasts, backtest, "ridge", cfg)
        integer_columns = ["existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas"]
        self.assertTrue(all(str(purchases[column].dtype) == "Int64" for column in integer_columns))
        self.assertEqual(list(purchases.columns), CSV_COLUMNS)

        csv_path = self._write_purchase_csv(purchases)
        loaded = pd.read_csv(csv_path, encoding="utf-8", dtype={column: "Int64" for column in integer_columns})
        self.assertEqual(list(loaded.columns), CSV_COLUMNS)
        valid = loaded[loaded["producto_id"] == 1].iloc[0]
        missing = loaded[loaded["producto_id"] == 2].iloc[0]
        self.assertEqual(int(valid["existencias_al_corte"]), 0)
        self.assertEqual(int(valid["stock_seguridad_unidades"]), 0)
        self.assertEqual(int(valid["cantidad_sugerida_total_4_semanas"]), 0)
        self.assertTrue(pd.isna(missing["existencias_al_corte"]))
        self.assertTrue(pd.isna(missing["stock_seguridad_unidades"]))
        self.assertTrue(pd.isna(missing["cantidad_sugerida_total_4_semanas"]))

    def _write_purchase_csv(self, purchases: pd.DataFrame) -> Path:
        import tempfile
        path = Path(tempfile.mkdtemp()) / "pronostico_compras.csv"
        _write_csv(path, purchases)
        self.addCleanup(path.parent.rmdir)
        self.addCleanup(path.unlink)
        return path

    def test_cli_accepts_pipeline_runner_arguments(self) -> None:
        args = build_parser().parse_args(["--config", "config.yaml", "--run-dir", "run-1", "--salida", "out/pronostico"])
        self.assertEqual(args.run_dir, "run-1")
        self.assertEqual(args.salida, "out/pronostico")


if __name__ == "__main__":
    unittest.main()
