from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
import yaml

from fase2.pronostico.config import ConfigError, load_config
from fase2.pronostico.__main__ import _sarima_backtest_summary, _write_json
from fase2.pronostico.modeling import compare_models, forecast_current, metrics_by_series, _history_state, _series_map
from fase2.pronostico.purchases import CSV_COLUMNS, build_purchase_output
from fase2.pronostico.report import forecast_status_counts, write_report
from fase2.pronostico.sarima import evaluate_seasonal_candidates, forecast_sarima


def config(**overrides):
    base = load_config("fase2/pronostico/config.example.yaml")
    values = {
        "coverage_start": date(2023, 1, 2),
        "coverage_end": date(2024, 8, 25),
        "cutoff": date(2024, 8, 25),
        "models": ("ingenuo", "ridge", "bosque_aleatorio", "sarima"),
        "selected_model": "sarima",
        "min_history": 8,
        "history_window": 26,
        "folds": 2,
        "fold_step": 4,
        "forest_trees": 5,
        "forest_depth": 3,
        "sarima_order": (1, 0, 0),
        "sarima_seasonal_order": (1, 0, 0, 12),
        "sarima_min_cycles": 2,
        "sarima_maxiter": 60,
        "sarima_auto_min_common_n": 1,
        "sarima_auto_min_common_share": 0.5,
        "sarima_candidate_periods": (12,),
        "sarima_candidate_validation_folds": 3,
        "sarima_candidate_min_improvement_pct": 10.0,
        "min_sigma_errors": 1,
    }
    values.update(overrides)
    return replace(base, **values)


def seasonal_panel(weeks: int = 80, gap_at: int | None = None) -> pd.DataFrame:
    start = date(2023, 1, 2)
    rows = []
    noise = np.random.default_rng(33)
    for index in range(weeks):
        value = (30.0 + 8.0 * np.sin(2 * np.pi * index / 12)
                 + 2.0 * np.cos(2 * np.pi * index / 4) + noise.normal(0, 1.5))
        unknown = index == gap_at
        rows.append({
            "producto_id": 900001, "sucursal_id": 1,
            "week_start": start + timedelta(weeks=index),
            "week_end": start + timedelta(weeks=index, days=6),
            "units": np.nan if unknown else float(max(0.0, value)),
            "importe_neto": np.nan if unknown else float(max(0.0, value) * 3),
            "demand_eligible": not unknown,
            "observation_status": "desconocida" if unknown else "venta_observada",
            "inventario_fecha_semana": None, "existencias_foto_semana": np.nan,
            "categoria": "Demo", "principio_activo": "Activo", "tipo_laboratorio": "generico",
            "region": "Región", "region_norm": "region",
        })
    return pd.DataFrame(rows)


class SarimaTests(unittest.TestCase):
    def test_exported_backtest_summary_counts_finite_successful_series_cut_fits(self):
        rows = []
        valid_statuses = [
            "pronosticado", "ajustado", "ajustado_con_truncamiento", "pronosticado",
        ]
        for product_id in range(900001, 900006):
            horizons = range(1, 4) if product_id == 900005 else range(1, 5)
            for horizon in horizons:
                rows.append({
                    "modelo": "sarima",
                    "corte": "2026-11-29",
                    "producto_id": product_id,
                    "sucursal_id": 1,
                    "horizonte": horizon,
                    "pronosticado": float(horizon),
                    "estado_modelo": valid_statuses[(product_id + horizon) % len(valid_statuses)],
                })
        rows.extend([
            {"modelo": "sarima", "corte": "2026-11-29", "producto_id": 900006,
             "sucursal_id": 1, "horizonte": 1, "pronosticado": 4.0, "estado_modelo": "fallo_ajuste"},
            {"modelo": "sarima", "corte": "2026-11-29", "producto_id": 900007,
             "sucursal_id": 1, "horizonte": 1, "pronosticado": 4.0, "estado_modelo": "pronosticado_respaldo"},
            {"modelo": "sarima", "corte": "2026-11-29", "producto_id": 900008,
             "sucursal_id": 1, "horizonte": 1, "pronosticado": np.inf, "estado_modelo": "pronosticado"},
            {"modelo": "sarima", "corte": "2026-11-29", "producto_id": 900009,
             "sucursal_id": 1, "horizonte": 1, "pronosticado": np.nan, "estado_modelo": "ajustado"},
            {"modelo": "ridge", "corte": "2026-11-29", "producto_id": 900010,
             "sucursal_id": 1, "horizonte": 1, "pronosticado": 4.0, "estado_modelo": "pronosticado"},
        ])
        summary = _sarima_backtest_summary(pd.DataFrame(rows))

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "calidad_datos.json"
            _write_json(path, {"sarima": summary})
            exported = json.loads(path.read_text(encoding="utf-8"))["sarima"]

        self.assertEqual(exported["ajustes_exitosos_serie_corte"], 5)
        self.assertEqual(exported["predicciones_backtest_validas"], 19)

    def test_seasonal_synthetic_series_fits_once_and_forecasts_four_finite_nonnegative_weeks(self):
        panel = seasonal_panel(72)
        cfg = config(
            cutoff=panel.iloc[60]["week_end"],
            coverage_end=panel.iloc[-1]["week_end"],
        )
        state = _history_state(_series_map(panel)[(900001, 1)])
        real_fit = __import__("fase2.pronostico.sarima", fromlist=["_fit_model"])._fit_model
        with patch("fase2.pronostico.sarima._fit_model", wraps=real_fit) as fit:
            result = forecast_sarima(state, panel.iloc[60]["week_start"], cfg)
        self.assertEqual(fit.call_count, 1)
        self.assertIn(result.status, {"ajustado", "ajustado_con_truncamiento"})
        self.assertIsNotNone(result.values)
        self.assertEqual(len(result.values or ()), 4)
        self.assertTrue(np.isfinite(result.values).all())
        self.assertTrue(all(value >= 0 for value in result.values or ()))
        self.assertGreater(result.n_training, 24)

    def test_short_and_discontinuous_series_return_distinct_reasons(self):
        short = seasonal_panel(20)
        short_state = _history_state(_series_map(short)[(900001, 1)])
        short_result = forecast_sarima(short_state, short.iloc[-1]["week_start"], config())
        self.assertEqual(short_result.status, "historia_insuficiente")
        self.assertEqual(short_result.reason, "historia_insuficiente:20/24_semanas")

        gap = seasonal_panel(40, gap_at=25)
        gap_state = _history_state(_series_map(gap)[(900001, 1)])
        gap_result = forecast_sarima(gap_state, gap.iloc[-1]["week_start"], config())
        self.assertEqual(gap_result.status, "historia_discontinua")
        self.assertIn("semanas_consecutivas", gap_result.reason)

    def test_future_values_do_not_change_cutoff_forecast(self):
        panel = seasonal_panel(76)
        origin = panel.iloc[55]["week_start"]
        cfg = config(
            cutoff=panel.iloc[55]["week_end"], coverage_end=panel.iloc[-1]["week_end"],
            sarima_seasonal_order=(1, 0, 0, 52), sarima_candidate_periods=(12,),
        )
        altered = panel.copy()
        altered.loc[altered["week_start"] > origin, "units"] *= 500
        before = forecast_current(panel, cfg, "sarima")
        after = forecast_current(altered, cfg, "sarima")
        pd.testing.assert_series_equal(before["unidades_pronosticadas"], after["unidades_pronosticadas"])
        self.assertEqual(before["modelo_usado"].tolist(), after["modelo_usado"].tolist())
        self.assertEqual(before["motivo"].tolist(), after["motivo"].tolist())

    def test_candidate_period_screen_uses_only_pre_cutoff_values(self):
        panel = seasonal_panel(76)
        origin = panel.iloc[55]["week_start"]
        cfg = config(cutoff=panel.iloc[55]["week_end"], coverage_end=panel.iloc[-1]["week_end"])
        altered = panel.copy()
        altered.loc[altered["week_start"] > origin, "units"] *= 500
        state_before = _history_state(_series_map(panel)[(900001, 1)])
        state_after = _history_state(_series_map(altered)[(900001, 1)])
        result_before = forecast_sarima(state_before, origin, cfg)
        result_after = forecast_sarima(state_after, origin, cfg)
        self.assertEqual(result_before.seasonal_period, 12)
        self.assertEqual(result_before.candidate_assessments, result_after.candidate_assessments)
        self.assertEqual(result_before.values, result_after.values)

    def test_flat_history_does_not_force_a_seasonal_period(self):
        panel = seasonal_panel(72)
        panel["units"] = 12.0
        panel["importe_neto"] = 36.0
        cfg = config(cutoff=panel.iloc[-1]["week_end"], coverage_end=panel.iloc[-1]["week_end"])
        state = _history_state(_series_map(panel)[(900001, 1)])
        with patch("fase2.pronostico.sarima._fit_model") as fit:
            result = forecast_sarima(state, panel.iloc[-1]["week_start"], cfg)
        self.assertIsNone(result.seasonal_period)
        self.assertEqual(result.status, "estacionalidad_no_justificada")
        self.assertFalse(fit.called)
        self.assertEqual(result.candidate_assessments[0].reason, "mejora_temporal_insuficiente_o_inestable")

    def test_fit_failure_and_nonconvergence_are_identified_and_fall_back(self):
        panel = seasonal_panel(72)
        cutoff = panel.iloc[60]["week_end"]
        cfg = config(cutoff=cutoff, coverage_end=panel.iloc[-1]["week_end"], baseline_fallback=True)
        with patch("fase2.pronostico.sarima._fit_model", side_effect=RuntimeError("simulated fit error")):
            failed = forecast_current(panel, cfg, "sarima")
        self.assertEqual(len(failed), 4)
        self.assertTrue(failed["modelo_usado"].eq("ingenuo_respaldo_sarima").all())
        self.assertTrue(failed["motivo"].str.contains("fallo_ajuste:RuntimeError").all())

        nonconverged = type("Result", (), {"mle_retvals": {"converged": False}})()
        with patch("fase2.pronostico.sarima._fit_model", return_value=nonconverged):
            refused = forecast_sarima(_history_state(_series_map(panel)[(900001, 1)]), panel.iloc[60]["week_start"], cfg)
        self.assertEqual(refused.status, "no_convergencia")

    def test_78_week_practice_history_does_not_count_as_annual_sarima(self):
        panel = seasonal_panel(78)
        annual_cfg = config(
            cutoff=panel.iloc[-1]["week_end"], coverage_end=panel.iloc[-1]["week_end"],
            sarima_seasonal_order=(1, 0, 0, 52), sarima_min_cycles=2,
            sarima_candidate_periods=(52,),
            selected_model="auto", sarima_auto_min_common_n=12,
        )
        metrics, backtest, _, chosen, _ = compare_models(panel, annual_cfg)
        sarima = backtest[backtest["modelo"] == "sarima"]
        self.assertTrue(sarima["pronosticado"].isna().all())
        self.assertTrue(sarima["motivo_modelo"].str.contains("historia_insuficiente:.*?/104_semanas").all())
        self.assertIn(chosen, {"ingenuo", "ridge", "bosque_aleatorio"})
        selected = metrics[(metrics["subconjunto"] == "interseccion_seleccion") & (metrics["horizonte"] == 0)]
        models = set(str(selected.iloc[0]["modelos_comparados"]).split("|"))
        self.assertEqual(models, {"ingenuo", "ridge", "bosque_aleatorio"})
        all_common = metrics[(metrics["subconjunto"] == "interseccion_comun") &
                             (metrics["modelo"] == "sarima") & (metrics["horizonte"] == 0)].iloc[0]
        self.assertEqual(int(all_common["n"]), 0)
        self.assertTrue(metrics["tiempo_ajuste_ms_promedio"].notna().any())
        by_series = metrics_by_series(backtest)
        sarima_series = by_series[by_series["modelo"] == "sarima"]
        self.assertEqual(set(sarima_series["horizonte"]), {1, 2, 3, 4})
        self.assertTrue(sarima_series["motivos_sin_pronostico"].str.contains("historia_insuficiente").all())

    def test_auto_selection_uses_all_four_only_when_the_common_sample_is_large_enough(self):
        panel = seasonal_panel(72)
        cfg = config(cutoff=panel.iloc[-1]["week_end"], coverage_end=panel.iloc[-1]["week_end"])
        real_fit = __import__("fase2.pronostico.sarima", fromlist=["_fit_model"])._fit_model
        with patch("fase2.pronostico.sarima._fit_model", wraps=real_fit) as fit:
            metrics, backtest, folds, chosen, _ = compare_models(panel, cfg)
        self.assertEqual(fit.call_count, len(folds))  # one product, one adjustment per cutoff
        all_common = metrics[(metrics["subconjunto"] == "interseccion_comun") &
                             (metrics["horizonte"] == 0) & (metrics["modelo"] == "sarima")].iloc[0]
        self.assertGreaterEqual(int(all_common["n"]), cfg.sarima_auto_min_common_n)
        selected = metrics[(metrics["subconjunto"] == "interseccion_seleccion") &
                           (metrics["horizonte"] == 0) & (metrics["modelo"] == chosen)].iloc[0]
        self.assertEqual(set(str(selected["modelos_comparados"]).split("|")),
                         {"ingenuo", "ridge", "bosque_aleatorio", "sarima"})
        self.assertTrue((backtest.loc[backtest["modelo"] == "sarima", "tiempo_ajuste_ms"] >= 0).all())

    def test_manual_sarima_selection_does_not_claim_a_core_only_comparison(self):
        panel = seasonal_panel(78)
        cfg = config(
            cutoff=panel.iloc[-1]["week_end"], coverage_end=panel.iloc[-1]["week_end"],
            sarima_seasonal_order=(1, 0, 0, 52), sarima_min_cycles=2,
            sarima_candidate_periods=(52,),
            selected_model="sarima",
        )
        metrics, _, _, chosen, _ = compare_models(panel, cfg)
        selected = metrics[(metrics["subconjunto"] == "interseccion_seleccion") &
                           (metrics["modelo"] == "sarima") & (metrics["horizonte"] == 0)].iloc[0]
        self.assertEqual(chosen, "sarima")
        self.assertEqual(set(str(selected["modelos_comparados"]).split("|")),
                         {"ingenuo", "ridge", "bosque_aleatorio", "sarima"})
        self.assertEqual(int(selected["n"]), 0)

    def test_report_status_count_includes_adjusted_and_separates_backup(self):
        current = pd.DataFrame({
            "estado": ["ajustado", "ajustado_con_truncamiento", "pronosticado_respaldo", "sin_pronostico"],
            "unidades_pronosticadas": [3.0, 0.0, 4.0, np.nan],
        })
        self.assertEqual(forecast_status_counts(current), {"validos": 2, "respaldos": 1, "sin_pronostico": 1})

    def test_report_does_not_call_manual_sarima_a_validated_winner_without_common_metrics(self):
        panel = seasonal_panel(78)
        cfg = config(
            cutoff=panel.iloc[-1]["week_end"], coverage_end=panel.iloc[-1]["week_end"],
            sarima_seasonal_order=(1, 0, 0, 52), sarima_candidate_periods=(52,),
            selected_model="sarima", baseline_fallback=True,
        )
        metrics, predictions, folds, chosen, scope = compare_models(panel, cfg)
        current = forecast_current(panel, cfg, chosen)
        with tempfile.TemporaryDirectory() as temp:
            report = write_report(
                Path(temp), panel, {"series_por_corte": scope.to_dict(orient="records"), "sarima": {}},
                pd.DataFrame(), pd.DataFrame(columns=["semana_inicio", "direccion"]), metrics,
                metrics_by_series(predictions), predictions, current, pd.DataFrame(columns=["estado"]),
                pd.DataFrame(), [value + timedelta(days=6) for value in folds], chosen, cfg,
            )
            body = report.read_text(encoding="utf-8")
        self.assertIn("SARIMA · selección manual sin evidencia comparable", body)
        self.assertIn("no se presenta como ganador validado", body)
        self.assertIn("respaldos 4", body)

    def test_manual_sarima_forecast_keeps_purchase_contract(self):
        panel = seasonal_panel(72)
        cfg = config(cutoff=panel.iloc[60]["week_end"], coverage_end=panel.iloc[-1]["week_end"])
        metrics, backtest, _, _, _ = compare_models(panel, cfg)
        current = forecast_current(panel, cfg, "sarima")
        inventory = pd.DataFrame([{
            "producto_id": 900001, "sucursal_id": 1, "fecha": cfg.cutoff, "existencias": 8,
        }])
        purchases, _ = build_purchase_output(panel, inventory, current, backtest, "sarima", cfg)
        self.assertEqual(len(current), 4)
        self.assertEqual(list(purchases.columns), CSV_COLUMNS)
        self.assertEqual(len(purchases), 4)
        self.assertTrue(pd.to_numeric(purchases["unidades_pronosticadas"], errors="coerce").notna().all())

    def test_invalid_sarima_order_is_rejected(self):
        raw = yaml.safe_load(Path("fase2/pronostico/config.example.yaml").read_text(encoding="utf-8"))
        raw["pronostico"]["sarima"]["orden_estacional"] = [1, 0, 0, 1]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.yml"
            path.write_text(yaml.safe_dump(raw), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "orden_estacional"):
                load_config(path)

        raw["pronostico"]["sarima"]["orden_estacional"] = [1, 0, 0, 52]
        raw["pronostico"]["sarima"]["periodos_candidatos"] = [2]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "bad-candidate.yml"
            path.write_text(yaml.safe_dump(raw), encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "periodos_candidatos"):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
