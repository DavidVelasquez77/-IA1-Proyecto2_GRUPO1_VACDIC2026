"""Pruebas del runner local del pipeline (#21)."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from fase2 import pipeline
from fase2.runner_config import (
    EXIT_CONFIG,
    EXIT_OK,
    EXIT_OUTPUT,
    EXIT_SOURCE,
    EXIT_STAGE,
    SourceError,
    check_sources,
    load_config,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "fase2" / "config.example.yaml"

# Etapa real mínima: escribe sus salidas en --salida y, si se pide, metrics.json
# con el run_id y la fecha de corte que recibe del runner.
STAGE_SCRIPT = """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
salida = Path(args[args.index('--salida') + 1])
modo = os.environ.get('MODO_PRUEBA', 'ok')
if modo == 'falla':
    print('error simulado'); sys.exit(7)
for name in os.environ.get('ARCHIVOS', '').split(','):
    if name:
        # COPIAR_<archivo> permite entregar un contenido válido (por ejemplo, el CSV de pronóstico).
        fuente = os.environ.get('COPIAR_' + name.replace('.', '_').replace('-', '_'))
        (salida / name).write_bytes(Path(fuente).read_bytes() if fuente else b'x')
if modo == 'metrics':
    run_id = os.environ['ROBOTIN_RUN_ID'] if os.environ.get('METRICS_OK') else 'otra-corrida'
    (salida / 'metrics.json').write_text(json.dumps({
        'run_id': run_id, 'fecha_corte': os.environ['ROBOTIN_FECHA_CORTE'], 'modelo_version': 'v-test',
        'reglas_version': 'r-test', 'es_fixture': os.environ.get('ES_FIXTURE', '1') == '1'}))
"""


def run_cli(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = pipeline.main(list(argv))
    return code, out.getvalue() + err.getvalue()


class RunnerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.cwd = os.getcwd()
        os.chdir(ROOT)  # Las rutas del ejemplo son relativas a la raíz del repo.
        self.addCleanup(os.chdir, self.cwd)
        self.config = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
        self.config["salida"]["directorio"] = str(self.tmp / "salidas")
        # La limpieza real (#22) se invoca con el mismo intérprete de las pruebas.
        self.config["etapas"]["limpieza"]["comando"] = [sys.executable, "-m", "fase2.limpieza"]
        self.script = self.tmp / "etapa.py"
        self.script.write_text(STAGE_SCRIPT, encoding="utf-8")

    def write_config(self, data: dict | None = None) -> str:
        path = self.tmp / "config.yaml"
        path.write_text(yaml.safe_dump(data or self.config, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return str(path)

    def real_stage(self, nombre: str, **overrides) -> None:
        stage = self.config["etapas"][nombre]
        stage.pop("fixture_dir", None)
        stage.update(modo="real", comando=[sys.executable, str(self.script)], **overrides)

    def run_dir(self, run_id: str) -> Path:
        return self.tmp / "salidas" / run_id


class ConfigValidationTests(RunnerTestCase):
    def test_example_config_is_valid(self) -> None:
        code, output = run_cli("--config", self.write_config(), "--validar")
        self.assertEqual(code, EXIT_OK, output)
        self.assertIn("limpieza(real)", output)
        self.assertIn("abandono(simulada)", output)

    def test_missing_required_field(self) -> None:
        for field in ("fecha_corte", "zona_horaria", "etapas", "salida"):
            with self.subTest(field=field):
                data = yaml.safe_load(yaml.safe_dump(self.config, sort_keys=False))
                del data[field]
                code, output = run_cli("--config", self.write_config(data), "--validar")
                self.assertEqual(code, EXIT_CONFIG)
                self.assertIn(field, output)

    def test_invalid_values_are_rejected(self) -> None:
        cases = {
            "fecha": ("fecha_corte", "29/11/2026"),
            "zona": ("zona_horaria", "Marte/Base"),
        }
        for name, (field, value) in cases.items():
            with self.subTest(name):
                data = yaml.safe_load(yaml.safe_dump(self.config, sort_keys=False))
                data[field] = value
                code, _ = run_cli("--config", self.write_config(data), "--validar")
                self.assertEqual(code, EXIT_CONFIG)

    def test_dependency_must_be_declared_before(self) -> None:
        etapas = self.config["etapas"]
        self.config["etapas"] = {"compras": etapas["compras"], "pronostico": etapas["pronostico"], "limpieza": etapas["limpieza"]}
        code, output = run_cli("--config", self.write_config(), "--validar")
        self.assertEqual(code, EXIT_CONFIG)
        self.assertIn("después de", output)

    def test_missing_config_file_and_bad_run_id(self) -> None:
        self.assertEqual(run_cli("--config", str(self.tmp / "nada.yaml"))[0], EXIT_CONFIG)
        self.assertEqual(run_cli("--config", self.write_config(), "--run-id", "../fuera")[0], EXIT_CONFIG)

    def test_practice_folder_missing_is_a_source_error(self) -> None:
        self.config["origen"]["practica"]["directorio"] = str(self.tmp / "no-existe")
        self.assertEqual(run_cli("--config", self.write_config(), "--validar")[0], EXIT_SOURCE)

    def test_postgres_url_comes_from_environment(self) -> None:
        self.config["etapas"]["pronostico"].update(modo="real", comando=["true"], usa_postgres=True)
        self.config["etapas"]["pronostico"].pop("fixture_dir")
        config = load_config(self.write_config())
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SourceError):
                check_sources(config)

        cursor = mock.MagicMock()
        cursor.fetchone.return_value = (14,)
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cursor
        connect = mock.MagicMock(return_value=conn)
        url = "postgresql://lector:clave-ficticia@pc2.tailnet.invalid:5433/farmacia"
        with mock.patch.dict(os.environ, {"FASE2_DATABASE_URL": url}):
            origen = check_sources(config, connect=connect)
        self.assertEqual(origen["postgres"]["host"], "pc2.tailnet.invalid")
        self.assertEqual(origen["postgres"]["base"], "farmacia")
        self.assertIn("leido_en", origen["postgres"])
        self.assertNotIn("clave-ficticia", json.dumps(origen))

        connect.side_effect = OSError("sin red")
        with mock.patch.dict(os.environ, {"FASE2_DATABASE_URL": url}):
            with self.assertRaises(SourceError) as ctx:
                check_sources(config, connect=connect)
        self.assertNotIn("clave-ficticia", str(ctx.exception))


    def test_declared_tables_are_counted(self) -> None:
        self.config["origen"]["postgres"]["tablas"] = ["venta", "detalle_venta"]
        self.config["etapas"]["pronostico"].update(modo="real", comando=["true"], usa_postgres=True)
        self.config["etapas"]["pronostico"].pop("fixture_dir")
        config = load_config(self.write_config())
        cursor = mock.MagicMock()
        cursor.fetchone.side_effect = [(6100,), (8862,)]
        conn = mock.MagicMock()
        conn.__enter__.return_value.cursor.return_value.__enter__.return_value = cursor
        with mock.patch.dict(os.environ, {"FASE2_DATABASE_URL": "postgresql://u:p@h:5433/farmacia"}):
            origen = check_sources(config, connect=mock.MagicMock(return_value=conn))
        self.assertEqual(origen["postgres"]["tablas"], {"venta": 6100, "detalle_venta": 8862})

    def test_bad_identifiers_and_reserved_stage_names(self) -> None:
        self.config["origen"]["postgres"]["tablas"] = ['venta"; DROP TABLE x; --']
        self.assertEqual(run_cli("--config", self.write_config(), "--validar")[0], EXIT_CONFIG)
        del self.config["origen"]["postgres"]["tablas"]
        for nombre in ("paquete", "logs", "empaquetar"):
            with self.subTest(nombre=nombre):
                data = yaml.safe_load(yaml.safe_dump(self.config, sort_keys=False))
                data["etapas"][nombre] = dict(data["etapas"]["reglas"])
                code, output = run_cli("--config", self.write_config(data), "--validar")
                self.assertEqual(code, EXIT_CONFIG)
                self.assertIn("reservado", output)

    def test_both_sources_are_required(self) -> None:
        for fuente in ("postgres", "practica"):
            with self.subTest(fuente=fuente):
                data = yaml.safe_load(yaml.safe_dump(self.config, sort_keys=False))
                del data["origen"][fuente]
                code, output = run_cli("--config", self.write_config(data), "--validar")
                self.assertEqual(code, EXIT_CONFIG)
                self.assertIn(f"origen.{fuente}", output)


class ExecutionTests(RunnerTestCase):
    def test_stage_logs_use_utf8_even_with_legacy_console_encoding(self) -> None:
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-utf8")
        self.assertEqual(code, EXIT_OK, output)
        self.assertIn("→", (self.run_dir("run-utf8") / "logs" / "limpieza.log").read_text(encoding="utf-8"))

    def test_simulated_run_publishes_package(self) -> None:
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-prueba-001")
        self.assertEqual(code, EXIT_OK, output)
        run_dir = self.run_dir("run-prueba-001")
        run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["estado"], "completada")
        self.assertEqual([e["nombre"] for e in run["etapas"]],
                         ["limpieza", "pronostico", "compras", "reglas", "abandono", "empaquetar"])
        exported = {Path(path).as_posix() for path in run["etapas"][2]["archivos"]}
        self.assertIn("compras/orden-proveedor-demo.csv", exported)
        manifest = json.loads((run_dir / "paquete/models/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["run_id"], "run-prueba-001")
        self.assertEqual(manifest["fecha_corte"], "2026-11-29")
        self.assertTrue(manifest["es_fixture"])
        for path in ("abandono/model.onnx", "abandono/metrics.json", "reglas/reglas.json", "reglas/metrics.json"):
            self.assertTrue((run_dir / "paquete/models" / path).is_file(), path)
        self.assertTrue((run_dir / "config.efectiva.yaml").is_file())
        self.assertEqual(len(run["origen"]["practica"]["archivos"]), 5)

    def test_each_run_gets_its_own_folder(self) -> None:
        config = self.write_config()
        self.assertEqual(run_cli("--config", config)[0], EXIT_OK)
        self.assertEqual(run_cli("--config", config)[0], EXIT_OK)
        runs = sorted(p.name for p in (self.tmp / "salidas").iterdir())
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(name.startswith("run-") for name in runs))
        self.assertEqual(run_cli("--config", config, "--run-id", runs[0])[0], EXIT_CONFIG)

    def test_failing_stage_is_reported_and_no_package(self) -> None:
        self.real_stage("pronostico")
        with mock.patch.dict(os.environ, {"MODO_PRUEBA": "falla"}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-falla")
        self.assertEqual(code, EXIT_STAGE)
        self.assertIn("pronostico", output)
        run_dir = self.run_dir("run-falla")
        run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["estado"], "fallida")
        self.assertEqual(run["etapa_fallida"], "pronostico")
        estados = {e["nombre"]: e["estado"] for e in run["etapas"]}
        self.assertEqual(estados["compras"], "omitida")  # Depende de pronostico.
        self.assertEqual(estados["reglas"], "completada")  # Independiente.
        self.assertFalse((run_dir / "paquete").exists())
        self.assertIn("error simulado", (run_dir / "logs/pronostico.log").read_text(encoding="utf-8"))

    def test_missing_required_output_fails_visibly(self) -> None:
        self.real_stage("reglas")
        with mock.patch.dict(os.environ, {"ARCHIVOS": "reglas.json"}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-salida")
        self.assertEqual(code, EXIT_OUTPUT)
        self.assertIn("metrics.json", output)
        self.assertFalse((self.run_dir("run-salida") / "paquete").exists())

    def test_real_stage_receives_run_context(self) -> None:
        self.real_stage("abandono")
        env = {"MODO_PRUEBA": "metrics", "METRICS_OK": "1", "ARCHIVOS": "model.onnx"}
        with mock.patch.dict(os.environ, env):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-real")
        self.assertEqual(code, EXIT_OK, output)
        manifest = json.loads((self.run_dir("run-real") / "paquete/models/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["artefactos"]["abandono"]["modelo_version"], "v-test")

    def test_real_artifact_from_another_run_is_rejected(self) -> None:
        self.real_stage("abandono")
        with mock.patch.dict(os.environ, {"MODO_PRUEBA": "metrics", "ARCHIVOS": "model.onnx"}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-mezcla")
        self.assertEqual(code, EXIT_OUTPUT)
        run = json.loads((self.run_dir("run-mezcla") / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["etapa_fallida"], "empaquetar")
        self.assertFalse((self.run_dir("run-mezcla") / "paquete").exists())

    def test_es_fixture_follows_every_stage(self) -> None:
        # abandono y reglas reales, pero limpieza simulada: el paquete sigue siendo de prueba.
        self.real_stage("abandono")
        self.real_stage("reglas")
        env = {"MODO_PRUEBA": "metrics", "METRICS_OK": "1", "ARCHIVOS": "model.onnx,reglas.json"}
        with mock.patch.dict(os.environ, env):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-mixto")
        self.assertEqual(code, EXIT_OK, output)
        manifest = json.loads((self.run_dir("run-mixto") / "paquete/models/manifest.json").read_text(encoding="utf-8"))
        self.assertIs(manifest["es_fixture"], True)

        # Una etapa real que declara es_fixture distinto al de la corrida se rechaza.
        with mock.patch.dict(os.environ, {**env, "ES_FIXTURE": "0"}):
            code, _ = run_cli("--config", self.write_config(), "--run-id", "run-mixto-2")
        self.assertEqual(code, EXIT_OUTPUT)

        # Todas las etapas reales: es_fixture false.
        for nombre in ("limpieza", "pronostico", "compras"):
            self.real_stage(nombre)
        archivos = ",".join(["model.onnx", "reglas.json", "pronostico_compras.csv", "orden.csv",
                             "sin_correspondencia.csv", "reporte_calidad.json"])
        self.config["etapas"]["limpieza"]["salidas_obligatorias"] = ["reporte_calidad.json"]
        self.config["etapas"]["pronostico"]["salidas_obligatorias"] = ["pronostico_compras.csv"]
        # El pronóstico real se valida contra su contrato: se entrega el CSV versionado de #23.
        csv_valido = str(ROOT / "docs/fase-2/resultados/pronostico-compras-2026-11-29.csv")
        with mock.patch.dict(os.environ, {**env, "ES_FIXTURE": "0", "ARCHIVOS": archivos,
                                          "COPIAR_pronostico_compras_csv": csv_valido}):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-real-total")
        self.assertEqual(code, EXIT_OK, output)
        manifest = json.loads((self.run_dir("run-real-total") / "paquete/models/manifest.json").read_text(encoding="utf-8"))
        self.assertIs(manifest["es_fixture"], False)

    def test_unexpected_error_marks_run_failed(self) -> None:
        with mock.patch.object(pipeline, "run_stage", side_effect=RuntimeError("disco lleno")):
            code, output = run_cli("--config", self.write_config(), "--run-id", "run-inesperado")
        self.assertEqual(code, EXIT_STAGE)
        run = json.loads((self.run_dir("run-inesperado") / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["estado"], "fallida")
        self.assertIn("disco lleno", run["error"])
        self.assertEqual(run["etapa_fallida"], "limpieza")

        def falla_en_abandono(stage, *args):
            if stage.nombre == "abandono":
                raise PermissionError("sin permiso")
            return original(stage, *args)

        original = pipeline.run_stage
        with mock.patch.object(pipeline, "run_stage", side_effect=falla_en_abandono):
            code, _ = run_cli("--config", self.write_config(), "--run-id", "run-inesperado-2")
        run = json.loads((self.run_dir("run-inesperado-2") / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(run["etapa_fallida"], "abandono")
        self.assertFalse((self.run_dir("run-inesperado") / "paquete").exists())

    def test_partial_run_never_publishes(self) -> None:
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-parcial", "--solo", "limpieza,reglas")
        self.assertEqual(code, EXIT_OK, output)
        run = json.loads((self.run_dir("run-parcial") / "run.json").read_text(encoding="utf-8"))
        self.assertTrue(run["parcial"])
        self.assertIsNone(run["paquete"])
        self.assertFalse((self.run_dir("run-parcial") / "paquete").exists())
        self.assertEqual(run_cli("--config", self.write_config(), "--solo", "inventada")[0], EXIT_CONFIG)
        code, output = run_cli("--config", self.write_config(), "--run-id", "run-aviso", "--solo", "compras")
        self.assertIn("depende de pronostico", output)

    def test_output_path_is_configurable(self) -> None:
        self.config["salida"]["directorio"] = str(self.tmp / "otra" / "ruta")
        code, _ = run_cli("--config", self.write_config(), "--run-id", "run-ruta")
        self.assertEqual(code, EXIT_OK)
        self.assertTrue((self.tmp / "otra/ruta/run-ruta/run.json").is_file())

    def test_swapping_one_mock_keeps_the_others(self) -> None:
        self.real_stage("reglas")
        with mock.patch.dict(os.environ, {"MODO_PRUEBA": "metrics", "ARCHIVOS": "reglas.json"}):
            code, _ = run_cli("--config", self.write_config(), "--run-id", "run-swap")
        # reglas real con run_id ajeno se rechaza al empaquetar; las demás etapas siguieron simuladas.
        run = json.loads((self.run_dir("run-swap") / "run.json").read_text(encoding="utf-8"))
        modos = {e["nombre"]: e["modo"] for e in run["etapas"]}
        self.assertEqual(modos["reglas"], "real")
        self.assertEqual(modos["limpieza"], "real")
        self.assertEqual({modos[n] for n in ("pronostico", "compras", "abandono")}, {"simulada"})
        self.assertEqual(code, EXIT_OUTPUT)


if __name__ == "__main__":
    unittest.main()
