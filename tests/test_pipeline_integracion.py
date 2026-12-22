"""Integración de etapas reales en el runner (#22): contrato del pronóstico y reportes del paquete."""

import csv
import json
import os
import sys
from datetime import date
from pathlib import Path
from unittest import mock

import unittest

from fase2.runner_config import EXIT_OK, EXIT_OUTPUT, load_config
from fase2.validar_salidas import COLUMNAS_PRONOSTICO, validar_pronostico
try:  # discover -s tests (raíz en sys.path) o python -m unittest tests.<módulo>
    from test_pipeline_runner import ROOT, RunnerTestCase, run_cli
except ModuleNotFoundError:
    from tests.test_pipeline_runner import ROOT, RunnerTestCase, run_cli

CORTE = date(2026, 11, 29)
VERSIONADO = ROOT / "docs" / "fase-2" / "resultados" / "pronostico-compras-2026-11-29.csv"

# Etapa de pronóstico falsa: copia el CSV indicado y crea las demás salidas obligatorias.
PRONOSTICO_FALSO = """
import os, shutil, sys
from pathlib import Path
args = sys.argv[1:]
salida = Path(args[args.index('--salida') + 1])
shutil.copy(os.environ['CSV_FUENTE'], salida / 'pronostico_compras.csv')
(salida / 'metricas_pronostico.csv').write_text('modelo,mae\\nridge,1.3\\n', encoding='utf-8')
(salida / 'reporte-quiebres-pronostico.html').write_text('<html></html>', encoding='utf-8')
"""


def filas_validas() -> list[dict[str, str]]:
    semanas = ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"]
    return [
        {"producto_id": "1", "sucursal_id": "1", "semana_inicio": s, "unidades_pronosticadas": "2.5",
         "fecha_corte": "2026-11-29", "existencias_al_corte": "80", "stock_seguridad_unidades": "5",
         "cantidad_sugerida_total_4_semanas": "0"}
        for s in semanas
    ]


def escribir(carpeta: Path, filas: list[dict[str, str]], columnas: list[str] = COLUMNAS_PRONOSTICO) -> Path:
    ruta = carpeta / "pronostico_compras.csv"
    with ruta.open("w", encoding="utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=columnas, extrasaction="ignore")
        escritor.writeheader()
        escritor.writerows(filas)
    return ruta


class ContratoPronosticoTests(RunnerTestCase):
    def test_csv_versionado_de_23_cumple_el_contrato(self) -> None:
        carpeta = self.tmp / "versionado"
        carpeta.mkdir()
        (carpeta / "pronostico_compras.csv").write_bytes(VERSIONADO.read_bytes())
        self.assertEqual(validar_pronostico(carpeta, CORTE), [])

    def test_columnas_distintas_se_rechazan(self) -> None:
        escribir(self.tmp, filas_validas(), COLUMNAS_PRONOSTICO[:-1])
        self.assertIn("columnas del contrato", validar_pronostico(self.tmp, CORTE)[0])

    def test_corte_semanas_y_valores_se_revisan(self) -> None:
        casos = {
            "fecha_corte": lambda f: f[0].update(fecha_corte="2026-11-22"),
            "4 semanas": lambda f: f.pop(),
            "no se repite": lambda f: f[1].update(cantidad_sugerida_total_4_semanas="9"),
            "no negativo": lambda f: f[2].update(existencias_al_corte="-1"),
            "negativa": lambda f: f[3].update(unidades_pronosticadas="-0.5"),
            "lunes": lambda f: f[0].update(semana_inicio="2026-12-01"),
        }
        for esperado, cambio in casos.items():
            with self.subTest(esperado=esperado):
                filas = filas_validas()
                cambio(filas)
                problemas = validar_pronostico(escribir(self.tmp, filas).parent, CORTE)
                self.assertTrue(any(esperado in p for p in problemas), problemas)

    def test_vacios_permitidos_por_el_contrato(self) -> None:
        filas = filas_validas()
        for fila in filas:
            fila.update(unidades_pronosticadas="", existencias_al_corte="", cantidad_sugerida_total_4_semanas="")
        self.assertEqual(validar_pronostico(escribir(self.tmp, filas).parent, CORTE), [])


class IntegracionRunnerTests(RunnerTestCase):
    def pronostico_real(self) -> None:
        script = self.tmp / "pronostico_falso.py"
        script.write_text(PRONOSTICO_FALSO, encoding="utf-8")
        etapa = self.config["etapas"]["pronostico"]
        etapa.pop("fixture_dir", None)
        etapa.update(modo="real", comando=[sys.executable, str(script)],
                     salidas_obligatorias=["pronostico_compras.csv", "metricas_pronostico.csv",
                                           "reporte-quiebres-pronostico.html"])

    def test_configuracion_integrada_de_ejemplo_es_valida(self) -> None:
        config = load_config(ROOT / "fase2" / "config.integrado.example.yaml")
        reales = {e.nombre for e in config.etapas if e.modo == "real"}
        self.assertEqual(reales, {"limpieza", "pronostico", "compras", "reglas", "abandono"})
        self.assertTrue(config.usa_postgres)

    def test_pronostico_fuera_de_contrato_detiene_la_corrida(self) -> None:
        self.pronostico_real()
        filas = filas_validas()
        filas[0]["fecha_corte"] = "2026-11-22"
        fuente = escribir(self.tmp, filas)
        with mock.patch.dict(os.environ, {"CSV_FUENTE": str(fuente)}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-contrato")
        self.assertEqual(code, EXIT_OUTPUT)
        self.assertIn("fuera de contrato", output)
        run = json.loads((self.run_dir("run-contrato") / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["etapa_fallida"], "pronostico")
        # Compras depende del pronóstico y no se ejecuta con una salida inválida.
        compras = next(e for e in run["etapas"] if e["nombre"] == "compras")
        self.assertEqual(compras["estado"], "omitida")
        self.assertFalse((self.run_dir("run-contrato") / "paquete").exists())

    def test_paquete_incluye_reportes_y_registro_de_entradas(self) -> None:
        self.pronostico_real()
        with mock.patch.dict(os.environ, {"CSV_FUENTE": str(escribir(self.tmp, filas_validas()))}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-reportes")
        self.assertEqual(code, EXIT_OK, output)
        reportes = self.run_dir("run-reportes") / "paquete" / "reportes"
        for nombre in ("limpieza/reporte_calidad.json", "pronostico/pronostico_compras.csv",
                       "pronostico/reporte-quiebres-pronostico.html"):
            self.assertTrue((reportes / nombre).is_file(), nombre)
        indice = json.loads((reportes / "indice.json").read_text(encoding="utf-8"))
        self.assertEqual(indice["run_id"], "run-reportes")
        self.assertIn("practica", indice["origen"])
        self.assertEqual(len(indice["archivos"]["pronostico/pronostico_compras.csv"]), 64)
        # Los modelos para Marketing siguen en paquete/models sin cambios de formato.
        self.assertTrue((self.run_dir("run-reportes") / "paquete/models/manifest.json").is_file())

    def test_paquete_coincide_con_el_cargador_de_marketing(self) -> None:
        # artifacts.ts lee run_id/fecha_corte en la raíz y, sin rutas opcionales, estas rutas fijas.
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-marketing")
        self.assertEqual(code, EXIT_OK, output)
        models = self.run_dir("run-marketing") / "paquete" / "models"
        manifest = json.loads((models / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["run_id"], manifest["fecha_corte"]), ("run-marketing", "2026-11-29"))
        for ruta in ("abandono/model.onnx", "abandono/metrics.json", "reglas/reglas.json", "reglas/metrics.json"):
            self.assertTrue((models / ruta).is_file(), ruta)
        self.assertEqual(manifest["artefactos"]["abandono"]["modelo"], "abandono/model.onnx")
        # Sin claves de ruta en la raíz, el cargador usa exactamente las rutas anteriores.
        self.assertNotIn("abandono", manifest)
        self.assertNotIn("reglas", manifest)

    def test_version_del_modelo_con_el_nombre_que_usa_marketing(self) -> None:
        self.real_stage("abandono")
        script = self.tmp / "abandono.py"
        script.write_text(
            "import json, os, sys\nfrom pathlib import Path\n"
            "salida = Path(sys.argv[sys.argv.index('--salida') + 1])\n"
            "(salida / 'model.onnx').write_bytes(b'onnx')\n"
            "(salida / 'metrics.json').write_text(json.dumps({'run_id': os.environ['ROBOTIN_RUN_ID'],"
            " 'fecha_corte': os.environ['ROBOTIN_FECHA_CORTE'], 'es_fixture': True,"
            " 'version_modelo': 'abandono-v2'}))\n", encoding="utf-8")
        self.config["etapas"]["abandono"]["comando"] = [sys.executable, str(script)]
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-version")
        self.assertEqual(code, EXIT_OK, output)
        manifest = json.loads((self.run_dir("run-version") / "paquete/models/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["artefactos"]["abandono"]["modelo_version"], "abandono-v2")

    def test_pronostico_simulado_no_se_valida_contra_el_contrato(self) -> None:
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-simulado")
        self.assertEqual(code, EXIT_OK, output)


if __name__ == "__main__":
    unittest.main()
