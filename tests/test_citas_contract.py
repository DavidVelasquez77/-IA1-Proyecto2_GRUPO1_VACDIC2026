"""Checks for the Citas MCP contract (#3) and its fixtures."""

import json
import re
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
CITAS_MD = ROOT / "contracts" / "citas.md"
ROLES_PATH = ROOT / "contracts" / "roles.yaml"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "citas"

TOOLS = {
    "listar_servicios", "consultar_disponibilidad", "agendar_cita", "mis_citas",
    "cancelar_cita", "agenda_sucursal", "registrar_asistencia",
}
RESOURCES = {"citas://servicios", "citas://politica-cancelacion", "citas://agenda/{sucursal}/{fecha}"}
PROMPTS = {"agendar_guiado", "resumen_agenda"}
WRITE_TOOLS = {"agendar_cita", "cancelar_cita", "registrar_asistencia"}
ERROR_CODES = {
    "FORBIDDEN_ROLE", "FORBIDDEN_SCOPE", "VALIDATION_ERROR", "SERVICIO_NO_ENCONTRADO",
    "SUCURSAL_NO_ENCONTRADA", "FUERA_DE_HORARIO", "HORARIO_NO_DISPONIBLE", "CITA_NO_ENCONTRADA",
    "ESTADO_INVALIDO", "PLAZO_CANCELACION_VENCIDO", "CALENDAR_UNAVAILABLE", "DB_UNAVAILABLE",
}
DURATIONS = {"toma_presion": 15, "consulta_nutricion": 30}
REQUIRED_CLAIMS = {"cliente": "cliente_id", "farmaceutico": "sucursal_id"}
SECRET_PATTERNS = (
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"group\.calendar\.google\.com"),
    re.compile(r"ya29\.[A-Za-z0-9_-]+"),
    re.compile(r"GOCSPX-[A-Za-z0-9_-]+"),
)
ISO_WITH_OFFSET = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}-06:00$")


def load_fixtures() -> dict[str, dict]:
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(FIXTURES_DIR.glob("*.json"))
    }


def interval(result: dict) -> tuple[datetime, datetime]:
    return datetime.fromisoformat(result["inicio"]), datetime.fromisoformat(result["fin"])


class CitasContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = CITAS_MD.read_text(encoding="utf-8")
        cls.roles = yaml.safe_load(ROLES_PATH.read_text(encoding="utf-8"))
        cls.fixtures = load_fixtures()

    def test_contract_documents_every_capability(self) -> None:
        for name in TOOLS | RESOURCES | PROMPTS:
            self.assertIn(f"`{name}", self.text, f"contracts/citas.md debe documentar {name}")
        for token in ("8005", "5434", "CITAS_MCP_URL", "America/Guatemala", "[inicio, fin)",
                      "freebusy", "btree_gist", "robotin_citas", "plazo_cancelacion_horas",
                      "CLIENTE_ID_IGNORADO", "sequenceDiagram", "reconciliacion_calendar"):
            self.assertIn(token, self.text, f"contracts/citas.md debe mencionar {token}")
        for code in ERROR_CODES:
            self.assertIn(f"`{code}`", self.text, f"Falta el código de error {code}")

    def test_contract_matches_roles_yaml(self) -> None:
        self.assertEqual(set(self.roles["tool_catalog"]["citas"]), TOOLS)
        self.assertEqual(set(self.roles["resource_catalog"]["citas"]), RESOURCES)
        self.assertEqual(set(self.roles["prompt_catalog"]["citas"]), PROMPTS)
        writes = {a["tool"] for a in self.roles["write_actions"] if a["card"] == "citas"}
        self.assertEqual(writes, WRITE_TOOLS)

    def test_fixtures_are_well_formed(self) -> None:
        self.assertGreaterEqual(len(self.fixtures), 15)
        for name, fixture in self.fixtures.items():
            with self.subTest(fixture=name):
                self.assertIs(fixture.get("fixture_only"), True)
                self.assertEqual(fixture.get("card"), "citas")
                role = fixture["role"]
                claims = fixture["jwt_claims"]
                self.assertEqual(claims["rol"], role)
                if role in REQUIRED_CLAIMS:
                    self.assertIn(REQUIRED_CLAIMS[role], claims)
                operation = fixture["operation"]
                self.assertIn(operation["name"], TOOLS)
                allowed = set(self.roles["roles"][role]["cards"]["citas"]["tools"])
                if fixture["scenario"] == "permission_denied":
                    self.assertNotIn(operation["name"], allowed)
                    self.assertEqual(fixture["expected"]["outcome"], "denied")
                else:
                    self.assertIn(operation["name"], allowed)
                if fixture["scenario"] == "success":
                    self.assertIn("result", fixture["sample"])
                else:
                    expected = fixture["expected"]
                    self.assertEqual(expected["estado"], "error")
                    self.assertIn(expected["error_code"], ERROR_CODES)
                    self.assertIs(expected["data_returned"], False)
                    self.assertIs(expected["datos_modificados"], False)

    def test_fixtures_contain_no_secrets_or_real_contacts(self) -> None:
        for path in FIXTURES_DIR.glob("*.json"):
            raw = path.read_text(encoding="utf-8")
            for pattern in SECRET_PATTERNS:
                self.assertIsNone(pattern.search(raw), f"{path.name} contiene un dato sensible")

    def test_dates_use_guatemala_offset_and_service_duration(self) -> None:
        for name, fixture in self.fixtures.items():
            args = fixture["operation"].get("arguments", {})
            if "inicio" in args:
                self.assertRegex(args["inicio"], ISO_WITH_OFFSET, name)
            result = fixture.get("sample", {}).get("result", {})
            if "inicio" in result and "servicio_id" in result:
                start, end = interval(result)
                self.assertEqual(end - start, timedelta(minutes=DURATIONS[result["servicio_id"]]), name)

    def test_adjacent_and_overlapping_examples(self) -> None:
        base = self.fixtures["agendar.valido"]["sample"]["result"]
        neighbor = self.fixtures["agendar.vecina-admitida"]["sample"]["result"]
        overlap_args = self.fixtures["agendar.traslape"]["operation"]["arguments"]
        base_start, base_end = interval(base)
        neighbor_start, _ = interval(neighbor)
        self.assertEqual(base["sucursal_id"], neighbor["sucursal_id"])
        self.assertEqual(neighbor_start, base_end, "La cita vecina debe empezar cuando termina la base")
        overlap_start = datetime.fromisoformat(overlap_args["inicio"])
        overlap_end = overlap_start + timedelta(minutes=DURATIONS[overlap_args["servicio"]])
        self.assertTrue(overlap_start < base_end and base_start < overlap_end)
        self.assertEqual(self.fixtures["agendar.traslape"]["expected"]["error_code"], "HORARIO_NO_DISPONIBLE")

    def test_client_identity_comes_from_jwt(self) -> None:
        fixture = self.fixtures["agendar.cliente-id-ajeno"]
        self.assertNotEqual(fixture["operation"]["arguments"]["cliente_id"], fixture["jwt_claims"]["cliente_id"])
        result = fixture["sample"]["result"]
        self.assertEqual(result["cliente_id"], fixture["jwt_claims"]["cliente_id"])
        self.assertEqual(result["aviso"], "CLIENTE_ID_IGNORADO")

    def test_cancellation_deadline_uses_service_plazo(self) -> None:
        base = self.fixtures["agendar.valido"]["sample"]["result"]
        plazo = timedelta(hours=2)  # toma_presion en listar-servicios.valido
        start, _ = interval(base)
        late = datetime.fromisoformat(self.fixtures["cancelar.fuera-de-plazo"]["ahora"])
        on_time = datetime.fromisoformat(self.fixtures["cancelar.valido"]["ahora"])
        self.assertGreater(late, start - plazo)
        self.assertLessEqual(on_time, start - plazo)

    def test_pharmacist_scope_examples_use_another_branch(self) -> None:
        for name in ("agendar.farmaceutico-otra-sucursal", "agenda-sucursal.farmaceutico-otra-sucursal"):
            fixture = self.fixtures[name]
            self.assertNotEqual(str(fixture["jwt_claims"]["sucursal_id"]), fixture["operation"]["arguments"]["sucursal"])
            self.assertEqual(fixture["expected"]["error_code"], "FORBIDDEN_SCOPE")


if __name__ == "__main__":
    unittest.main()
