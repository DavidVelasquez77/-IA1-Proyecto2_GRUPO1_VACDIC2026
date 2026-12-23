"""Lectura de pronóstico, catálogo de productos, sucursales y proveedores sin PII (#32)."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from .config import ConfigError, PurchasesConfig


@dataclass(frozen=True)
class PurchaseInputs:
    forecast: pd.DataFrame
    forecast_status: pd.DataFrame
    producto: pd.DataFrame
    sucursal: pd.DataFrame
    abastecimiento: pd.DataFrame
    proveedores_override: pd.DataFrame
    has_sucursal_catalog: bool


def _read_csv_checked(path: Path, label: str) -> pd.DataFrame:
    if not path.is_file():
        raise ConfigError(f"No existe el archivo {label}: {path}")
    return pd.read_csv(path, encoding="utf-8")


def parse_sql_dump_catalog(sql_path: Path) -> dict[str, pd.DataFrame]:
    """Lee tablas COPY de Farmacia necesarias para compras desde un dump SQL."""
    if not sql_path.is_file():
        raise ConfigError(f"No existe el dump SQL de entrada: {sql_path}")
    lines = sql_path.read_text(encoding="utf-8").splitlines()
    needed = {"producto", "laboratorio", "sucursal", "abastecimiento"}
    extracted: dict[str, pd.DataFrame] = {}

    idx = 0
    while idx < len(lines) and len(extracted) < len(needed):
        line = lines[idx]
        matched_tbl: str | None = None
        cols: list[str] = []
        for tbl in needed:
            prefix = f"COPY farmacia.{tbl} ("
            if line.startswith(prefix) and ") FROM stdin;" in line:
                matched_tbl = tbl
                cols_raw = line[len(prefix) : line.index(")")]
                cols = [c.strip() for c in cols_raw.split(",")]
                break
        if matched_tbl is None:
            idx += 1
            continue

        idx += 1
        data_lines: list[str] = []
        while idx < len(lines) and lines[idx] != r"\.":
            data_lines.append(lines[idx])
            idx += 1
        buf = io.StringIO("\n".join(data_lines))
        extracted[matched_tbl] = pd.read_csv(buf, sep="\t", names=cols, na_values=[r"\N"])
        idx += 1

    missing = {"producto", "laboratorio", "sucursal"} - set(extracted)
    if missing:
        raise ConfigError(f"El dump SQL {sql_path} no contiene bloques COPY para: {sorted(missing)}")
    if "abastecimiento" not in extracted:
        extracted["abastecimiento"] = pd.DataFrame(columns=["producto_id", "laboratorio_id"])

    return _attach_laboratorio_names(extracted)


def _attach_laboratorio_names(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    producto = tables["producto"].copy()
    laboratorio = tables.get("laboratorio", pd.DataFrame()).copy()
    abastecimiento = tables.get("abastecimiento", pd.DataFrame()).copy()

    if not laboratorio.empty and {"laboratorio_id", "nombre"}.issubset(laboratorio.columns):
        lab_map = (
            laboratorio.dropna(subset=["laboratorio_id"])
            .assign(laboratorio_id=lambda df: pd.to_numeric(df["laboratorio_id"], errors="coerce"))
            .dropna(subset=["laboratorio_id"])
        )
        lab_names = dict(zip(lab_map["laboratorio_id"].astype(int), lab_map["nombre"].fillna("").astype(str)))
        if "laboratorio" not in producto.columns and "laboratorio_id" in producto.columns:
            producto["laboratorio"] = pd.to_numeric(producto["laboratorio_id"], errors="coerce").map(
                lambda lid: lab_names.get(int(lid), "") if pd.notna(lid) else ""
            )
        if not abastecimiento.empty and "laboratorio" not in abastecimiento.columns and "laboratorio_id" in abastecimiento.columns:
            abastecimiento["laboratorio"] = pd.to_numeric(abastecimiento["laboratorio_id"], errors="coerce").map(
                lambda lid: lab_names.get(int(lid), "") if pd.notna(lid) else ""
            )

    return {
        "producto": producto,
        "sucursal": tables.get("sucursal", pd.DataFrame()).copy(),
        "abastecimiento": abastecimiento,
    }


def _read_catalog_from_csv(csv_dir: Path) -> tuple[dict[str, pd.DataFrame], bool]:
    if not csv_dir.is_dir():
        raise ConfigError(f"No existe la carpeta de CSV limpios: {csv_dir}")
    producto = _read_csv_checked(csv_dir / "producto.csv", "producto.csv")
    sucursal_path = csv_dir / "sucursal.csv"
    has_sucursal = sucursal_path.is_file()
    sucursal = pd.read_csv(sucursal_path, encoding="utf-8") if has_sucursal else pd.DataFrame()
    lab_path = csv_dir / "laboratorio.csv"
    laboratorio = pd.read_csv(lab_path, encoding="utf-8") if lab_path.is_file() else pd.DataFrame()
    abast_path = csv_dir / "abastecimiento.csv"
    abastecimiento = pd.read_csv(abast_path, encoding="utf-8") if abast_path.is_file() else pd.DataFrame()
    attached = _attach_laboratorio_names(
        {
            "producto": producto,
            "laboratorio": laboratorio,
            "sucursal": sucursal,
            "abastecimiento": abastecimiento,
        }
    )
    return attached, has_sucursal


def _read_catalog_from_postgres(config: PurchasesConfig) -> tuple[dict[str, pd.DataFrame], bool]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise ConfigError("Falta psycopg para leer PostgreSQL (instala requirements-fase2.txt).") from exc

    schema = f'"{config.schema}"'
    try:
        with psycopg.connect(config.database_url(), row_factory=dict_row, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")

                def fetch(sql: str) -> pd.DataFrame:
                    cur.execute(sql)
                    return pd.DataFrame(cur.fetchall())

                cur.execute(
                    "SELECT table_name FROM information_schema.views "
                    "WHERE table_schema = %s AND table_name = 'vw_catalogo_farmaceutico'",
                    (config.schema,),
                )
                has_view = bool(cur.fetchall())
                if has_view:
                    producto = fetch(
                        f"SELECT producto_id, nombre, presentacion, laboratorio "
                        f"FROM {schema}.vw_catalogo_farmaceutico ORDER BY producto_id"
                    )
                else:
                    producto = fetch(
                        f"SELECT p.producto_id, p.nombre, p.presentacion, l.nombre AS laboratorio "
                        f"FROM {schema}.producto p LEFT JOIN {schema}.laboratorio l ON l.laboratorio_id = p.laboratorio_id "
                        f"ORDER BY p.producto_id"
                    )
                sucursal = fetch(f"SELECT sucursal_id, nombre, region, estado FROM {schema}.sucursal ORDER BY sucursal_id")
                abastecimiento = fetch(
                    f"SELECT a.producto_id, a.laboratorio_id, l.nombre AS laboratorio "
                    f"FROM {schema}.abastecimiento a LEFT JOIN {schema}.laboratorio l ON l.laboratorio_id = a.laboratorio_id"
                )
                return {"producto": producto, "sucursal": sucursal, "abastecimiento": abastecimiento}, True
    except Exception as exc:  # noqa: BLE001 - nunca filtrar DSN
        raise RuntimeError(
            f"No se pudo leer el esquema '{config.schema}' en PostgreSQL ({type(exc).__name__})."
        ) from None


def read_purchase_inputs(config: PurchasesConfig) -> PurchaseInputs:
    """Carga pronóstico de compras y catálogos según el origen configurado."""
    forecast = _read_csv_checked(config.pronostico_csv, "pronóstico de compras")
    if config.compras_estado_csv is not None and config.compras_estado_csv.is_file():
        forecast_status = pd.read_csv(config.compras_estado_csv, encoding="utf-8")
    else:
        forecast_status = pd.DataFrame()

    if config.proveedores_csv is not None:
        proveedores_override = _read_csv_checked(config.proveedores_csv, "proveedores")
    else:
        proveedores_override = pd.DataFrame()

    if config.source_mode == "csv":
        assert config.csv_dir is not None
        catalog, has_sucursal = _read_catalog_from_csv(config.csv_dir)
    elif config.source_mode == "sql_dump":
        assert config.sql_dump is not None
        catalog = parse_sql_dump_catalog(config.sql_dump)
        has_sucursal = True
    else:
        catalog, has_sucursal = _read_catalog_from_postgres(config)

    return PurchaseInputs(
        forecast=forecast,
        forecast_status=forecast_status,
        producto=catalog["producto"],
        sucursal=catalog["sucursal"],
        abastecimiento=catalog["abastecimiento"],
        proveedores_override=proveedores_override,
        has_sucursal_catalog=has_sucursal,
    )
