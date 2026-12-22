"""Consolidación de pronósticos, cruce con proveedores y detección de anomalías (#32)."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from .config import ConfigError, PurchasesConfig
from .data import PurchaseInputs


@dataclass(frozen=True)
class ProductMeta:
    producto_id: int
    nombre: str
    presentacion: str
    proveedores: tuple[str, ...]
    fuente: str


@dataclass(frozen=True)
class PurchaseResult:
    orders_by_provider: dict[str, list[dict[str, Any]]]
    unmatched_rows: list[dict[str, Any]]
    sufficient_stock_rows: list[dict[str, Any]]
    summary: dict[str, Any]


def _display_source_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.name


def _clean_text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _parse_int(value: Any) -> int | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or abs(num - round(num)) > 1e-6:
        return None
    return int(round(num))


def _parse_nonneg_float(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or num < 0.0:
        return None
    return num


def _build_product_catalog(inputs: PurchaseInputs) -> dict[int, ProductMeta]:
    prod_df = inputs.producto
    if prod_df.empty:
        return {}

    grouped: dict[int, dict[str, Any]] = {}
    for row in prod_df.itertuples(index=False):
        pid = _parse_int(getattr(row, "producto_id", None))
        if pid is None:
            continue
        nombre = _clean_text(getattr(row, "nombre", None))
        presentacion = _clean_text(getattr(row, "presentacion", None))
        lab = _clean_text(getattr(row, "laboratorio", None))
        entry = grouped.setdefault(
            pid,
            {"nombre": nombre, "presentacion": presentacion, "labs": set()},
        )
        if not entry["nombre"] and nombre:
            entry["nombre"] = nombre
        if not entry["presentacion"] and presentacion:
            entry["presentacion"] = presentacion
        if lab:
            entry["labs"].add(lab)

    # Cruzar abastecimiento: si existen laboratorios distintos en abastecimiento para un producto,
    # se registran para detectar asociaciones ambiguas en sin_correspondencia.csv.
    abast_df = inputs.abastecimiento
    if not abast_df.empty and {"producto_id", "laboratorio"}.issubset(abast_df.columns):
        for row in abast_df.itertuples(index=False):
            pid = _parse_int(getattr(row, "producto_id", None))
            lab = _clean_text(getattr(row, "laboratorio", None))
            if pid is not None and pid in grouped and lab:
                grouped[pid]["labs"].add(lab)

    override_labs: dict[int, set[str]] = {}
    ov_df = inputs.proveedores_override
    if not ov_df.empty:
        supplier_col = next(
            (c for c in ("proveedor", "proveedor_demo", "laboratorio", "nombre") if c in ov_df.columns),
            None,
        )
        if supplier_col is None or "producto_id" not in ov_df.columns:
            raise ConfigError("proveedores_csv debe contener columnas producto_id y proveedor (o laboratorio).")
        for row in ov_df.itertuples(index=False):
            pid = _parse_int(getattr(row, "producto_id", None))
            sup = _clean_text(getattr(row, supplier_col, None))
            if pid is not None:
                override_labs.setdefault(pid, set())
                if sup:
                    override_labs[pid].add(sup)

    catalog: dict[int, ProductMeta] = {}
    all_pids = sorted(set(grouped) | set(override_labs))
    for pid in all_pids:
        base = grouped.get(pid, {"nombre": f"Producto {pid}", "presentacion": "", "labs": set()})
        if pid in override_labs:
            providers = tuple(sorted(override_labs[pid]))
            fuente = "proveedores_csv"
        else:
            providers = tuple(sorted(base["labs"]))
            fuente = "catalogo"
        catalog[pid] = ProductMeta(
            producto_id=pid,
            nombre=base["nombre"] or f"Producto {pid}",
            presentacion=base["presentacion"],
            proveedores=providers,
            fuente=fuente,
        )
    return catalog


def _build_branch_map(sucursal_df: pd.DataFrame) -> dict[int, str]:
    if sucursal_df.empty or "sucursal_id" not in sucursal_df.columns:
        return {}
    branches: dict[int, str] = {}
    for row in sucursal_df.itertuples(index=False):
        sid = _parse_int(getattr(row, "sucursal_id", None))
        if sid is None:
            continue
        name = _clean_text(getattr(row, "nombre", None))
        branches[sid] = name or f"Sucursal {sid}"
    return branches


def _build_status_notes(status_df: pd.DataFrame) -> dict[tuple[int, int, str], str]:
    if status_df.empty or not {"producto_id", "sucursal_id"}.issubset(status_df.columns):
        return {}
    notes: dict[tuple[int, int, str], str] = {}
    for row in status_df.itertuples(index=False):
        pid = _parse_int(getattr(row, "producto_id", None))
        sid = _parse_int(getattr(row, "sucursal_id", None))
        cutoff = _clean_text(getattr(row, "fecha_corte", ""))
        motivo = _clean_text(getattr(row, "motivo", ""))
        if pid is not None and sid is not None and motivo:
            notes[(pid, sid, cutoff)] = motivo
    return notes


def _derive_period(group: pd.DataFrame, cutoff_str: str) -> str:
    if "semana_inicio" in group.columns:
        weeks = sorted(
            {_clean_text(val) for val in group["semana_inicio"].tolist() if _clean_text(val)}
        )
        if weeks:
            return weeks[0] if len(weeks) == 1 else f"{weeks[0]}..{weeks[-1]}"
    return cutoff_str


def _resolve_consistent_int(values: list[Any], *, allow_nonneg_only: bool = True) -> tuple[int | None, str | None]:
    parsed: list[int] = []
    for raw in values:
        val = _parse_int(raw)
        if val is None or (allow_nonneg_only and val < 0):
            return None, "missing"
        parsed.append(val)
    if not parsed:
        return None, "missing"
    if len(set(parsed)) > 1:
        return None, "inconsistent"
    return parsed[0], None


def process_purchases(inputs: PurchaseInputs, config: PurchasesConfig) -> PurchaseResult:
    """Consolida pronóstico por (producto, sucursal, corte) y separa órdenes por proveedor."""
    fc = inputs.forecast.copy()
    required_cols = {"producto_id", "sucursal_id", "unidades_pronosticadas"}
    missing_cols = sorted(required_cols - set(fc.columns))
    if missing_cols:
        raise ConfigError(
            f"El CSV de pronóstico {config.pronostico_csv} no contiene columnas requeridas: {missing_cols}"
        )

    catalog = _build_product_catalog(inputs)
    branches = _build_branch_map(inputs.sucursal)
    status_notes = _build_status_notes(inputs.forecast_status)

    has_precomputed_qty = "cantidad_sugerida_total_4_semanas" in fc.columns
    stock_col = "existencias_al_corte" if "existencias_al_corte" in fc.columns else (
        "existencias" if "existencias" in fc.columns else None
    )
    safety_col = "stock_seguridad_unidades" if "stock_seguridad_unidades" in fc.columns else (
        "stock_seguridad" if "stock_seguridad" in fc.columns else None
    )

    default_cutoff = config.cutoff.isoformat() if config.cutoff is not None else ""
    if "fecha_corte" not in fc.columns:
        fc["fecha_corte"] = default_cutoff

    fc["_pid"] = fc["producto_id"].map(_parse_int)
    fc["_sid"] = fc["sucursal_id"].map(_parse_int)
    fc["_cutoff"] = fc["fecha_corte"].map(_clean_text).replace("", default_cutoff)

    invalid_key_rows = fc[fc["_pid"].isna() | fc["_sid"].isna()]
    valid_fc = fc[fc["_pid"].notna() & fc["_sid"].notna()].copy()
    valid_fc["_pid"] = valid_fc["_pid"].astype(int)
    valid_fc["_sid"] = valid_fc["_sid"].astype(int)

    orders_by_provider: dict[str, list[dict[str, Any]]] = {}
    unmatched_rows: list[dict[str, Any]] = []
    sufficient_stock_rows: list[dict[str, Any]] = []

    for row in invalid_key_rows.itertuples(index=False):
        cutoff_val = _clean_text(getattr(row, "_cutoff", default_cutoff)) or default_cutoff
        unmatched_rows.append(
            {
                "producto_id": _clean_text(getattr(row, "producto_id", "")),
                "producto": "",
                "sucursal_id": _clean_text(getattr(row, "sucursal_id", "")),
                "sucursal": "",
                "proveedor": "",
                "periodo": cutoff_val,
                "unidades_pronosticadas_4_semanas": "",
                "existencias_al_corte": "",
                "stock_seguridad_unidades": "",
                "cantidad_sugerida": "",
                "fecha_corte": cutoff_val,
                "motivo": "llave_producto_sucursal_invalida",
                "detalle": "producto_id o sucursal_id no numérico en el pronóstico",
                "run_id": config.run_id,
                "version_corrida": config.compras_version,
            }
        )

    observed_cutoffs: set[str] = set()
    series_evaluated = 0

    for (pid, sid, cutoff_str), group in valid_fc.groupby(["_pid", "_sid", "_cutoff"], sort=True):
        series_evaluated += 1
        if cutoff_str:
            observed_cutoffs.add(cutoff_str)
        periodo = _derive_period(group, cutoff_str)

        prod_meta = catalog.get(pid)
        prod_name = prod_meta.nombre if prod_meta else ""
        presentacion = prod_meta.presentacion if prod_meta else ""
        if branches:
            branch_name = branches.get(sid, "")
        else:
            branch_name = f"Sucursal {sid}"

        provider_str = ""
        if prod_meta and len(prod_meta.proveedores) == 1:
            provider_str = prod_meta.proveedores[0]
        elif prod_meta and len(prod_meta.proveedores) > 1:
            provider_str = " | ".join(prod_meta.proveedores)

        forecast_vals = [_parse_nonneg_float(v) for v in group["unidades_pronosticadas"].tolist()]
        forecast_complete = all(v is not None for v in forecast_vals)
        forecast_sum = round(sum(v for v in forecast_vals if v is not None), 4) if forecast_complete else None

        stock_val, stock_err = (
            _resolve_consistent_int(group[stock_col].tolist()) if stock_col is not None else (None, "missing")
        )
        safety_val, safety_err = (
            _resolve_consistent_int(group[safety_col].tolist()) if safety_col is not None else (None, "missing")
        )

        # Validar integridad y consolidación de cantidad_sugerida sin doble conteo ni doble descuento.
        qty_suggested: int | None = None
        forecast_error_reason: str | None = None
        forecast_error_detail = ""

        if has_precomputed_qty:
            qty_val, qty_err = _resolve_consistent_int(group["cantidad_sugerida_total_4_semanas"].tolist())
            if qty_err == "inconsistent":
                forecast_error_reason = "cantidad_sugerida_inconsistente_entre_semanas"
                forecast_error_detail = "El campo cantidad_sugerida_total_4_semanas difiere entre semanas del mismo horizonte."
            elif qty_err == "missing" or not forecast_complete or stock_val is None or safety_val is None:
                forecast_error_reason = "pronostico_o_inventario_incompleto"
                audit_note = status_notes.get((pid, sid, cutoff_str), "")
                forecast_error_detail = audit_note or "Falta cantidad_sugerida, pronóstico, existencias al corte o stock de seguridad."
            else:
                qty_suggested = qty_val
        else:
            if not forecast_complete or stock_val is None or safety_val is None:
                forecast_error_reason = "pronostico_o_inventario_incompleto"
                forecast_error_detail = (
                    "Faltan unidades_pronosticadas, existencias o stock_seguridad para aplicar la fórmula #17."
                )
            elif stock_err == "inconsistent" or safety_err == "inconsistent":
                forecast_error_reason = "inventario_inconsistente_entre_semanas"
                forecast_error_detail = "existencias o stock_seguridad difieren dentro del mismo horizonte."
            else:
                raw_sum = sum(v for v in forecast_vals if v is not None)
                qty_suggested = int(math.ceil(max(0.0, raw_sum + safety_val - stock_val)))

        unmatched_reason: str | None = None
        unmatched_detail = ""

        if forecast_error_reason is not None:
            unmatched_reason = forecast_error_reason
            unmatched_detail = forecast_error_detail
        elif prod_meta is None:
            unmatched_reason = "producto_no_encontrado"
            unmatched_detail = f"producto_id={pid} no existe en el catálogo."
        elif inputs.has_sucursal_catalog and sid not in branches:
            unmatched_reason = "sucursal_no_encontrada"
            unmatched_detail = f"sucursal_id={sid} no existe en el catálogo de sucursales."
        elif len(prod_meta.proveedores) == 0:
            unmatched_reason = "proveedor_no_identificado"
            unmatched_detail = f"El producto {pid} ({prod_name}) no tiene laboratorio/proveedor asignado."
        elif len(prod_meta.proveedores) > 1:
            unmatched_reason = "asociacion_ambigua_proveedor"
            unmatched_detail = (
                f"El producto {pid} ({prod_name}) tiene múltiples proveedores asociados: {provider_str}."
            )

        if unmatched_reason is not None:
            unmatched_rows.append(
                {
                    "producto_id": pid,
                    "producto": prod_name,
                    "sucursal_id": sid,
                    "sucursal": branch_name,
                    "proveedor": provider_str,
                    "periodo": periodo,
                    "unidades_pronosticadas_4_semanas": "" if forecast_sum is None else forecast_sum,
                    "existencias_al_corte": "" if stock_val is None else stock_val,
                    "stock_seguridad_unidades": "" if safety_val is None else safety_val,
                    "cantidad_sugerida": "" if qty_suggested is None else qty_suggested,
                    "fecha_corte": cutoff_str,
                    "motivo": unmatched_reason,
                    "detalle": unmatched_detail,
                    "run_id": config.run_id,
                    "version_corrida": config.compras_version,
                }
            )
            continue

        assert qty_suggested is not None
        assert forecast_sum is not None
        assert stock_val is not None
        assert safety_val is not None

        if qty_suggested <= 0:
            sufficient_stock_rows.append(
                {
                    "producto_id": pid,
                    "producto": prod_name,
                    "sucursal_id": sid,
                    "sucursal": branch_name,
                    "proveedor": provider_str,
                    "periodo": periodo,
                    "unidades_pronosticadas_4_semanas": forecast_sum,
                    "existencias_al_corte": stock_val,
                    "stock_seguridad_unidades": safety_val,
                    "cantidad_sugerida": 0,
                    "fecha_corte": cutoff_str,
                    "motivo": "inventario_suficiente",
                }
            )
            continue

        orders_by_provider.setdefault(provider_str, []).append(
            {
                "proveedor": provider_str,
                "producto_id": pid,
                "producto": prod_name,
                "presentacion": presentacion,
                "sucursal_id": sid,
                "sucursal": branch_name,
                "periodo": periodo,
                "unidades_pronosticadas_4_semanas": forecast_sum,
                "existencias_al_corte": stock_val,
                "stock_seguridad_unidades": safety_val,
                "cantidad_sugerida": qty_suggested,
                "fecha_corte": cutoff_str,
                "run_id": config.run_id,
                "version_corrida": config.compras_version,
            }
        )

    for provider in list(orders_by_provider):
        orders_by_provider[provider].sort(
            key=lambda item: (item["sucursal_id"], item["producto_id"], item["periodo"], item["fecha_corte"])
        )
    unmatched_rows.sort(
        key=lambda item: (str(item["producto_id"]), str(item["sucursal_id"]), item["fecha_corte"], item["motivo"])
    )
    sufficient_stock_rows.sort(
        key=lambda item: (item["proveedor"], item["sucursal_id"], item["producto_id"], item["periodo"])
    )

    motivo_counts = dict(sorted(Counter(row["motivo"] for row in unmatched_rows).items()))
    effective_cutoff = default_cutoff or (sorted(observed_cutoffs)[0] if len(observed_cutoffs) == 1 else ", ".join(sorted(observed_cutoffs)))
    total_order_lines = sum(len(rows) for rows in orders_by_provider.values())
    total_units = sum(int(row["cantidad_sugerida"]) for rows in orders_by_provider.values() for row in rows)

    summary = {
        "run_id": config.run_id,
        "version_corrida": config.compras_version,
        "fecha_corte": effective_cutoff,
        "es_fixture": config.es_fixture,
        "fuente_pronostico": _display_source_path(config.pronostico_csv),
        "series_evaluadas": series_evaluated,
        "proveedores_con_orden": len(orders_by_provider),
        "ordenes_generadas": total_order_lines,
        "total_unidades_pedidas": total_units,
        "omitidas_inventario_suficiente": len(sufficient_stock_rows),
        "filas_sin_correspondencia": len(unmatched_rows),
        "motivos_sin_correspondencia": motivo_counts,
        "detalle_inventario_suficiente": sufficient_stock_rows,
    }

    return PurchaseResult(
        orders_by_provider=dict(sorted(orders_by_provider.items())),
        unmatched_rows=unmatched_rows,
        sufficient_stock_rows=sufficient_stock_rows,
        summary=summary,
    )
