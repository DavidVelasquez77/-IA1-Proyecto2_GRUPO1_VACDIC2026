"""Prueba el corte del 24 de diciembre en PostgreSQL efímero con datos ficticios."""

import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import uuid

import yaml

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, capture_output=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sin-abrir", action="store_true", help="Genera el panel sin abrir el navegador.")
    args = parser.parse_args()
    name = "robotin-qa-diciembre-" + uuid.uuid4().hex[:12]
    password = secrets.token_hex(24)
    env = {**os.environ, "POSTGRES_PASSWORD": password, "POSTGRES_DB": "farmacia"}
    container = None
    try:
        container = docker(
            "run", "--rm", "--pull=never", "-d", "--name", name,
            "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_DB",
            "-p", "127.0.0.1::5432", "postgres:16", env=env,
        ).stdout.decode().strip()
        for _ in range(60):
            ready = subprocess.run(
                ["docker", "exec", container, "pg_isready", "-U", "postgres", "-d", "farmacia"],
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("PostgreSQL temporal no inició.")
        role_passwords = {key: secrets.token_hex(24) for key in ("cliente", "farmaceutico", "gerente", "auth")}
        for path in (
            "db/farmacia/paquete/01_esquema.sql",
            "db/farmacia/paquete/02_datos_ejemplo.sql",
            "db/roles.sql",
            "tests/fixtures/fase2/extension_diciembre_demo.sql",
        ):
            args = ["exec", "-i", container, "psql", "-U", "postgres", "-d", "farmacia",
                    "-v", "ON_ERROR_STOP=1"]
            if path == "db/roles.sql":
                for role, key in (("cliente", "cliente"), ("farmaceutico", "farmaceutico"),
                                  ("gerente", "gerente"), ("auth", "auth")):
                    args.extend(["-v", f"{role}_password={role_passwords[key]}"])
            docker(*args, input=(ROOT / path).read_bytes())
        port = docker("port", container, "5432/tcp").stdout.decode().strip().rsplit(":", 1)[1]
        url = f"postgresql://robotin_gerente:{role_passwords['gerente']}@127.0.0.1:{port}/farmacia"
        child_env = {**os.environ, "FASE2_DATABASE_URL": url, "PYTHONIOENCODING": "utf-8"}
        config = yaml.safe_load((ROOT / "fase2/config.integrado.example.yaml").read_text(encoding="utf-8"))
        config["es_fixture"] = True
        config["origen"]["cobertura"]["inventario_disponibilidad_verificada"] = True
        with tempfile.TemporaryDirectory(prefix="robotin-demo-corte-") as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
            print("Prueba aislada con ventas e inventario ficticios de diciembre.", flush=True)
            return subprocess.run([
                sys.executable, "scripts/reproducir_fase2.py", "--config", str(path),
                "--fecha-corte", "2026-12-24",
            ] + (["--sin-abrir"] if args.sin_abrir else []), cwd=ROOT, env=child_env, check=False).returncode
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"No se pudo completar la prueba aislada ({type(exc).__name__}).", file=sys.stderr)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(exc.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
        return 2
    finally:
        if container:
            subprocess.run(["docker", "stop", container], capture_output=True, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
