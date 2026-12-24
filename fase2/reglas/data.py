"""Extracción sin PII, limpieza transaccional de canastas y corte temporal estricto (#18)."""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from .config import ConfigError, RulesConfig

PRODUCT_COLUMNS = (
    "producto_id",
    "nombre",
    "principio_activo",
    "presentacion",
    "categoria",
    "precio_venta",
    "costo",
    "requiere_receta",
)


@dataclass
class PreparedBaskets:
    catalog: pd.DataFrame
    train_baskets: list[tuple[int, frozenset[int]]]
    train_lines: pd.DataFrame
    test_baskets: list[tuple[int, list[int]]]
    test_un_item_count: int
    audit: dict[str, int]
    min_observed_date: date | None
    max_observed_date: date | None
    basket_dates: dict[int, date]


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    return text in {"t", "true", "1", "si", "sí", "yes"}


def parse_sql_dump_tables(sql_path: Path) -> dict[str, pd.DataFrame]:
    """Lee bloques COPY ... FROM stdin de un dump oficial de Farmacia sin depender de PostgreSQL."""
    if not sql_path.is_file():
        raise ConfigError(f"No existe el archivo SQL de entrada: {sql_path}")
    lines = sql_path.read_text(encoding="utf-8").splitlines()
    needed = {"producto", "venta", "detalle_venta"}
    extracted: dict[str, pd.DataFrame] = {}

    idx = 0
    while idx < len(lines) and len(extracted) < len(needed):
        line = lines[idx]
        matched_tbl: str | None = None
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

    missing = needed - set(extracted)
    if missing:
        raise ConfigError(f"El dump SQL {sql_path} no contiene bloques COPY para: {sorted(missing)}")
    return extracted


def read_tables(config: RulesConfig) -> dict[str, pd.DataFrame]:
    """Carga venta, detalle_venta y producto desde CSV, dump SQL o PostgreSQL READ ONLY."""
    if config.source_mode == "csv":
        if config.csv_dir is None or not config.csv_dir.is_dir():
            raise ConfigError(f"No existe la carpeta de CSV limpios: {config.csv_dir}")
        required = ("venta.csv", "detalle_venta.csv", "producto.csv")
        for filename in required:
            if not (config.csv_dir / filename).is_file():
                raise ConfigError(f"Falta el archivo requerido {filename} en {config.csv_dir}")
        return {
            "venta": pd.read_csv(config.csv_dir / "venta.csv"),
            "detalle_venta": pd.read_csv(config.csv_dir / "detalle_venta.csv"),
            "producto": pd.read_csv(config.csv_dir / "producto.csv"),
        }

    if config.source_mode == "sql_dump":
        if config.sql_dump is None:
            raise ConfigError("No se definió sql_dump para modo sql_dump.")
        return parse_sql_dump_tables(config.sql_dump)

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
                    rows = cur.fetchall()
                    return pd.DataFrame(rows)

                required_views = {"vw_ventas_resumen", "vw_detalle_ventas", "vw_catalogo_farmaceutico"}
                cur.execute(
                    "SELECT table_name FROM information_schema.views "
                    "WHERE table_schema = %s AND table_name = ANY(%s)",
                    (config.schema, list(required_views)),
                )
                available_views = {row["table_name"] for row in cur.fetchall()}

                if required_views.issubset(available_views):
                    venta_df = fetch(f"SELECT venta_id, fecha, sucursal_id, cliente_id, total FROM {schema}.vw_ventas_resumen ORDER BY venta_id")
                    detalle_df = fetch(f"SELECT detalle_id, venta_id, producto_id, cantidad, precio_unitario, descuento FROM {schema}.vw_detalle_ventas ORDER BY detalle_id")
                    cur.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = %s AND table_name = 'vw_catalogo_farmaceutico'",
                        (config.schema,),
                    )
                    view_cols = {row["column_name"] for row in cur.fetchall()}
                    if "costo" in view_cols:
                        producto_df = fetch(
                            f"SELECT producto_id, nombre, principio_activo, presentacion, categoria, precio_venta, costo, requiere_receta "
                            f"FROM {schema}.vw_catalogo_farmaceutico ORDER BY producto_id"
                        )
                    else:
                        producto_df = fetch(
                            f"SELECT producto_id, nombre, principio_activo, presentacion, categoria, precio_venta, requiere_receta "
                            f"FROM {schema}.vw_catalogo_farmaceutico ORDER BY producto_id"
                        )
                        cur.execute(
                            "SELECT c.table_name "
                            "FROM information_schema.views v "
                            "JOIN information_schema.columns c "
                            "  ON c.table_schema = v.table_schema AND c.table_name = v.table_name "
                            "WHERE v.table_schema = %s "
                            "  AND has_table_privilege(quote_ident(v.table_schema) || '.' || quote_ident(v.table_name), 'SELECT') "
                            "GROUP BY c.table_name "
                            "HAVING COUNT(DISTINCT c.column_name) FILTER (WHERE c.column_name IN ('producto_id', 'costo')) = 2 "
                            "ORDER BY "
                            "  CASE c.table_name "
                            "    WHEN 'vw_producto_costo' THEN 0 "
                            "    WHEN 'vw_costos_producto' THEN 1 "
                            "    WHEN 'vw_producto_costos' THEN 2 "
                            "    WHEN 'vw_catalogo_costos' THEN 3 "
                            "    WHEN 'vw_costo_producto' THEN 4 "
                            "    WHEN 'vw_catalogo_gerente' THEN 5 "
                            "    ELSE 10 "
                            "  END, "
                            "  COUNT(*) ASC, "
                            "  c.table_name ASC",
                            (config.schema,),
                        )
                        cost_views = [row["table_name"] for row in cur.fetchall()]
                        if cost_views and not producto_df.empty:
                            cost_view = cost_views[0].replace('"', '""')
                            cost_df = fetch(
                                f'SELECT producto_id, costo FROM {schema}."{cost_view}" ORDER BY producto_id'
                            )
                            if not cost_df.empty and {"producto_id", "costo"}.issubset(cost_df.columns):
                                cost_clean = cost_df[["producto_id", "costo"]].copy()
                                cost_clean["producto_id"] = pd.to_numeric(cost_clean["producto_id"], errors="coerce")
                                cost_clean = cost_clean.dropna(subset=["producto_id"]).drop_duplicates("producto_id")
                                cost_clean["producto_id"] = cost_clean["producto_id"].astype(int)
                                producto_df["producto_id"] = pd.to_numeric(producto_df["producto_id"], errors="coerce")
                                producto_df = producto_df.merge(cost_clean, on="producto_id", how="left")
                            else:
                                producto_df["costo"] = float("nan")
                        else:
                            producto_df["costo"] = float("nan")
                else:
                    venta_df = fetch(f"SELECT venta_id, fecha, sucursal_id, cliente_id, total FROM {schema}.venta ORDER BY venta_id")
                    detalle_df = fetch(f"SELECT detalle_id, venta_id, producto_id, cantidad, precio_unitario, descuento FROM {schema}.detalle_venta ORDER BY detalle_id")
                    producto_df = fetch(
                        f"SELECT producto_id, nombre, principio_activo, presentacion, categoria, precio_venta, costo, requiere_receta "
                        f"FROM {schema}.producto ORDER BY producto_id"
                    )
                return {"venta": venta_df, "detalle_venta": detalle_df, "producto": producto_df}
    except Exception as exc:  # noqa: BLE001 - nunca filtrar DSN
        raise RuntimeError(f"No se pudo leer el esquema '{config.schema}' en PostgreSQL ({type(exc).__name__}).") from None


def _to_local_date(value: Any, tz: ZoneInfo) -> date | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=tz)
        return dt.astimezone(tz).date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        ts = pd.Timestamp(text)
    except Exception:
        return None
    if pd.isna(ts):
        return None
    dt_obj = ts.to_pydatetime()
    if dt_obj.tzinfo is None:
        return dt_obj.date()
    return dt_obj.astimezone(tz).date()


def prepare_baskets(tables: dict[str, pd.DataFrame], config: RulesConfig) -> PreparedBaskets:
    """Construye canastas a granularidad producto_id aplicando #14 sin fuga temporal."""
    tz = ZoneInfo(config.timezone)

    producto = tables["producto"].copy()
    venta = tables["venta"].copy()
    detalle = tables["detalle_venta"].copy()

    if producto.empty:
        raise ValueError("La tabla producto está vacía.")

    producto["producto_id"] = pd.to_numeric(producto["producto_id"], errors="coerce")
    producto = producto.loc[producto["producto_id"].notna()].copy()
    producto["producto_id"] = producto["producto_id"].astype(int)
    if "requiere_receta" in producto.columns:
        producto["requiere_receta"] = producto["requiere_receta"].map(_parse_bool)
    else:
        producto["requiere_receta"] = False
    if "precio_venta" in producto.columns:
        producto["precio_venta"] = pd.to_numeric(producto["precio_venta"], errors="coerce")
    else:
        producto["precio_venta"] = float("nan")
    if "costo" in producto.columns:
        producto["costo"] = pd.to_numeric(producto["costo"], errors="coerce")
    else:
        producto["costo"] = float("nan")
    for col in ("nombre", "principio_activo", "presentacion", "categoria"):
        if col not in producto.columns:
            producto[col] = ""
        else:
            producto[col] = producto[col].fillna("").astype(str)
    producto = producto.drop_duplicates("producto_id").sort_values("producto_id").reset_index(drop=True)
    valid_product_ids = set(producto["producto_id"].tolist())

    ventas_totales_leidas = int(len(venta))
    registros_invalidos_excluidos = 0
    lineas_invalidas_excluidas = 0
    canastas_vacias_excluidas = 0

    if not venta.empty:
        venta["venta_id_num"] = pd.to_numeric(venta["venta_id"], errors="coerce")
        venta["fecha_dt"] = venta["fecha"].map(lambda v: _to_local_date(v, tz))
        invalid_sales_mask = venta["venta_id_num"].isna() | venta["fecha_dt"].isna()
        registros_invalidos_excluidos += int(invalid_sales_mask.sum())
        venta_valid = venta.loc[~invalid_sales_mask].copy()
        venta_valid["venta_id"] = venta_valid["venta_id_num"].astype(int)
        venta_valid = venta_valid.drop_duplicates("venta_id").sort_values("venta_id").reset_index(drop=True)
    else:
        venta_valid = pd.DataFrame(columns=["venta_id", "fecha_dt", "cliente_id"])

    sale_dates: dict[int, date] = dict(zip(venta_valid["venta_id"], venta_valid["fecha_dt"]))
    if "cliente_id" in venta_valid.columns:
        cli_num = pd.to_numeric(venta_valid["cliente_id"], errors="coerce")
        anonymous_sales_ids = set(venta_valid.loc[cli_num.isna(), "venta_id"].tolist())
    else:
        anonymous_sales_ids = set(venta_valid["venta_id"].tolist())

    if not detalle.empty:
        detalle["venta_id_num"] = pd.to_numeric(detalle["venta_id"], errors="coerce")
        detalle["producto_id_num"] = pd.to_numeric(detalle["producto_id"], errors="coerce")
        detalle["cantidad_num"] = pd.to_numeric(detalle["cantidad"], errors="coerce")
        detalle["precio_num"] = pd.to_numeric(detalle.get("precio_unitario", 0.0), errors="coerce")

        orphan_or_null_mask = (
            detalle["venta_id_num"].isna()
            | detalle["producto_id_num"].isna()
            | ~detalle["venta_id_num"].isin(sale_dates)
            | ~detalle["producto_id_num"].isin(valid_product_ids)
        )
        registros_invalidos_excluidos += int(orphan_or_null_mask.sum())
        det_existing = detalle.loc[~orphan_or_null_mask].copy()

        bad_qty_price_mask = (
            det_existing["cantidad_num"].isna()
            | (det_existing["cantidad_num"] <= 0)
            | det_existing["precio_num"].isna()
            | (det_existing["precio_num"] < 0)
        )
        lineas_invalidas_excluidas += int(bad_qty_price_mask.sum())
        det_valid = det_existing.loc[~bad_qty_price_mask].copy()
        det_valid["venta_id"] = det_valid["venta_id_num"].astype(int)
        det_valid["producto_id"] = det_valid["producto_id_num"].astype(int)
        det_valid["cantidad"] = det_valid["cantidad_num"].astype(float)
    else:
        det_valid = pd.DataFrame(columns=["venta_id", "producto_id", "cantidad"])

    # Contabilizar ventas válidas sin ningún ítem válido restante
    non_empty_sale_ids = set(det_valid["venta_id"].tolist()) if not det_valid.empty else set()
    canastas_vacias_excluidas = int(len(set(sale_dates) - non_empty_sale_ids))

    # Deduplicación intra-canasta (presencia binaria) conservando fecha local por venta_id
    baskets_map: dict[int, set[int]] = {}
    if not det_valid.empty:
        det_valid["fecha_dt"] = det_valid["venta_id"].map(sale_dates)
        for vid, pid in zip(det_valid["venta_id"], det_valid["producto_id"]):
            baskets_map.setdefault(int(vid), set()).add(int(pid))
    else:
        det_valid["fecha_dt"] = pd.Series(dtype="object")

    valid_dates = [sale_dates[vid] for vid in non_empty_sale_ids]
    min_observed_date = min(valid_dates) if valid_dates else None
    max_observed_date = max(valid_dates) if valid_dates else None

    train_baskets: list[tuple[int, frozenset[int]]] = []
    test_baskets_all: list[tuple[int, list[int]]] = []
    train_un_item = 0
    canastas_anonimas = 0

    test_end_date: date | None = None
    if config.eval_weeks is not None:
        test_end_date = config.cutoff + timedelta(weeks=config.eval_weeks)

    for vid in sorted(non_empty_sale_ids):
        f_dt = sale_dates[vid]
        items_set = baskets_map[vid]
        if vid in anonymous_sales_ids:
            canastas_anonimas += 1
        if f_dt <= config.cutoff:
            train_baskets.append((vid, frozenset(items_set)))
            if len(items_set) == 1:
                train_un_item += 1
        else:
            if test_end_date is None or f_dt <= test_end_date:
                test_baskets_all.append((vid, sorted(items_set)))

    line_columns = ["venta_id", "producto_id", "cantidad", "fecha_dt"]
    if "descuento" in det_valid.columns:
        line_columns.append("descuento")
    train_lines = (
        det_valid.loc[det_valid["fecha_dt"] <= config.cutoff, line_columns].copy()
        if not det_valid.empty
        else pd.DataFrame(columns=["venta_id", "producto_id", "cantidad"])
    )

    test_evaluable_count = sum(1 for _, items in test_baskets_all if len(items) >= 2)
    test_un_item_count = sum(1 for _, items in test_baskets_all if len(items) == 1)

    audit = {
        "ventas_totales_leidas": ventas_totales_leidas,
        "registros_invalidos_excluidos": registros_invalidos_excluidos,
        "lineas_invalidas_excluidas": lineas_invalidas_excluidas,
        "canastas_vacias_excluidas": canastas_vacias_excluidas,
        "canastas_anonimas": canastas_anonimas,
        "canastas_train": len(train_baskets),
        "canastas_un_item_train": train_un_item,
        "canastas_prueba_totales": len(test_baskets_all),
        "canastas_evaluables_prueba": test_evaluable_count,
        "canastas_insuficientes_un_item_prueba": test_un_item_count,
    }

    return PreparedBaskets(
        catalog=producto,
        train_baskets=train_baskets,
        train_lines=train_lines,
        test_baskets=test_baskets_all,
        test_un_item_count=test_un_item_count,
        audit=audit,
        min_observed_date=min_observed_date,
        max_observed_date=max_observed_date,
        basket_dates=sale_dates,
    )


def historical_evaluation_split(
    prepared: PreparedBaskets, config: RulesConfig,
) -> tuple[list[tuple[int, frozenset[int]]], pd.DataFrame, list[tuple[int, list[int]]], date]:
    """Reserva las últimas semanas hasta el corte; nunca usa ventas posteriores."""
    weeks = config.eval_weeks or 4
    test_start = config.cutoff - timedelta(weeks=weeks) + timedelta(days=1)
    training = [(vid, items) for vid, items in prepared.train_baskets if prepared.basket_dates[vid] < test_start]
    testing = [
        (vid, sorted(items)) for vid, items in prepared.train_baskets
        if test_start <= prepared.basket_dates[vid] <= config.cutoff
    ]
    lines = prepared.train_lines
    if "fecha_dt" in lines:
        lines = lines.loc[lines["fecha_dt"] < test_start].copy()
    return training, lines, testing, test_start
