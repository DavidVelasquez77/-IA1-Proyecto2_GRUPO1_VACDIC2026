import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "scripts" / "validate_contracts.py"
SERVERS = ROOT / "contracts" / "servers.yaml"
ROLES = ROOT / "contracts" / "roles.yaml"


class ContractValidatorTests(unittest.TestCase):
    def run_validator(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(VALIDATOR), *args],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

    def test_example_contracts_are_valid(self) -> None:
        result = self.run_validator()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_endpoint_is_rejected(self) -> None:
        valid_text = SERVERS.read_text(encoding="utf-8")
        invalid_text = valid_text.replace("  citas:\n", "  # endpoint citas omitido en esta prueba\n", 1)
        self.assertNotEqual(valid_text, invalid_text)
        with tempfile.TemporaryDirectory() as temporary_directory:
            invalid_servers = Path(temporary_directory) / "servers.yaml"
            invalid_servers.write_text(invalid_text, encoding="utf-8")
            result = self.run_validator("--servers", str(invalid_servers))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Faltan endpoints MCP: citas", result.stdout)

    def test_manager_cannot_agendar_cita(self) -> None:
        roles = yaml.safe_load(ROLES.read_text(encoding="utf-8"))
        roles["roles"]["gerente"]["cards"]["citas"]["tools"].append("agendar_cita")
        with tempfile.TemporaryDirectory() as temporary_directory:
            invalid_roles = Path(temporary_directory) / "roles.yaml"
            invalid_roles.write_text(yaml.safe_dump(roles, allow_unicode=True, sort_keys=False), encoding="utf-8")
            result = self.run_validator("--roles", str(invalid_roles))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Permiso no permitido: gerente -> citas.agendar_cita (tools)", result.stdout)


if __name__ == "__main__":
    unittest.main()
