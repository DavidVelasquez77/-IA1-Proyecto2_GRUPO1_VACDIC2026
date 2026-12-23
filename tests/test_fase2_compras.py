"""Pruebas unitarias e integración local para fase2/compras (#32)."""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from fase2 import pipeline
from fase2.compras.__main__ import main as compras_main
from fase2.compras.export import ORDER_CSV_COLUMNS, UNMATCHED_CSV_COLUMNS
from fase2.runner_config import EXIT_OK

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, headers: list[str], rows: list[list[object]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)
    return path


class Fase2ComprasTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _prepare_catalog_dir(self, base: Path, *, include_abastecimiento: bool = False) -> Path:
        csv_dir = base / "limpieza"
        _write_csv(
            csv_dir / "producto.csv",
            ["producto_id", "nombre", "principio_activo", "laboratorio", "presentacion", "categoria", "precio_venta", "costo", "requiere_receta"],
            [
                [1, "Aspirina", "acido acetilsalicilico", "Bayer", "tabletas x 20", "analgesicos", 25.0, 12.0, "false"],
                [2, "Acetaminofen", "paracetamol", "Genfar", "tabletas x 24", "analgesicos", 20.0, 9.0, "false"],
                [3, "Ibuprofeno", "ibuprofeno", "Pfizer", "tabletas x 20", "analgesicos", 30.0, 14.0, "false"],
                [4, "Sin Proveedor", "compuesto_x", "", "capsulas x 10", "varios", 18.0, 8.0, "false"],
                [5, "Doble Lab", "compuesto_y", "Lab Alfa", "sobres x 10", "varios", 22.0, 10.0, "false"],
            ],
        )
        _write_csv(
            csv_dir / "sucursal.csv",
            ["sucursal_id", "nombre", "region", "fecha_apertura", "estado"],
            [
                [1, "Zona 1", "Central", "2020-01-01", "abierta"],
                [2, "Zona 10", "Central", "2020-06-01", "abierta"],
            ],
        )
        if include_abastecimiento:
            _write_csv(
                csv_dir / "abastecimiento.csv",
                ["producto_id", "laboratorio"],
                [
                    [1, "Bayer"],
                    [5, "Lab Beta"],  # Difiere de Lab Alfa en producto.csv -> asociación ambigua
                ],
            )
        return csv_dir

    def test_multiple_providers_and_reproducibility(self) -> None:
        csv_dir = self._prepare_catalog_dir(self.tmp)
        forecast_csv = _write_csv(
            self.tmp / "pronostico.csv",
            [
                "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas",
                "fecha_corte", "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
            ],
            [
                [1, 1, "2026-11-30", 5.0, "2026-11-29", 10, 4, 14],
                [1, 1, "2026-12-07", 5.0, "2026-11-29", 10, 4, 14],
                [1, 1, "2026-12-14", 5.0, "2026-11-29", 10, 4, 14],
                [1, 1, "2026-12-21", 5.0, "2026-11-29", 10, 4, 14],
                [2, 2, "2026-11-30", 8.0, "2026-11-29", 5, 3, 30],
                [2, 2, "2026-12-07", 8.0, "2026-11-29", 5, 3, 30],
                [2, 2, "2026-12-14", 8.0, "2026-11-29", 5, 3, 30],
                [2, 2, "2026-12-21", 8.0, "2026-11-29", 5, 3, 30],
            ],
        )

        out_a = self.tmp / "out_a"
        out_b = self.tmp / "out_b"
        rc_a = compras_main(
            [
                "--pronostico-csv", str(forecast_csv),
                "--csv-dir", str(csv_dir),
                "--salida", str(out_a),
                "--run-id", "run-repro-001",
                "--version", "compras-v1.0.0",
            ]
        )
        rc_b = compras_main(
            [
                "--pronostico-csv", str(forecast_csv),
                "--csv-dir", str(csv_dir),
                "--salida", str(out_b),
                "--run-id", "run-repro-001",
                "--version", "compras-v1.0.0",
            ]
        )
        self.assertEqual(rc_a, 0)
        self.assertEqual(rc_b, 0)

        bayer_csv = out_a / "orden_bayer.csv"
        genfar_csv = out_a / "orden_genfar.csv"
        self.assertTrue(bayer_csv.is_file())
        self.assertTrue(genfar_csv.is_file())
        self.assertEqual(bayer_csv.read_bytes(), (out_b / "orden_bayer.csv").read_bytes())
        self.assertEqual(genfar_csv.read_bytes(), (out_b / "orden_genfar.csv").read_bytes())
        self.assertEqual((out_a / "sin_correspondencia.csv").read_bytes(), (out_b / "sin_correspondencia.csv").read_bytes())

        bayer_rows = _read_csv_rows(bayer_csv)
        self.assertEqual(list(bayer_rows[0].keys()), ORDER_CSV_COLUMNS)
        self.assertEqual(len(bayer_rows), 1)
        self.assertEqual(bayer_rows[0]["proveedor"], "Bayer")
        self.assertEqual(bayer_rows[0]["producto"], "Aspirina")
        self.assertEqual(bayer_rows[0]["sucursal"], "Zona 1")
        self.assertEqual(bayer_rows[0]["periodo"], "2026-11-30..2026-12-21")
        # Consolidación de 4 semanas SIN sumar 4 veces 14 (= 56) ni restar existencias dos veces:
        self.assertEqual(bayer_rows[0]["cantidad_sugerida"], "14")
        self.assertEqual(bayer_rows[0]["run_id"], "run-repro-001")
        self.assertEqual(bayer_rows[0]["version_corrida"], "compras-v1.0.0")

    def test_sufficient_stock_omits_empty_provider_csv(self) -> None:
        csv_dir = self._prepare_catalog_dir(self.tmp)
        # Solo producto 3 (Pfizer) con cantidad_sugerida == 0 -> NO debe crear orden_pfizer.csv
        forecast_csv = _write_csv(
            self.tmp / "pronostico_zero.csv",
            [
                "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas",
                "fecha_corte", "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
            ],
            [
                [3, 1, "2026-11-30", 2.0, "2026-11-29", 30, 5, 0],
                [3, 1, "2026-12-07", 2.0, "2026-11-29", 30, 5, 0],
                [3, 1, "2026-12-14", 2.0, "2026-11-29", 30, 5, 0],
                [3, 1, "2026-12-21", 2.0, "2026-11-29", 30, 5, 0],
            ],
        )
        out_dir = self.tmp / "out_zero"
        rc = compras_main(
            [
                "--pronostico-csv", str(forecast_csv),
                "--csv-dir", str(csv_dir),
                "--salida", str(out_dir),
                "--run-id", "run-zero-001",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(list(out_dir.glob("orden_*.csv")), [])
        self.assertTrue((out_dir / "sin_correspondencia.csv").is_file())
        self.assertEqual(_read_csv_rows(out_dir / "sin_correspondencia.csv"), [])

        summary = json.loads((out_dir / "resumen_compras.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["ordenes_generadas"], 0)
        self.assertEqual(summary["omitidas_inventario_suficiente"], 1)
        self.assertEqual(summary["detalle_inventario_suficiente"][0]["motivo"], "inventario_suficiente")

    def test_unmatched_reasons_unknown_ambiguous_missing_product_and_incomplete(self) -> None:
        csv_dir = self._prepare_catalog_dir(self.tmp, include_abastecimiento=True)
        forecast_csv = _write_csv(
            self.tmp / "pronostico_anomalias.csv",
            [
                "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas",
                "fecha_corte", "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
            ],
            [
                # Producto 4 sin proveedor
                [4, 1, "2026-11-30", 5.0, "2026-11-29", 1, 2, 21],
                [4, 1, "2026-12-07", 5.0, "2026-11-29", 1, 2, 21],
                [4, 1, "2026-12-14", 5.0, "2026-11-29", 1, 2, 21],
                [4, 1, "2026-12-21", 5.0, "2026-11-29", 1, 2, 21],
                # Producto 5 con proveedor ambiguo (producto.csv=Lab Alfa vs abastecimiento.csv=Lab Beta)
                [5, 1, "2026-11-30", 4.0, "2026-11-29", 2, 2, 16],
                [5, 1, "2026-12-07", 4.0, "2026-11-29", 2, 2, 16],
                [5, 1, "2026-12-14", 4.0, "2026-11-29", 2, 2, 16],
                [5, 1, "2026-12-21", 4.0, "2026-11-29", 2, 2, 16],
                # Producto inexistente 888
                [888, 1, "2026-11-30", 3.0, "2026-11-29", 0, 2, 14],
                # Pronóstico/inventario incompleto (cantidad sugerida vacía)
                [1, 2, "2026-11-30", 3.0, "2026-11-29", 10, "", ""],
                # Cantidad inconsistente entre semanas
                [2, 1, "2026-11-30", 3.0, "2026-11-29", 5, 2, 9],
                [2, 1, "2026-12-07", 3.0, "2026-11-29", 5, 2, 11],
            ],
        )
        out_dir = self.tmp / "out_unmatched"
        rc = compras_main(
            [
                "--pronostico-csv", str(forecast_csv),
                "--csv-dir", str(csv_dir),
                "--salida", str(out_dir),
                "--run-id", "run-unmatched-001",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(list(out_dir.glob("orden_*.csv")), [])
        unmatched_rows = _read_csv_rows(out_dir / "sin_correspondencia.csv")
        self.assertEqual(list(unmatched_rows[0].keys()), UNMATCHED_CSV_COLUMNS)
        motivos_by_pid = {int(r["producto_id"]): r["motivo"] for r in unmatched_rows}
        self.assertEqual(motivos_by_pid[4], "proveedor_no_identificado")
        self.assertEqual(motivos_by_pid[5], "asociacion_ambigua_proveedor")
        self.assertEqual(motivos_by_pid[888], "producto_no_encontrado")
        self.assertEqual(motivos_by_pid[1], "pronostico_o_inventario_incompleto")
        self.assertEqual(motivos_by_pid[2], "cantidad_sugerida_inconsistente_entre_semanas")

    def test_raw_fixture_without_precomputed_qty_applies_formula_17_once(self) -> None:
        csv_dir = self._prepare_catalog_dir(self.tmp)
        # Fixture sin columna cantidad_sugerida_total_4_semanas:
        # suma = 4.2 + 5.1 + 6.0 + 4.9 = 20.2; + stock_seguridad(5) - existencias(10) = 15.2 -> ceil = 16
        forecast_csv = _write_csv(
            self.tmp / "pronostico_raw.csv",
            ["producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas", "fecha_corte", "existencias", "stock_seguridad"],
            [
                [1, 1, "2026-11-30", 4.2, "2026-11-29", 10, 5],
                [1, 1, "2026-12-07", 5.1, "2026-11-29", 10, 5],
                [1, 1, "2026-12-14", 6.0, "2026-11-29", 10, 5],
                [1, 1, "2026-12-21", 4.9, "2026-11-29", 10, 5],
            ],
        )
        out_dir = self.tmp / "out_formula"
        rc = compras_main(
            [
                "--pronostico-csv", str(forecast_csv),
                "--csv-dir", str(csv_dir),
                "--salida", str(out_dir),
                "--run-id", "run-formula-001",
            ]
        )
        self.assertEqual(rc, 0)
        rows = _read_csv_rows(out_dir / "orden_bayer.csv")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cantidad_sugerida"], "16")

    def test_pipeline_integration_with_real_compras_stage(self) -> None:
        config = yaml.safe_load((REPO_ROOT / "fase2" / "config.example.yaml").read_text(encoding="utf-8"))
        config["salida"]["directorio"] = str(self.tmp / "salidas")
        config["etapas"]["compras"].pop("fixture_dir", None)
        config["etapas"]["compras"].update(
            modo="real",
            comando=[sys.executable, "-m", "fase2.compras"],
            parametros={"compras_version": "compras-test-pipeline"},
        )
        cfg_path = self.tmp / "config_pipeline.yaml"
        cfg_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")

        cwd = Path.cwd()
        try:
            import os
            os.chdir(REPO_ROOT)
            code = pipeline.main(["--config", str(cfg_path), "--run-id", "run-compras-pipe-001", "--solo", "limpieza,pronostico,compras"])
        finally:
            os.chdir(cwd)

        self.assertEqual(code, EXIT_OK)
        compras_dir = self.tmp / "salidas" / "run-compras-pipe-001" / "compras"
        # pronostico-compras-ejemplo.csv tiene 900001 (38 unidades, Laboratorio Demo Uno) y 900002 (0 unidades)
        demo_csv = compras_dir / "orden_laboratorio_demo_uno.csv"
        self.assertTrue(demo_csv.is_file())
        rows = _read_csv_rows(demo_csv)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["producto_id"], "900001")
        self.assertEqual(rows[0]["cantidad_sugerida"], "38")
        self.assertEqual(rows[0]["run_id"], "run-compras-pipe-001")
        self.assertTrue((compras_dir / "sin_correspondencia.csv").is_file())
        summary = json.loads((compras_dir / "resumen_compras.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["omitidas_inventario_suficiente"], 1)

    def test_pipeline_integration_passes_with_zero_positive_orders(self) -> None:
        pronostico_dir = self.tmp / "fixture_pronostico_zero"
        _write_csv(
            pronostico_dir / "pronostico-compras-ejemplo.csv",
            [
                "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas",
                "fecha_corte", "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
            ],
            [
                # Inventario suficiente -> 0 ordenes positivas
                [900002, 9901, "2026-01-05", 3.0, "2026-01-04", 30, 4, 0],
                [900002, 9901, "2026-01-12", 4.0, "2026-01-04", 30, 4, 0],
                [900002, 9901, "2026-01-19", 4.0, "2026-01-04", 30, 4, 0],
                [900002, 9901, "2026-01-26", 5.0, "2026-01-04", 30, 4, 0],
                # Producto inexistente -> solo sin_correspondencia.csv
                [999999, 9901, "2026-01-05", 2.0, "2026-01-04", 0, 2, 10],
            ],
        )

        config = yaml.safe_load((REPO_ROOT / "fase2" / "config.example.yaml").read_text(encoding="utf-8"))
        config["salida"]["directorio"] = str(self.tmp / "salidas")
        config["etapas"]["pronostico"]["fixture_dir"] = str(pronostico_dir)
        config["etapas"]["compras"].pop("fixture_dir", None)
        config["etapas"]["compras"].update(
            modo="real",
            comando=[sys.executable, "-m", "fase2.compras"],
            parametros={"compras_version": "compras-test-zero-pipeline"},
        )
        cfg_path = self.tmp / "config_pipeline_zero.yaml"
        cfg_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")

        cwd = Path.cwd()
        try:
            import os
            os.chdir(REPO_ROOT)
            code = pipeline.main(["--config", str(cfg_path), "--run-id", "run-compras-zero-001", "--solo", "limpieza,pronostico,compras"])
        finally:
            os.chdir(cwd)

        self.assertEqual(code, EXIT_OK)
        compras_dir = self.tmp / "salidas" / "run-compras-zero-001" / "compras"
        self.assertEqual(list(compras_dir.glob("orden_*.csv")), [])
        unmatched_rows = _read_csv_rows(compras_dir / "sin_correspondencia.csv")
        self.assertEqual(len(unmatched_rows), 1)
        self.assertEqual(unmatched_rows[0]["motivo"], "producto_no_encontrado")
        summary = json.loads((compras_dir / "resumen_compras.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["ordenes_generadas"], 0)
        self.assertEqual(summary["omitidas_inventario_suficiente"], 1)
        self.assertEqual(summary["filas_sin_correspondencia"], 1)


if __name__ == "__main__":
    unittest.main()
