from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.reproducir_fase2 import build_dashboard, choose_cutoff


class ReproducirFase2Tests(unittest.TestCase):
    def test_cutoff_uses_last_completed_sunday(self):
        self.assertEqual(choose_cutoff(date(2026, 11, 30), date(2026, 12, 24)), date(2026, 11, 29))
        self.assertEqual(choose_cutoff(date(2026, 11, 29), date(2026, 11, 29)), date(2026, 11, 22))
        self.assertEqual(choose_cutoff(date(2026, 11, 26), date(2026, 12, 24)), date(2026, 11, 22))
        self.assertEqual(choose_cutoff(date(2026, 12, 24), date(2026, 12, 24), "2026-12-24"), date(2026, 12, 20))
        with self.assertRaises(ValueError):
            choose_cutoff(date(2026, 11, 30), date(2026, 12, 24), "2026-12-06")

    def test_dashboard_links_and_escapes_data(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "run.json").write_text(json.dumps({"fecha_corte": "2026-11-29", "estado": "<ok>"}))
            (run / "reglas").mkdir()
            (run / "reglas/metrics.json").write_text(json.dumps({"evaluacion_top_5": {"acierto_reglas": 0.5}}))
            (run / "reglas/reporte.html").write_text("<html></html>")
            (run / "paquete/models").mkdir(parents=True)
            (run / "paquete/models/manifest.json").write_text(json.dumps({"es_fixture": True}))
            page = build_dashboard(run).read_text(encoding="utf-8")
            self.assertIn("reglas/reporte.html", page)
            self.assertIn("50.00 %", page)
            self.assertIn("&lt;ok&gt;", page)
            self.assertIn("Demostración con datos ficticios", page)
            self.assertIn("paquete/models/manifest.json", page)
            self.assertNotIn("<ok>", page)


if __name__ == "__main__":
    unittest.main()
