"""Ejecuta la Fase 2 sobre Farmacia y abre un panel local de resultados."""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta
import getpass
import html
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote
import webbrowser
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "fase2/config.integrado.example.yaml"


def connection_url() -> str:
    existing = os.environ.get("FASE2_DATABASE_URL")
    if existing:
        return existing
    if "ROBOTIN_PG_HOST" in os.environ:
        host = os.environ.pop("ROBOTIN_PG_HOST").strip()
        port = os.environ.pop("ROBOTIN_PG_PORT", "").strip() or "5433"
        database = os.environ.pop("ROBOTIN_PG_DATABASE", "").strip() or "farmacia"
        user = os.environ.pop("ROBOTIN_PG_USER", "").strip() or "robotin_gerente"
        password = os.environ.pop("ROBOTIN_PG_PASSWORD", "")
        if not host or not password or not port.isdigit():
            raise ValueError("Host, puerto y contraseña son obligatorios.")
        return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"
    if not sys.stdin.isatty():
        raise ValueError("Define FASE2_DATABASE_URL antes de ejecutar sin terminal interactiva.")
    print("Conexión de lectura a Farmacia. Los datos se usan solo en esta ejecución.")
    host = input("Host de PostgreSQL: ").strip()
    port = input("Puerto [5433]: ").strip() or "5433"
    database = input("Base [farmacia]: ").strip() or "farmacia"
    user = input("Usuario de lectura [robotin_gerente]: ").strip() or "robotin_gerente"
    password = getpass.getpass("Contraseña PostgreSQL: ")
    if not host or not password or not port.isdigit():
        raise ValueError("Host, puerto y contraseña son obligatorios.")
    return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(database, safe='')}"


def observed_dates(url: str, schema: str, timezone: str) -> tuple[date, date]:
    import psycopg
    from psycopg import sql

    try:
        with psycopg.connect(url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SELECT set_config('TimeZone', %s, true)", (timezone,))
                cur.execute(sql.SQL("SELECT min(fecha::date), max(fecha::date) FROM {}.{}").format(
                    sql.Identifier(schema), sql.Identifier("vw_ventas_resumen"),
                ))
                first, last = cur.fetchone()
    except psycopg.Error as exc:
        raise ValueError(f"No se pudieron leer las fechas de Farmacia ({type(exc).__name__}). Revisa conexión y permisos.") from None
    if first is None or last is None:
        raise ValueError("La vista de ventas no contiene fechas para ejecutar el pipeline.")
    return first, last


def choose_cutoff(last: date, today: date, requested: str | None = None) -> date:
    if requested:
        requested_date = date.fromisoformat(requested)
        if requested_date > min(last, today):
            raise ValueError(f"La fecha solicitada supera los datos disponibles ({last}) o la fecha actual.")
        # El contrato semanal exige domingos. Una fecha intermedia usa el domingo anterior.
        return requested_date - timedelta(days=(requested_date.weekday() + 1) % 7)
    # Un domingo en curso todavía puede estar incompleto.
    last_complete_day = min(last, today - timedelta(days=1))
    return last_complete_day - timedelta(days=(last_complete_day.weekday() + 1) % 7)


def build_dashboard(run: Path) -> Path:
    sections = [
        ("Limpieza", "limpieza"),
        ("Quiebres y pronóstico", "pronostico"),
        ("Compras", "compras"),
        ("Reglas de asociación", "reglas"),
        ("Abandono", "abandono"),
        ("Paquete para Marketing", "paquete"),
    ]
    def link(path: Path) -> str:
        return quote(path.relative_to(run).as_posix(), safe="/")

    def read_json(relative: str) -> dict:
        path = run / relative
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    state = read_json("run.json")
    forecast = read_json("pronostico/run_pronostico.json")
    rules = read_json("reglas/metrics.json").get("evaluacion_top_5", {})
    churn = read_json("abandono/metrics.json")
    manifest = read_json("paquete/models/manifest.json")
    purchase_file = run / "pronostico/compras_estado.csv"
    purchase_counts: dict[str, int] = {}
    if purchase_file.is_file():
        with purchase_file.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                status = row.get("estado", "sin_estado")
                purchase_counts[status] = purchase_counts.get(status, 0) + 1
    def percent(value: object) -> str:
        return f"{float(value) * 100:.2f} %" if isinstance(value, (int, float)) else "Sin dato"

    summary = [
        ("Modelo de pronóstico", forecast.get("modelo_elegido", "Sin dato")),
        ("Compras por estado", ", ".join(f"{k}: {v}" for k, v in purchase_counts.items()) or "Sin dato"),
        ("Acierto reglas · top 5", percent(rules.get("acierto_reglas"))),
        ("Acierto más vendidos", percent(rules.get("acierto_baseline_mas_vendidos"))),
        ("Clasificador de abandono", churn.get("clasificador", "Sin dato")),
        ("F1 de abandono", churn.get("metricas", {}).get("f1", "Sin dato")),
    ]
    summary_html = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(str(v))}</td></tr>" for k, v in summary)
    blocks = []
    for title, folder in sections:
        directory = run / folder
        if not directory.is_dir():
            continue
        files = sorted(p for p in directory.rglob("*") if p.is_file()
                       and p.suffix.lower() in {".html", ".png", ".csv", ".json", ".md"})
        reports = [p for p in files if p.suffix.lower() == ".html" and "paquete" not in folder]
        images = [p for p in files if p.suffix.lower() == ".png" and "paquete" not in folder]
        others = [p for p in files if p not in reports and p not in images and "paquete" not in folder]
        def item(p: Path) -> str:
            return f'<li><a href="{link(p)}">{html.escape(p.relative_to(directory).as_posix())}</a></li>'
        pictures = "".join(
            f'<figure><a href="{link(p)}"><img src="{link(p)}" alt="{html.escape(p.stem)}"></a>'
            f'<figcaption>{html.escape(p.name)}</figcaption></figure>' for p in images
        )
        detail = f"<details><summary>Datos y métricas</summary><ul>{''.join(map(item, others))}</ul></details>" if others else ""
        if folder == "paquete":
            manifest_path = directory / "models/manifest.json"
            detail = "<p>Artefactos para Marketing en <code>paquete/models/</code>.</p>"
            if manifest_path.is_file():
                detail += f'<p><a href="{link(manifest_path)}">Manifiesto del paquete</a></p>'
        blocks.append(f"<section><h2>{html.escape(title)}</h2><ul>{''.join(map(item, reports))}</ul>{pictures}{detail}</section>")
    document = """<!doctype html><html lang="es"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Robotín · Fase 2</title><style>
body{font:16px system-ui,sans-serif;background:#eef8f8;color:#17383e;max-width:1100px;margin:auto;padding:24px}
section,header{background:white;border:1px solid #b6d9db;border-radius:12px;padding:18px;margin:14px 0}
a{color:#006b76}img{max-width:100%;height:auto}figure{margin:12px 0}summary{cursor:pointer}
table{border-collapse:collapse;width:100%}th,td{text-align:left;border-bottom:1px solid #d6e8e9;padding:8px}
code{overflow-wrap:anywhere}</style><body>"""
    document += (f"<header><h1>Fase 2 · Resultados</h1><p>Corrida <code>{html.escape(run.name)}</code></p>"
                 f"<p>Corte {html.escape(str(state.get('fecha_corte', 'Sin dato')))} · "
                 f"Estado {html.escape(str(state.get('estado', 'Sin dato')))}</p>"
                 f'<p><a href="{link(run / "run.json")}">Detalle de la corrida</a></p></header>')
    if manifest.get("es_fixture"):
        document += "<section><strong>Demostración con datos ficticios. El paquete es solo de prueba.</strong></section>"
    document += f"<section><h2>Resumen</h2><table>{summary_html}</table></section>"
    document += "".join(blocks) + "</body></html>\n"
    target = run / "index.html"
    target.write_text(document, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--fecha-corte", help="Fecha YYYY-MM-DD; se usa el último domingo en esa fecha o antes.")
    parser.add_argument("--sin-abrir", action="store_true", help="Genera el panel sin abrir el navegador.")
    args = parser.parse_args(argv)
    try:
        config = yaml.safe_load(args.config.read_text(encoding="utf-8"))
        timezone = config["zona_horaria"]
        schema = config["origen"]["postgres"]["esquema"]
        url = connection_url()
        first, last = observed_dates(url, schema, timezone)
        today = datetime.now(ZoneInfo(timezone)).date()
        cutoff = choose_cutoff(last, today, args.fecha_corte)
        if cutoff < first:
            raise ValueError("No hay una semana completa anterior al corte con ventas disponibles.")
        config["fecha_corte"] = cutoff.isoformat()
        config["origen"]["cobertura"].update(inicio=first.isoformat(), fin=last.isoformat())
        prefix = "demo-corte-" if config.get("es_fixture") is True else "reproducir-"
        run_id = prefix + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        output = ROOT / "salidas/fase2"
        config["salida"]["directorio"] = str(output)
        configs = ROOT / "salidas/configs-fase2"
        configs.mkdir(parents=True, exist_ok=True)
        effective = configs / f"{run_id}.yaml"
        effective.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
        env = {**os.environ, "FASE2_DATABASE_URL": url, "PYTHONIOENCODING": "utf-8"}
        print(f"Ventas observadas: {first} a {last}. Corte seleccionado: {cutoff}.", flush=True)
        if args.fecha_corte and args.fecha_corte != cutoff.isoformat():
            print(f"Fecha solicitada {args.fecha_corte}. Corte semanal efectivo {cutoff}.", flush=True)
        print("La fecha observada no certifica cobertura completa de ventas o inventario.", flush=True)
        result = subprocess.run([
            sys.executable, "-m", "fase2.pipeline", "--config", str(effective), "--run-id", run_id,
        ], cwd=ROOT, env=env, check=False)
        if result.returncode:
            print(f"Corrida fallida. Revisa {output / run_id / 'logs'}.", file=sys.stderr)
            return result.returncode
        dashboard = build_dashboard(output / run_id)
        print(f"Panel generado: {dashboard}", flush=True)
        if not args.sin_abrir:
            try:
                opened = webbrowser.open(dashboard.as_uri())
            except webbrowser.Error:
                opened = False
            if not opened:
                print("Abre el archivo del panel en tu navegador.")
        return 0
    except (ValueError, KeyError, OSError, ImportError, yaml.YAMLError) as exc:
        print(f"[reproducir fase 2] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
