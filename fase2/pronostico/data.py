"""Extracción de Farmacia, panel semanal y evidencia retrospectiva."""

from __future__ import annotations

from datetime import date, timedelta
from bisect import bisect_right
from typing import Any
import unicodedata

import pandas as pd
import psycopg
from psycopg.rows import dict_row

from .config import ForecastConfig


def _week_start(value: Any) -> date:
    day = value.date() if hasattr(value, "date") else value
    if not isinstance(day, date):
        day = pd.Timestamp(day).date()
    return day - timedelta(days=day.weekday())


def _read(cursor: Any, sql: str) -> pd.DataFrame:
    cursor.execute(sql)
    rows = cursor.fetchall()
    if rows:
        return pd.DataFrame(rows)
    description = cursor.description or []
    columns = [column.name if hasattr(column, "name") else column[0] for column in description]
    return pd.DataFrame(columns=columns)


def _laboratory_dimension(catalog: pd.DataFrame) -> pd.DataFrame:
    """Deriva laboratorios de la vista autorizada y valida la clave dimensional."""
    columns = ["laboratorio_id", "laboratorio", "tipo_laboratorio"]
    if not set(columns).issubset(catalog.columns):
        if catalog.empty:
            return pd.DataFrame(columns=["laboratorio_id", "nombre", "tipo"])
        raise ValueError("El catálogo farmacéutico no contiene los campos de laboratorio requeridos")
    dimension = catalog[columns].copy()
    if dimension["laboratorio_id"].isna().any():
        raise ValueError("El catálogo farmacéutico contiene laboratorio_id vacío")
    conflicts = dimension.groupby("laboratorio_id", dropna=False)[["laboratorio", "tipo_laboratorio"]].nunique(dropna=False)
    if conflicts.gt(1).any(axis=None):
        raise ValueError("laboratorio_id no determina un único nombre y tipo en el catálogo farmacéutico")
    dimension = dimension.drop_duplicates("laboratorio_id").rename(
        columns={"laboratorio": "nombre", "tipo_laboratorio": "tipo"},
    )
    if dimension["laboratorio_id"].duplicated().any():
        raise ValueError("La dimensión de laboratorios no es única por laboratorio_id")
    return dimension.reset_index(drop=True)


def read_tables(config: ForecastConfig) -> dict[str, pd.DataFrame]:
    """Lee las vistas analíticas autorizadas y abre la transacción como solo lectura."""
    schema = f'"{config.schema}"'
    try:
        with psycopg.connect(config.database_url(), row_factory=dict_row, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                sales = _read(cur, f"SELECT venta_id, fecha, sucursal_id, total FROM {schema}.vw_ventas_resumen ORDER BY venta_id")
                detail = _read(cur, f"SELECT detalle_id, venta_id, producto_id, cantidad, precio_unitario, descuento FROM {schema}.vw_detalle_ventas ORDER BY detalle_id")
                catalog = _read(cur, f"SELECT producto_id, nombre, principio_activo, categoria, laboratorio_id, laboratorio, tipo_laboratorio FROM {schema}.vw_catalogo_farmaceutico ORDER BY producto_id")
                branches = _read(cur, f"SELECT sucursal_id, nombre, region, estado FROM {schema}.vw_sucursales_publicas ORDER BY sucursal_id")
                inventory = _read(cur, f"SELECT inventario_id, producto_id, sucursal_id, fecha, existencias FROM {schema}.vw_inventario_historico ORDER BY fecha, inventario_id")
                promotions = _read(cur, f"SELECT promocion_id, producto_id, categoria, sucursal_id, fecha_inicio, fecha_fin, descuento_pct FROM {schema}.vw_promociones ORDER BY promocion_id")
                supply = _read(cur, f"SELECT abastecimiento_id, laboratorio_id, producto_id, sucursal_id, fecha_pedido, fecha_entrega, cantidad_pedida, cantidad_entregada, estado FROM {schema}.vw_abastecimiento ORDER BY abastecimiento_id")
                events = _read(cur, f"SELECT evento_id, sucursal_id, tipo, fecha_inicio, fecha_fin FROM {schema}.vw_eventos_sucursal ORDER BY evento_id")
                epidemiology = _read(cur, f"SELECT reporte_id, region, semana_inicio, casos_ira FROM {schema}.vw_reporte_epidemiologico ORDER BY semana_inicio, reporte_id")
                if sales["venta_id"].duplicated().any():
                    raise ValueError("vw_ventas_resumen debe conservar una sola fila por venta_id")
                if detail["detalle_id"].duplicated().any():
                    raise ValueError("vw_detalle_ventas debe conservar una sola fila por detalle_id")
                return {
                    "ventas": sales,
                    "detalle": detail,
                    "producto": catalog[["producto_id", "nombre", "principio_activo", "laboratorio_id", "categoria"]].copy(),
                    "laboratorio": _laboratory_dimension(catalog),
                    "sucursal": branches,
                    "inventario": inventory,
                    "promocion": promotions,
                    "abastecimiento": supply,
                    "evento": events,
                    "epidemiologia": epidemiology,
                }
    except psycopg.Error as exc:
        # No propagar la URL ni el texto que puede incluir datos del driver.
        raise RuntimeError(f"No se pudo leer Farmacia ({type(exc).__name__})") from None


def _empty_frame(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(columns=columns)


def _money_sum(frame: pd.DataFrame, column: str) -> float:
    if column not in frame:
        return 0.0
    return float(pd.to_numeric(frame[column], errors="coerce").fillna(0).sum())


def _audit_join(
    name: str,
    before: pd.DataFrame,
    after: pd.DataFrame,
    *,
    unmatched: int = 0,
    key_duplicates: int = 0,
) -> dict[str, Any]:
    if len(after) != len(before):
        raise ValueError(f"El join {name} cambió filas: {len(before)} → {len(after)}")
    for column in ("cantidad", "importe_neto"):
        if column in before.columns and column in after.columns:
            if abs(_money_sum(before, column) - _money_sum(after, column)) > 1e-7:
                raise ValueError(f"El join {name} cambió la suma de {column}")
    return {
        "join": name,
        "filas_antes": int(len(before)),
        "filas_despues": int(len(after)),
        "no_match": int(unmatched),
        "llaves_duplicadas_lado_dimension": int(key_duplicates),
        "unidades_antes": round(_money_sum(before, "cantidad"), 6),
        "unidades_despues": round(_money_sum(after, "cantidad"), 6),
        "importe_neto_antes": round(_money_sum(before, "importe_neto"), 6),
        "importe_neto_despues": round(_money_sum(after, "importe_neto"), 6),
    }


def _normal_region(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def _prepare_sales(tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]], dict[str, Any]]:
    sales = tables["ventas"].copy()
    detail = tables["detalle"].copy()
    product = tables["producto"].copy()
    labs = tables["laboratorio"].copy()
    branches = tables["sucursal"].copy()
    audits: list[dict[str, Any]] = []

    if sales.empty or detail.empty:
        raise ValueError("Farmacia no contiene ventas y detalle para formar la serie")
    sales["fecha"] = pd.to_datetime(sales["fecha"])
    sale_detail = detail.merge(sales, on="venta_id", how="left", validate="many_to_one", indicator=True)
    orphans = int((sale_detail["_merge"] != "both").sum())
    audits.append(_audit_join("detalle_venta → venta_id", detail, sale_detail, unmatched=orphans))
    sale_detail = sale_detail.drop(columns="_merge")

    by_product = sale_detail.merge(product, on="producto_id", how="left", validate="many_to_one", indicator=True)
    orphan_products = int((by_product["_merge"] != "both").sum())
    audits.append(_audit_join("línea → producto_id", sale_detail, by_product, unmatched=orphan_products))
    by_product = by_product.drop(columns="_merge")
    by_product = by_product.merge(
        labs[["laboratorio_id", "tipo"]].rename(columns={"tipo": "tipo_laboratorio"}),
        on="laboratorio_id", how="left", validate="many_to_one", indicator=True,
    )
    missing_lab = int((by_product["_merge"] != "both").sum())
    audits.append(_audit_join("producto → laboratorio_id", sale_detail, by_product, unmatched=missing_lab))
    by_product = by_product.drop(columns="_merge")

    by_product["fecha_venta"] = by_product["fecha"].dt.date
    by_product["week_start"] = by_product["fecha_venta"].map(_week_start)
    by_product["cantidad"] = pd.to_numeric(by_product["cantidad"], errors="coerce").astype(float)
    by_product["precio_unitario"] = pd.to_numeric(by_product["precio_unitario"], errors="coerce").astype(float)
    by_product["descuento"] = pd.to_numeric(by_product["descuento"], errors="coerce").astype(float)
    by_product["importe_bruto"] = by_product["cantidad"] * pd.to_numeric(by_product["precio_unitario"], errors="coerce").astype(float)
    by_product["importe_descuento"] = by_product["importe_bruto"] * pd.to_numeric(by_product["descuento"], errors="coerce").astype(float) / 100.0
    by_product["importe_neto"] = by_product["importe_bruto"] - by_product["importe_descuento"]

    ticket_lines = by_product.groupby("venta_id", as_index=False).agg(importe_lineas=("importe_neto", "sum"))
    tickets = sales[["venta_id", "total"]].merge(ticket_lines, on="venta_id", how="left", validate="one_to_one")
    tickets["importe_lineas"] = tickets["importe_lineas"].fillna(0.0)
    tickets["diferencia"] = pd.to_numeric(tickets["total"], errors="coerce").astype(float) - tickets["importe_lineas"]
    no_detail = int((~sales["venta_id"].isin(detail["venta_id"])).sum())

    weekly = by_product.groupby(["producto_id", "sucursal_id", "week_start"], as_index=False).agg(
        cantidad=("cantidad", "sum"),
        importe_bruto=("importe_bruto", "sum"),
        importe_descuento=("importe_descuento", "sum"),
        importe_neto=("importe_neto", "sum"),
        precio_unitario_medio=("precio_unitario", "mean"),
        descuento_pct_medio=("descuento", "mean"),
        transacciones=("venta_id", "nunique"),
        lineas=("detalle_id", "nunique"),
    )

    before_product = weekly.copy()
    weekly = weekly.merge(product[["producto_id", "nombre", "principio_activo", "laboratorio_id", "categoria"]],
                          on="producto_id", how="left", validate="many_to_one", indicator=True)
    miss_product_dim = int((weekly["_merge"] != "both").sum())
    audits.append(_audit_join("serie semanal → producto", before_product, weekly, unmatched=miss_product_dim))
    weekly = weekly.drop(columns="_merge")
    weekly = weekly.merge(labs[["laboratorio_id", "nombre", "tipo"]].rename(columns={"nombre": "laboratorio", "tipo": "tipo_laboratorio"}),
                          on="laboratorio_id", how="left", validate="many_to_one", indicator=True)
    miss_lab_dim = int((weekly["_merge"] != "both").sum())
    audits.append(_audit_join("producto → laboratorio", before_product, weekly, unmatched=miss_lab_dim))
    weekly = weekly.drop(columns="_merge")
    branch_before = weekly.copy()
    weekly = weekly.merge(branches[["sucursal_id", "nombre", "region", "estado"]].rename(columns={"nombre": "sucursal"}),
                          on="sucursal_id", how="left", validate="many_to_one", indicator=True)
    miss_branch = int((weekly["_merge"] != "both").sum())
    audits.append(_audit_join("serie semanal → sucursal", branch_before, weekly, unmatched=miss_branch))
    weekly = weekly.drop(columns="_merge")
    weekly["region_norm"] = weekly["region"].map(_normal_region)
    if weekly.duplicated(["producto_id", "sucursal_id", "week_start"]).any():
        raise ValueError("La agregación semanal no produjo una clave única")

    data_quality = {
        "ventas": int(len(sales)),
        "lineas_detalle": int(len(detail)),
        "ventas_sin_detalle": no_detail,
        "detalles_huerfanos": orphans,
        "productos_sin_dimension": orphan_products,
        "laboratorios_sin_dimension": missing_lab + miss_lab_dim,
        "sucursales_sin_dimension": miss_branch,
        "tickets_con_diferencia_vs_suma_lineas": int((tickets["diferencia"].abs() > 0.01).sum()),
        "diferencia_absoluta_tickets_total": round(float(tickets["diferencia"].abs().sum()), 2),
        "ventas_netas_desde_detalle": round(float(weekly["importe_neto"].sum()), 2),
        "semanas_ventas_agregadas": int(weekly["week_start"].nunique()),
    }
    return weekly, by_product, audits, data_quality


def build_panel(config: ForecastConfig, tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, Any]]:
    weekly, _detail_sales, audits, quality = _prepare_sales(tables)
    inv = tables["inventario"].copy()
    inv["fecha"] = pd.to_datetime(inv["fecha"]).dt.date
    inv["week_start"] = inv["fecha"].map(_week_start)
    inv_week = (inv.sort_values(["producto_id", "sucursal_id", "fecha", "inventario_id"])
                .groupby(["producto_id", "sucursal_id", "week_start"], as_index=False).tail(1)
                .rename(columns={"fecha": "inventario_fecha_semana", "existencias": "existencias_foto_semana"}))
    combos = pd.concat([
        weekly[["producto_id", "sucursal_id"]],
        inv[["producto_id", "sucursal_id"]],
    ]).drop_duplicates()

    first_monday = config.coverage_start + timedelta(days=(7 - config.coverage_start.weekday()) % 7)
    last_monday = config.coverage_end - timedelta(days=config.coverage_end.weekday())
    if config.coverage_end.weekday() < 6:
        last_monday -= timedelta(days=7)
    if first_monday > last_monday:
        raise ValueError("La cobertura declarada no contiene una semana completa")
    partial_week_rows = weekly[(weekly["week_start"] < first_monday) | (weekly["week_start"] > last_monday)]
    weeks = [d.date() for d in pd.date_range(first_monday, last_monday, freq="W-MON")]
    grid = pd.DataFrame(
        [(int(p), int(s), w) for p, s in combos.itertuples(index=False, name=None) for w in weeks],
        columns=["producto_id", "sucursal_id", "week_start"],
    )
    panel = grid.merge(weekly, on=["producto_id", "sucursal_id", "week_start"], how="left", validate="one_to_one")

    before_inventory = panel.copy()
    panel = panel.merge(
        inv_week[["producto_id", "sucursal_id", "week_start", "inventario_id", "inventario_fecha_semana", "existencias_foto_semana"]],
        on=["producto_id", "sucursal_id", "week_start"], how="left", validate="one_to_one",
    )
    audit_inv = _audit_join("panel → foto de inventario de la semana", before_inventory, panel)
    audit_inv["filas_foto"] = int(inv_week.shape[0])
    audits.append(audit_inv)

    product_dim = tables["producto"][["producto_id", "nombre", "principio_activo", "laboratorio_id", "categoria"]].merge(
        tables["laboratorio"][["laboratorio_id", "nombre", "tipo"]].rename(columns={"nombre": "laboratorio", "tipo": "tipo_laboratorio"}),
        on="laboratorio_id", how="left", validate="many_to_one",
    )
    before_product_panel = panel.copy()
    panel = panel.merge(product_dim, on="producto_id", how="left", validate="many_to_one", suffixes=("", "_dim"), indicator=True)
    audits.append(_audit_join("panel calendario → producto", before_product_panel, panel,
                             unmatched=int((panel["_merge"] != "both").sum())))
    panel = panel.drop(columns="_merge")
    branch_dim = tables["sucursal"][["sucursal_id", "nombre", "region", "estado"]].rename(columns={"nombre": "sucursal"})
    before_branch_panel = panel.copy()
    panel = panel.merge(branch_dim, on="sucursal_id", how="left", validate="many_to_one", suffixes=("", "_dim"), indicator=True)
    audits.append(_audit_join("panel → sucursal", before_branch_panel, panel,
                             unmatched=int((panel["_merge"] != "both").sum())))
    panel = panel.drop(columns="_merge")
    if "region" not in panel:
        panel["region"] = panel.get("region_dim")
    if "categoria" not in panel:
        panel["categoria"] = panel.get("categoria_dim")
    panel["region_norm"] = panel["region"].map(_normal_region)

    events = tables["evento"].copy()
    events["fecha_inicio"] = pd.to_datetime(events["fecha_inicio"]).dt.date
    events["fecha_fin"] = pd.to_datetime(events["fecha_fin"]).dt.date
    closure_by_key: dict[tuple[int, date], tuple[bool, bool]] = {}
    for row in panel[["sucursal_id", "week_start"]].drop_duplicates().itertuples(index=False):
        week_end = row.week_start + timedelta(days=6)
        current = events[(events["sucursal_id"] == row.sucursal_id) & (events["tipo"] == "cierre_temporal")]
        overlaps = any(r.fecha_inicio <= week_end and (pd.isna(r.fecha_fin) or r.fecha_fin >= row.week_start)
                       for r in current.itertuples(index=False))
        fully_closed = any(r.fecha_inicio <= row.week_start and (pd.isna(r.fecha_fin) or r.fecha_fin >= week_end)
                           for r in current.itertuples(index=False))
        closure_by_key[(int(row.sucursal_id), row.week_start)] = (bool(overlaps), bool(fully_closed))
    panel["cierre_temporal_solapa"] = [closure_by_key[(int(r.sucursal_id), r.week_start)][0] for r in panel.itertuples()]
    panel["sucursal_cerrada_semana_completa"] = [closure_by_key[(int(r.sucursal_id), r.week_start)][1] for r in panel.itertuples()]

    panel["week_end"] = panel["week_start"].map(lambda d: d + timedelta(days=6))
    panel["week_complete"] = [d >= config.coverage_start and e <= config.coverage_end for d, e in zip(panel["week_start"], panel["week_end"])]
    panel["units"] = pd.to_numeric(panel.get("cantidad"), errors="coerce")
    has_sales = panel["units"].notna()
    has_inventory = (panel["existencias_foto_semana"].notna() &
                     config.inventory_available_asof_verified)
    positive_inventory = pd.to_numeric(panel["existencias_foto_semana"], errors="coerce") > 0
    zero_inventory = pd.to_numeric(panel["existencias_foto_semana"], errors="coerce") == 0
    if config.sales_complete:
        infer_zero = (~has_sales) & has_inventory & positive_inventory & ~panel["sucursal_cerrada_semana_completa"]
        censored_zero = (~has_sales) & has_inventory & zero_inventory & ~panel["sucursal_cerrada_semana_completa"]
        panel.loc[infer_zero | censored_zero, "units"] = 0.0
    else:
        infer_zero = pd.Series(False, index=panel.index)
        censored_zero = pd.Series(False, index=panel.index)
    panel["possible_stockout"] = has_inventory & zero_inventory
    panel["observation_status"] = "sin_venta_no_distinguible_de_faltante"
    panel.loc[~panel["week_complete"], "observation_status"] = "semana_incompleta"
    panel.loc[has_sales & panel["week_complete"], "observation_status"] = "venta_observada"
    panel.loc[infer_zero & panel["week_complete"], "observation_status"] = "cero_con_cobertura_y_foto_positiva"
    panel.loc[censored_zero & panel["week_complete"], "observation_status"] = "cero_con_foto_sin_stock_censurada"
    panel.loc[panel["sucursal_cerrada_semana_completa"], "observation_status"] = "sucursal_cerrada_semana_completa"
    panel["demand_eligible"] = (panel["week_complete"] & panel["units"].notna() &
                                ~panel["possible_stockout"] & ~panel["sucursal_cerrada_semana_completa"])
    panel["importe_neto"] = pd.to_numeric(panel.get("importe_neto"), errors="coerce")
    panel.loc[panel["units"].eq(0) & panel["importe_neto"].isna(), "importe_neto"] = 0.0
    panel["posible_censura"] = panel["possible_stockout"] | panel["sucursal_cerrada_semana_completa"]
    if panel.duplicated(["producto_id", "sucursal_id", "week_start"]).any():
        raise ValueError("La clave del panel semanal dejó de ser única")

    # Los atributos dimensionales se recuperan de la fuente cuando no hubo venta semanal.
    dim_product_map = product_dim.set_index("producto_id")
    for column in ("nombre", "principio_activo", "laboratorio_id", "categoria", "laboratorio", "tipo_laboratorio"):
        if column in panel and column in dim_product_map:
            panel[column] = panel[column].fillna(panel["producto_id"].map(dim_product_map[column]))
    for column in ("sucursal", "region", "estado"):
        if column in panel and column in branch_dim:
            panel[column] = panel[column].fillna(panel["sucursal_id"].map(branch_dim.set_index("sucursal_id")[column]))
    panel["region_norm"] = panel["region"].map(_normal_region)

    quality.update({
        "combinaciones_producto_sucursal": int(len(combos)),
        "semanas_completas_en_calendario": int(panel["week_start"].nunique()),
        "celdas_semanales_completas": int(panel["week_complete"].sum()),
        "celdas_semanales": int(len(panel)),
        "semanas_con_venta_observada": int((panel["observation_status"] == "venta_observada").sum()),
        "filas_semanales_ventas_excluidas_por_semana_incompleta": int(len(partial_week_rows)),
        "unidades_excluidas_por_semana_incompleta": round(float(partial_week_rows["cantidad"].sum()), 2),
        "ceros_inferidos_con_foto_positiva": int((panel["observation_status"] == "cero_con_cobertura_y_foto_positiva").sum()),
        "ceros_censurados_por_foto_sin_stock": int((panel["observation_status"] == "cero_con_foto_sin_stock_censurada").sum()),
        "semanas_sin_venta_no_clasificables": int((panel["observation_status"] == "sin_venta_no_distinguible_de_faltante").sum()),
        "semanas_con_posible_stockout": int(panel["possible_stockout"].sum()),
        "semanas_cierre_completo": int(panel["sucursal_cerrada_semana_completa"].sum()),
        "cobertura_ventas_declarada_completa": config.sales_complete,
        "regla_cero": (
            "sin detalle solo se interpreta como cero si ventas_completas=true, la disponibilidad temporal del inventario está verificada, hay foto positiva en esa semana y la sucursal no está cerrada toda la semana"
            if config.inventory_available_asof_verified else
            "no se infieren ceros ni censura a partir del inventario porque su disponibilidad temporal no está verificada; las ausencias quedan desconocidas"
        ),
        "supuesto_timestamp": "venta.fecha es timestamp sin zona y se asigna a semana local America/Guatemala, según configuración",
    })
    return panel.sort_values(["producto_id", "sucursal_id", "week_start"]).reset_index(drop=True), audits, quality


def contextual_evidence(
    product_id: int,
    branch_id: int,
    week_start: date,
    tables: dict[str, pd.DataFrame],
    panel_row: pd.Series,
) -> list[str]:
    """Busca evidencia retrospectiva; nunca se entrega al constructor de predictores."""
    end = week_start + timedelta(days=6)
    evidence: list[str] = []
    inv = tables["inventario"].copy()
    if not inv.empty:
        inv["fecha"] = pd.to_datetime(inv["fecha"]).dt.date
        matches = inv[(inv["producto_id"] == product_id) & (inv["sucursal_id"] == branch_id) & (inv["fecha"] <= end)]
        if not matches.empty:
            row = matches.sort_values("fecha").iloc[-1]
            evidence.append(f"inventario#{int(row['inventario_id'])}: foto {row['fecha']} existencias={int(row['existencias'])}")

    promotion = tables["promocion"]
    if not promotion.empty:
        product = tables["producto"].loc[tables["producto"]["producto_id"] == product_id].iloc[0]
        match = promotion[
            (promotion["fecha_inicio"] <= end) & (promotion["fecha_fin"] >= week_start) &
            (promotion["sucursal_id"].isna() | (promotion["sucursal_id"] == branch_id)) &
            (promotion["producto_id"].eq(product_id) | (promotion["producto_id"].isna() & promotion["categoria"].eq(product["categoria"])))
        ]
        for row in match.itertuples(index=False):
            evidence.append(f"promocion#{int(row.promocion_id)}: vigencia {row.fecha_inicio}–{row.fecha_fin}, descuento={float(row.descuento_pct):g}%")

    supply = tables["abastecimiento"]
    if not supply.empty:
        order_date = pd.to_datetime(supply["fecha_pedido"]).dt.date
        delivery_date = pd.to_datetime(supply["fecha_entrega"]).dt.date
        mask = (supply["producto_id"] == product_id) & (supply["sucursal_id"] == branch_id) & (
            order_date.between(week_start, end) | delivery_date.between(week_start, end)
        )
        for row in supply[mask].itertuples(index=False):
            evidence.append(f"abastecimiento#{int(row.abastecimiento_id)}: pedido={row.fecha_pedido}, entrega={row.fecha_entrega}, estado={row.estado}")

    events = tables["evento"]
    if not events.empty:
        event = events[(events["sucursal_id"] == branch_id) & (events["fecha_inicio"] <= end) &
                       (events["fecha_fin"].isna() | (events["fecha_fin"] >= week_start))]
        for row in event.itertuples(index=False):
            evidence.append(f"evento_sucursal#{int(row.evento_id)}: {row.tipo}, intervalo={row.fecha_inicio}–{row.fecha_fin or 'abierto'}")

    epi = tables["epidemiologia"]
    if not epi.empty and str(panel_row.get("region_norm", "")):
        epi = epi.copy()
        epi["region_norm"] = epi["region"].map(_normal_region)
        region_match = epi[(epi["region_norm"] == panel_row.get("region_norm")) & (pd.to_datetime(epi["semana_inicio"]).dt.date == week_start)]
        if len(region_match) == 1:
            row = region_match.iloc[0]
            evidence.append(f"reporte_epidemiologico#{int(row['reporte_id'])}: semana={week_start}, casos_ira={int(row['casos_ira'])}")
        elif len(region_match) > 1:
            evidence.append(f"reporte_epidemiologico: coincidencia ambigua ({len(region_match)} filas); no atribuida")

    return evidence


def context_join_audits(panel: pd.DataFrame, tables: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    """Comprueba joins retrospectivos agregados sin expandir filas del panel."""
    panel_rows = panel[["producto_id", "sucursal_id", "week_start", "cantidad", "importe_neto"]].copy()
    keys = ["producto_id", "sucursal_id", "week_start"]
    promo_hits: list[tuple[int, int, date]] = []
    promotions = tables["promocion"]
    if not promotions.empty:
        panel_end = panel[["producto_id", "sucursal_id", "week_start", "week_end", "categoria"]]
        for promo in promotions.itertuples(index=False):
            product_match = panel_end["producto_id"].eq(int(promo.producto_id)) if not pd.isna(promo.producto_id) else panel_end["categoria"].eq(promo.categoria)
            branch_match = pd.Series(True, index=panel_end.index) if pd.isna(promo.sucursal_id) else panel_end["sucursal_id"].eq(int(promo.sucursal_id))
            active = (panel_end["week_start"] <= promo.fecha_fin) & (panel_end["week_end"] >= promo.fecha_inicio)
            matched = panel_end[product_match & branch_match & active]
            promo_hits.extend((int(r.producto_id), int(r.sucursal_id), r.week_start) for r in matched.itertuples(index=False))

    supply_hits: list[tuple[int, int, date]] = []
    supply = tables["abastecimiento"]
    for row in supply.itertuples(index=False):
        for value in (row.fecha_pedido, row.fecha_entrega):
            if pd.isna(value):
                continue
            event_week = _week_start(value)
            supply_hits.append((int(row.producto_id), int(row.sucursal_id), event_week))

    event_hits: list[tuple[int, int, date]] = []
    events = tables["evento"]
    panel_end = panel[["producto_id", "sucursal_id", "week_start", "week_end"]]
    for event in events.itertuples(index=False):
        active = panel_end["sucursal_id"].eq(int(event.sucursal_id)) & (panel_end["week_end"] >= event.fecha_inicio)
        if not pd.isna(event.fecha_fin):
            active &= panel_end["week_start"] <= event.fecha_fin
        matched = panel_end[active]
        event_hits.extend((int(r.producto_id), int(r.sucursal_id), r.week_start) for r in matched.itertuples(index=False))

    epi_hits: list[tuple[int, int, date]] = []
    epi = tables["epidemiologia"].copy()
    if not epi.empty:
        epi["region_norm"] = epi["region"].map(_normal_region)
        epi["week_start"] = pd.to_datetime(epi["semana_inicio"]).dt.date
        region_counts = epi.groupby(["region_norm", "week_start"]).size().reset_index(name="n")
        valid = region_counts[region_counts["n"] == 1][["region_norm", "week_start"]]
        matched = panel[["producto_id", "sucursal_id", "week_start", "region_norm"]].drop_duplicates().merge(
            valid, on=["region_norm", "week_start"], how="inner", validate="many_to_one",
        )
        epi_hits.extend((int(r.producto_id), int(r.sucursal_id), r.week_start) for r in matched.itertuples(index=False))

    sources = {
        "promocion (retrospectivo)": (promo_hits, keys),
        "abastecimiento (retrospectivo)": (supply_hits, keys),
        "evento_sucursal (retrospectivo)": (event_hits, keys),
        "reporte_epidemiologico (retrospectivo)": (epi_hits, keys),
    }
    audits: list[dict[str, Any]] = []
    for name, (hits, join_keys) in sources.items():
        raw = pd.DataFrame(hits, columns=join_keys)
        duplicate_count = int(len(raw) - len(raw.drop_duplicates(join_keys))) if not raw.empty else 0
        right = raw.drop_duplicates(join_keys).assign(_evidencia=1) if not raw.empty else pd.DataFrame(columns=join_keys + ["_evidencia"])
        joined = panel_rows.merge(right, on=join_keys, how="left", validate="one_to_one")
        audit = _audit_join(name, panel_rows, joined, unmatched=int(joined["_evidencia"].isna().sum()), key_duplicates=duplicate_count)
        audit["fuente_registros_antes_de_agregar"] = int(len(raw))
        audit["matches_agregados"] = int(len(right))
        audits.append(audit)
    return audits


def build_context_index(panel: pd.DataFrame, tables: dict[str, pd.DataFrame]) -> dict[tuple[int, int, date], list[str]]:
    """Precalcula evidencia por serie-semana para evitar releer tablas por alerta."""
    index: dict[tuple[int, int, date], list[str]] = {
        (int(r.producto_id), int(r.sucursal_id), r.week_start): []
        for r in panel[["producto_id", "sucursal_id", "week_start"]].itertuples(index=False)
    }
    inv = tables["inventario"].copy()
    if not inv.empty:
        inv["fecha"] = pd.to_datetime(inv["fecha"]).dt.date
        for (product_id, branch_id), group in inv.groupby(["producto_id", "sucursal_id"]):
            group = group.sort_values("fecha")
            dates = group["fecha"].tolist()
            records = list(group.itertuples(index=False))
            series_weeks = panel[(panel["producto_id"] == product_id) & (panel["sucursal_id"] == branch_id)][["week_start"]]
            for week_start in series_weeks["week_start"]:
                key = (int(product_id), int(branch_id), week_start)
                found = bisect_right(dates, week_start + timedelta(days=6)) - 1
                if found >= 0:
                    row = records[found]
                    index[key].append(f"inventario#{int(row.inventario_id)}: foto {row.fecha} existencias={int(row.existencias)}")

    promo_frame = tables["promocion"]
    if not promo_frame.empty:
        for promo in promo_frame.itertuples(index=False):
            product_match = panel["producto_id"].eq(int(promo.producto_id)) if not pd.isna(promo.producto_id) else panel["categoria"].eq(promo.categoria)
            branch_match = pd.Series(True, index=panel.index) if pd.isna(promo.sucursal_id) else panel["sucursal_id"].eq(int(promo.sucursal_id))
            date_match = (panel["week_start"] <= promo.fecha_fin) & (panel["week_end"] >= promo.fecha_inicio)
            for r in panel[product_match & branch_match & date_match][["producto_id", "sucursal_id", "week_start"]].itertuples(index=False):
                index[(int(r.producto_id), int(r.sucursal_id), r.week_start)].append(
                    f"promocion#{int(promo.promocion_id)}: vigencia {promo.fecha_inicio}–{promo.fecha_fin}, descuento={float(promo.descuento_pct):g}%"
                )

    supply = tables["abastecimiento"]
    for row in supply.itertuples(index=False):
        for event_date in (row.fecha_pedido, row.fecha_entrega):
            if pd.isna(event_date):
                continue
            week = _week_start(event_date)
            key = (int(row.producto_id), int(row.sucursal_id), week)
            if key in index:
                index[key].append(f"abastecimiento#{int(row.abastecimiento_id)}: pedido={row.fecha_pedido}, entrega={row.fecha_entrega}, estado={row.estado}")

    events = tables["evento"]
    for event in events.itertuples(index=False):
        branch_weeks = panel[panel["sucursal_id"] == event.sucursal_id]
        active = branch_weeks["week_end"] >= event.fecha_inicio
        if not pd.isna(event.fecha_fin):
            active &= branch_weeks["week_start"] <= event.fecha_fin
        for r in branch_weeks[active][["producto_id", "sucursal_id", "week_start"]].itertuples(index=False):
            index[(int(r.producto_id), int(r.sucursal_id), r.week_start)].append(
                f"evento_sucursal#{int(event.evento_id)}: {event.tipo}, intervalo={event.fecha_inicio}–{event.fecha_fin or 'abierto'}"
            )

    epi = tables["epidemiologia"].copy()
    if not epi.empty:
        epi["region_norm"] = epi["region"].map(_normal_region)
        epi["week_start"] = pd.to_datetime(epi["semana_inicio"]).dt.date
        counts = epi.groupby(["region_norm", "week_start"]).size().reset_index(name="n")
        unique = epi.merge(counts[counts["n"] == 1][["region_norm", "week_start"]],
                           on=["region_norm", "week_start"], how="inner", validate="one_to_one")
        keyed = panel[["producto_id", "sucursal_id", "week_start", "region_norm"]].merge(
            unique[["region_norm", "week_start", "reporte_id", "casos_ira"]],
            on=["region_norm", "week_start"], how="inner", validate="many_to_one",
        )
        for row in keyed.itertuples(index=False):
            index[(int(row.producto_id), int(row.sucursal_id), row.week_start)].append(
                f"reporte_epidemiologico#{int(row.reporte_id)}: semana={row.week_start}, casos_ira={int(row.casos_ira)}"
            )
    return index
