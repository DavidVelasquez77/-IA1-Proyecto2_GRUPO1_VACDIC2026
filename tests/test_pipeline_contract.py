"""Checks for the Fase 2 pipeline contract (#16) and its sample outputs."""

import csv
import json
import re
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "pipeline.md"
DICCIONARIO = ROOT / "fase2" / "docs" / "diccionario-datos.md"
REGLAS = ROOT / "fase2" / "docs" / "reglas-calidad.md"
CONFIG = ROOT / "fase2" / "docs" / "config.ejemplo.yaml"
MUESTRAS = ROOT / "fase2" / "docs" / "muestras"

HEADERS = {
    "cliente": ["cliente_id", "nombre", "genero", "fecha_nacimiento", "correo", "municipio", "afiliado_lealtad", "fecha_registro"],
    "detalle_venta": ["detalle_id", "venta_id", "producto_id", "cantidad", "precio_unitario", "descuento"],
    "producto": ["producto_id", "nombre", "principio_activo", "laboratorio", "presentacion", "categoria", "precio_venta", "costo", "requiere_receta"],
    "sucursal": ["sucursal_id", "nombre", "region", "fecha_apertura", "estado"],
    "venta": ["venta_id", "fecha", "sucursal_id", "cliente_id", "total"],
}
STAGES = ["limpieza", "pronostico", "compras", "reglas", "abandono"]
SECRET = re.compile(r"(postgres(ql)?://[^\s*]+:[^\s*@]+@|password|contrase[ñn]a\s*[:=])", re.IGNORECASE)


def read_csv(name: str) -> list[dict[str, str]]:
    with (MUESTRAS / "limpia" / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def load_json(name: str) -> dict:
    return json.loads((MUESTRAS / name).read_text(encoding="utf-8"))


class PipelineContractTests(unittest.TestCase):
    def test_documents_cover_required_topics(self) -> None:
        text = CONTRACT.read_text(encoding="utf-8")
        for token in ("python -m fase2.pipeline --config", "run.json", "manifest.json", "etapa_fallida",
                      "modo: simulada", "salidas_obligatorias", "MARKETING_MODELS_DIR", "url_env"):
            self.assertIn(token, text)
        dictionary = DICCIONARIO.read_text(encoding="utf-8")
        for table, columns in HEADERS.items():
            self.assertIn(f"`{table}.csv`", dictionary)
            for column in columns:
                self.assertIn(f"`{column}`", dictionary, f"{table}.{column} falta en el diccionario")
        for table in ("inventario", "abastecimiento", "promocion", "evento_sucursal", "reporte_epidemiologico"):
            self.assertIn(f"`{table}`", dictionary)

    def test_every_rule_has_a_case(self) -> None:
        text = REGLAS.read_text(encoding="utf-8")
        self.assertIn("Evidencia requerida", text)
        rules = set(re.findall(r"\| `(R\d{2})` \|", text))
        for line in text.splitlines():
            if re.match(r"\| `R\d{2}` \|", line):
                self.assertEqual(line.count("|"), 9, line[:20])
        with (MUESTRAS / "casos-limpieza.csv").open(encoding="utf-8", newline="") as handle:
            cases = {row["regla_id"] for row in csv.DictReader(handle)}
        self.assertEqual(len(rules), 25)
        self.assertEqual(rules, cases)

    def test_clean_samples_match_dictionary_and_types(self) -> None:
        for table, columns in HEADERS.items():
            with (MUESTRAS / "limpia" / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
                self.assertEqual(next(csv.reader(handle)), columns, table)
        for row in read_csv("detalle_venta"):
            self.assertGreater(int(row["cantidad"]), 0)
            self.assertTrue(Decimal("0") <= Decimal(row["descuento"]) <= Decimal("100"))
        for row in read_csv("venta"):
            self.assertIsNotNone(datetime.fromisoformat(row["fecha"]).tzinfo)
        for row in read_csv("producto"):
            self.assertIn(row["requiere_receta"], {"true", "false"})

    def test_clean_samples_keep_references_and_totals(self) -> None:
        ventas = {row["venta_id"]: row for row in read_csv("venta")}
        productos = {row["producto_id"] for row in read_csv("producto")}
        sucursales = {row["sucursal_id"] for row in read_csv("sucursal")}
        clientes = {row["cliente_id"] for row in read_csv("cliente")}
        netos: dict[str, Decimal] = {}
        for row in read_csv("detalle_venta"):
            self.assertIn(row["venta_id"], ventas)
            self.assertIn(row["producto_id"], productos)
            neto = int(row["cantidad"]) * Decimal(row["precio_unitario"]) * (1 - Decimal(row["descuento"]) / 100)
            netos[row["venta_id"]] = netos.get(row["venta_id"], Decimal("0")) + neto
        for venta_id, venta in ventas.items():
            self.assertIn(venta["sucursal_id"], sucursales)
            self.assertTrue(venta["cliente_id"] == "" or venta["cliente_id"] in clientes)
            self.assertEqual(netos[venta_id].quantize(Decimal("0.01")), Decimal(venta["total"]))
        self.assertIn("", {venta["cliente_id"] for venta in ventas.values()}, "Debe haber una venta sin cliente")

    def test_quality_report_does_not_double_count(self) -> None:
        report = load_json("reporte_calidad.ejemplo.json")
        for table, counts in report["tablas"].items():
            self.assertEqual(counts["filas_entrada"], counts["conservadas"] + counts["descartadas"] + counts["cuarentena"], table)
            self.assertLessEqual(counts["corregidas"], counts["conservadas"], table)
            self.assertEqual(counts["conservadas"], len(read_csv(table)), table)
        raw = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("Cliente Demo", raw, "El reporte no debe copiar nombres")

    def test_run_and_manifest_are_consistent(self) -> None:
        run = load_json("run.ejemplo.json")
        manifest = load_json("manifest.ejemplo.json")
        self.assertEqual(run["estado"], "completada")
        self.assertIsNone(run["etapa_fallida"])
        self.assertEqual([stage["nombre"] for stage in run["etapas"]], STAGES + ["empaquetar"])
        self.assertLess(STAGES.index("pronostico"), STAGES.index("compras"))
        self.assertEqual(run["run_id"], manifest["run_id"])
        self.assertEqual(run["fecha_corte"], manifest["fecha_corte"])
        self.assertEqual(set(manifest["artefactos"]), {"abandono", "reglas"})
        self.assertEqual(manifest["artefactos"]["abandono"]["modelo"], "abandono/model.onnx")
        self.assertEqual(manifest["artefactos"]["reglas"]["reglas"], "reglas/reglas.json")
        self.assertEqual(set(run["origen"]["postgres"]), {"host", "base", "leido_en", "tablas"})
        self.assertNotIn("@", run["origen"]["postgres"]["host"])

    def test_example_config_has_required_fields_and_no_secrets(self) -> None:
        raw = CONFIG.read_text(encoding="utf-8")
        self.assertIsNone(SECRET.search(raw))
        config = yaml.safe_load(raw)
        for key in ("version", "salida", "fecha_corte", "zona_horaria", "etapas"):
            self.assertIn(key, config)
        self.assertEqual(config["origen"]["postgres"]["url_env"], "FASE2_DATABASE_URL")
        self.assertEqual(list(config["etapas"]), STAGES)
        self.assertEqual(config["etapas"]["compras"]["depende_de"], ["pronostico"])
        self.assertEqual(date.fromisoformat(str(config["fecha_corte"])).isoweekday(), 7, "fecha_corte debe ser domingo")
        limpieza = set(config["etapas"]["limpieza"]["salidas_obligatorias"])
        self.assertTrue({f"datos/{t}.csv" for t in HEADERS} <= limpieza)
        self.assertTrue(config["etapas"]["compras"]["salidas_obligatorias"])
        for name, stage in config["etapas"].items():
            self.assertIn(stage["modo"], {"real", "simulada"}, name)
            self.assertIn("salidas_obligatorias", stage, name)
            self.assertTrue(set(stage["depende_de"]) <= set(STAGES), name)
            if stage["modo"] == "simulada":
                self.assertIn("fixture_dir", stage, name)
            else:
                self.assertIn("comando", stage, name)
        for path in MUESTRAS.rglob("*"):
            if path.is_file():
                self.assertIsNone(SECRET.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
