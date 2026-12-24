"""Extracción sin PII, cálculo determinista de 11 variables al corte y cortes temporales sin fuga."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import ChurnConfig, ConfigError

FEATURE_NAMES: tuple[str, ...] = (
    "recencia_dias",
    "frecuencia_90d",
    "monto_90d",
    "ticket_promedio_90d",
    "tendencia_monto_90d",
    "tendencia_frecuencia_90d",
    "frecuencia_historica",
    "antiguedad_dias",
    "pct_uso_descuento_90d",
    "categorias_distintas_90d",
    "afiliado_lealtad",
)

FORBIDDEN_PII_COLUMNS = frozenset({"nombre", "correo", "fecha_nacimiento", "municipio"})


@dataclass
class TemporalSplits:
    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame
    prod: pd.DataFrame
    train_cutoffs: list[date]
    val_cutoff: date
    test_cutoff: date
    prod_cutoff: date
    min_observed_date: date
    max_observed_date: date
    audit: dict[str, Any]
    cutoff_summary: list[dict[str, Any]]


def _as_date(value: Any) -> date | None:
    if value is None or (isinstance(value, float) and np.isnan(value)) or pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, date):
        return value
    return pd.Timestamp(value).date()


def read_tables(config: ChurnConfig) -> dict[str, pd.DataFrame]:
    """Lee únicamente columnas analíticas (sin PII) desde PostgreSQL READ ONLY o CSVs limpios."""
    if config.source_mode == "csv":
        if config.csv_dir is None or not config.csv_dir.is_dir():
            raise ConfigError(f"No existe la carpeta de CSV limpios: {config.csv_dir}")
        venta = pd.read_csv(config.csv_dir / "venta.csv")
        detalle = pd.read_csv(config.csv_dir / "detalle_venta.csv")
        producto = pd.read_csv(config.csv_dir / "producto.csv")
        cliente = pd.read_csv(config.csv_dir / "cliente.csv")
        sucursal = pd.read_csv(config.csv_dir / "sucursal.csv")
        # Nunca propagar columnas PII incluso si existen en el CSV de limpieza.
        cliente_cols = [c for c in ("cliente_id", "afiliado_lealtad", "fecha_registro") if c in cliente.columns]
        return {
            "venta": venta[[c for c in ("venta_id", "fecha", "sucursal_id", "cliente_id", "total") if c in venta.columns]].copy(),
            "detalle_venta": detalle[[c for c in ("detalle_id", "venta_id", "producto_id", "cantidad", "precio_unitario", "descuento") if c in detalle.columns]].copy(),
            "producto": producto[[c for c in ("producto_id", "categoria", "principio_activo") if c in producto.columns]].copy(),
            "cliente": cliente[cliente_cols].copy(),
            "sucursal": sucursal[[c for c in ("sucursal_id", "nombre", "region") if c in sucursal.columns]].copy(),
        }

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

                # Si las vistas de solo lectura (db/roles.sql) son visibles para el rol actual
                # (ej. robotin_gerente), se usan primero; si no, se leen las tablas base sin PII.
                required_views = {
                    "vw_ventas_resumen",
                    "vw_detalle_ventas",
                    "vw_catalogo_farmaceutico",
                    "vw_clientes_analisis",
                    "vw_sucursales_publicas",
                }
                cur.execute(
                    "SELECT table_name FROM information_schema.views "
                    "WHERE table_schema = %s AND table_name = ANY(%s)",
                    (config.schema, list(required_views)),
                )
                available_views = {row["table_name"] for row in cur.fetchall()}
                if required_views.issubset(available_views):
                    return {
                        "venta": fetch(f"SELECT venta_id, fecha, sucursal_id, cliente_id, total FROM {schema}.vw_ventas_resumen ORDER BY venta_id"),
                        "detalle_venta": fetch(f"SELECT detalle_id, venta_id, producto_id, cantidad, precio_unitario, descuento FROM {schema}.vw_detalle_ventas ORDER BY detalle_id"),
                        "producto": fetch(f"SELECT producto_id, categoria, principio_activo FROM {schema}.vw_catalogo_farmaceutico ORDER BY producto_id"),
                        # Separación estricta de PII: nunca seleccionamos nombre, correo, fecha_nacimiento ni municipio.
                        "cliente": fetch(f"SELECT cliente_id, afiliado_lealtad, fecha_registro FROM {schema}.vw_clientes_analisis ORDER BY cliente_id"),
                        "sucursal": fetch(f"SELECT sucursal_id, nombre, region FROM {schema}.vw_sucursales_publicas ORDER BY sucursal_id"),
                    }

                return {
                    "venta": fetch(f"SELECT venta_id, fecha, sucursal_id, cliente_id, total FROM {schema}.venta ORDER BY venta_id"),
                    "detalle_venta": fetch(f"SELECT detalle_id, venta_id, producto_id, cantidad, precio_unitario, descuento FROM {schema}.detalle_venta ORDER BY detalle_id"),
                    "producto": fetch(f"SELECT producto_id, categoria, principio_activo FROM {schema}.producto ORDER BY producto_id"),
                    # Separación estricta de PII: nunca seleccionamos nombre, correo, fecha_nacimiento ni municipio.
                    "cliente": fetch(f"SELECT cliente_id, afiliado_lealtad, fecha_registro FROM {schema}.cliente ORDER BY cliente_id"),
                    "sucursal": fetch(f"SELECT sucursal_id, nombre, region FROM {schema}.sucursal ORDER BY sucursal_id"),
                }
    except Exception as exc:  # noqa: BLE001 - nunca filtrar cadena de conexión
        raise RuntimeError(f"No se pudo leer el esquema '{config.schema}' en PostgreSQL ({type(exc).__name__}).") from None


def _normalize_tables(tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Une líneas de venta con producto/sucursal/cliente y excluye ventas anónimas."""
    venta = tables["venta"].copy()
    detalle = tables["detalle_venta"].copy()
    producto = tables["producto"].copy()
    cliente = tables["cliente"].copy()
    sucursal = tables["sucursal"].copy()

    # Garantía explícita: ninguna columna PII se propaga.
    for col in FORBIDDEN_PII_COLUMNS:
        if col in cliente.columns:
            cliente = cliente.drop(columns=[col])

    if venta.empty or detalle.empty:
        raise ValueError("Las tablas venta y detalle_venta están vacías.")

    venta["fecha_dt"] = pd.to_datetime(venta["fecha"]).dt.date
    venta["cliente_id_num"] = pd.to_numeric(venta["cliente_id"], errors="coerce")
    total_ventas = int(len(venta))
    ventas_anonimas = int(venta["cliente_id_num"].isna().sum())
    venta_id = venta.loc[venta["cliente_id_num"].notna()].copy()
    venta_id["cliente_id"] = venta_id["cliente_id_num"].astype(int)
    venta_id = venta_id.drop(columns=["cliente_id_num"])

    cliente["cliente_id"] = pd.to_numeric(cliente["cliente_id"], errors="raise").astype(int)
    if "fecha_registro" in cliente.columns:
        cliente["fecha_registro_dt"] = pd.to_datetime(cliente["fecha_registro"], errors="coerce").dt.date
    else:
        cliente["fecha_registro_dt"] = None
    if "afiliado_lealtad" in cliente.columns:
        cliente["afiliado_bool"] = cliente["afiliado_lealtad"].map(
            lambda v: True if str(v).strip().lower() in {"true", "1", "t", "si", "sí", "yes"} else (False if pd.notna(v) else False)
        )
    else:
        cliente["afiliado_bool"] = False

    lines = detalle.merge(
        venta_id[["venta_id", "cliente_id", "fecha_dt", "sucursal_id"]],
        on="venta_id",
        how="inner",
        validate="many_to_one",
    )
    lines = lines.merge(
        producto[["producto_id", "categoria"]],
        on="producto_id",
        how="left",
        validate="many_to_one",
    )
    if not sucursal.empty and "sucursal_id" in sucursal.columns:
        suc_names = sucursal[["sucursal_id", "nombre"]].rename(columns={"nombre": "sucursal_nombre"})
        lines = lines.merge(suc_names, on="sucursal_id", how="left", validate="many_to_one")
    else:
        lines["sucursal_nombre"] = ""

    lines["cantidad"] = pd.to_numeric(lines["cantidad"], errors="coerce").fillna(0.0).astype(float)
    lines["precio_unitario"] = pd.to_numeric(lines["precio_unitario"], errors="coerce").fillna(0.0).astype(float)
    lines["descuento"] = pd.to_numeric(lines["descuento"], errors="coerce").fillna(0.0).astype(float)
    lines["importe_neto"] = lines["cantidad"] * lines["precio_unitario"] * (1.0 - lines["descuento"] / 100.0)
    lines["categoria"] = lines["categoria"].fillna("").astype(str)
    lines["sucursal_nombre"] = lines["sucursal_nombre"].fillna("").astype(str)

    min_obs = min(venta["fecha_dt"])
    max_obs = max(venta["fecha_dt"])
    audit = {
        "total_ventas": total_ventas,
        "ventas_anonimas_excluidas": ventas_anonimas,
        "ventas_identificadas": int(len(venta_id)),
        "clientes_catalogo": int(len(cliente)),
        "clientes_con_compra_identificada": int(venta_id["cliente_id"].nunique()),
        "fecha_min_venta": min_obs.isoformat(),
        "fecha_max_venta": max_obs.isoformat(),
    }
    return lines, cliente, audit


def _resolve_mode_deterministic(series_vals: list[tuple[date, str]]) -> str:
    """Desempate determinista: mayor frecuencia, compra más reciente, orden alfabético ascendente."""
    counts: dict[str, list[Any]] = {}
    for dt, label in series_vals:
        if not label:
            continue
        if label not in counts:
            counts[label] = [0, dt]
        counts[label][0] += 1
        if dt > counts[label][1]:
            counts[label][1] = dt
    if not counts:
        return "sin_datos"
    return sorted(counts.items(), key=lambda item: (-item[1][0], -item[1][1].toordinal(), item[0]))[0][0]


def compute_features_at_cutoff(
    tables: dict[str, pd.DataFrame],
    cutoff_date: date,
    window_days: int = 90,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Calcula exactamente las 11 variables al corte (<= cutoff_date), idénticas a TypeScript."""
    lines, cliente, base_audit = _normalize_tables(tables)
    half_window = window_days // 2
    start_w = cutoff_date - timedelta(days=window_days)
    start_half = cutoff_date - timedelta(days=half_window)

    # Regla estricta anti-fuga: solo filas con fecha <= cutoff_date.
    hist = lines.loc[lines["fecha_dt"] <= cutoff_date]
    meta_by_client = cliente.set_index("cliente_id")

    ineligible_not_registered = 0
    ineligible_no_history = 0
    rows: list[dict[str, Any]] = []

    grouped = hist.groupby("cliente_id", sort=True)
    hist_clients = set(grouped.groups.keys())

    for cid in sorted(meta_by_client.index.tolist()):
        c_row = meta_by_client.loc[cid]
        reg_dt = _as_date(c_row.get("fecha_registro_dt"))
        if reg_dt is not None and reg_dt > cutoff_date:
            ineligible_not_registered += 1
            continue
        if cid not in hist_clients:
            ineligible_no_history += 1
            continue

        grp = grouped.get_group(cid)
        max_dt = grp["fecha_dt"].max()
        recencia_dias = float(max(0, (cutoff_date - max_dt).days))
        freq_hist = float(grp["venta_id"].nunique())

        in_w = grp.loc[(grp["fecha_dt"] > start_w) & (grp["fecha_dt"] <= cutoff_date)]
        if in_w.empty:
            freq_90 = 0.0
            monto_90 = 0.0
            ticket_90 = 0.0
            tendencia_monto = 0.0
            tendencia_freq = 0.0
            pct_desc_90 = 0.0
            cats_90 = 0.0
        else:
            freq_90 = float(in_w["venta_id"].nunique())
            monto_90 = float(in_w["importe_neto"].sum())
            ticket_90 = float(monto_90 / freq_90) if freq_90 > 0 else 0.0

            ult_45 = in_w.loc[in_w["fecha_dt"] > start_half]
            prev_45 = in_w.loc[in_w["fecha_dt"] <= start_half]
            monto_ult = float(ult_45["importe_neto"].sum()) if not ult_45.empty else 0.0
            monto_prev = float(prev_45["importe_neto"].sum()) if not prev_45.empty else 0.0
            tendencia_monto = float((monto_ult - monto_prev) / (monto_prev + 1.0))

            f_ult = float(ult_45["venta_id"].nunique()) if not ult_45.empty else 0.0
            f_prev = float(prev_45["venta_id"].nunique()) if not prev_45.empty else 0.0
            tendencia_freq = float(f_ult - f_prev)

            lineas_90 = len(in_w)
            lineas_desc_90 = int((in_w["descuento"] > 0).sum())
            pct_desc_90 = float(lineas_desc_90 / lineas_90) if lineas_90 > 0 else 0.0
            cats_90 = float(in_w.loc[in_w["categoria"] != "", "categoria"].nunique())

        antiguedad = float(max(0, (cutoff_date - reg_dt).days)) if reg_dt is not None else float("nan")
        afiliado = 1.0 if bool(c_row.get("afiliado_bool", False)) else 0.0

        # Contexto comercial calculado SOLO con historial <= cutoff_date (no entra a X).
        cat_pref = _resolve_mode_deterministic(list(zip(grp["fecha_dt"], grp["categoria"])))
        suc_hab = _resolve_mode_deterministic(list(zip(grp["fecha_dt"], grp["sucursal_nombre"])))

        rows.append({
            "cliente_id": int(cid),
            "fecha_corte": cutoff_date.isoformat(),
            "recencia_dias": recencia_dias,
            "frecuencia_90d": freq_90,
            "monto_90d": monto_90,
            "ticket_promedio_90d": ticket_90,
            "tendencia_monto_90d": tendencia_monto,
            "tendencia_frecuencia_90d": tendencia_freq,
            "frecuencia_historica": freq_hist,
            "antiguedad_dias": antiguedad,
            "pct_uso_descuento_90d": pct_desc_90,
            "categorias_distintas_90d": cats_90,
            "afiliado_lealtad": afiliado,
            "categoria_preferida": cat_pref,
            "sucursal_habitual": suc_hab,
        })

    df = pd.DataFrame(rows)
    cutoff_audit = {
        **base_audit,
        "fecha_corte": cutoff_date.isoformat(),
        "clientes_elegibles": int(len(df)),
        "clientes_no_registrados_al_corte": ineligible_not_registered,
        "clientes_sin_compra_previa": ineligible_no_history,
    }
    return df, cutoff_audit


def build_dataset_for_cutoff(
    tables: dict[str, pd.DataFrame],
    cutoff_date: date,
    *,
    horizon_days: int = 60,
    window_days: int = 90,
    max_observed_date: date | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Construye X (<= cutoff) + etiqueta abandono en (cutoff, cutoff + horizon_days]."""
    venta = tables["venta"].copy()
    venta["fecha_dt"] = pd.to_datetime(venta["fecha"]).dt.date
    obs_max = max_observed_date or max(venta["fecha_dt"])
    horizon_end = cutoff_date + timedelta(days=horizon_days)
    if horizon_end > obs_max:
        raise ValueError(
            f"Corte {cutoff_date.isoformat()} incompleto: requiere observar hasta "
            f"{horizon_end.isoformat()}, pero los datos llegan a {obs_max.isoformat()}."
        )

    feat_df, audit = compute_features_at_cutoff(tables, cutoff_date, window_days=window_days)
    if feat_df.empty:
        feat_df["abandono"] = pd.Series(dtype=int)
        return feat_df, audit

    # Futuro exclusivamente para la etiqueta (prohibido entrar a variables).
    ident = venta.loc[pd.to_numeric(venta["cliente_id"], errors="coerce").notna()].copy()
    ident["cliente_id"] = pd.to_numeric(ident["cliente_id"]).astype(int)
    future = ident.loc[(ident["fecha_dt"] > cutoff_date) & (ident["fecha_dt"] <= horizon_end)]
    returning_clients = set(future["cliente_id"].unique().tolist())

    feat_df["abandono"] = feat_df["cliente_id"].map(lambda cid: 0 if cid in returning_clients else 1).astype(int)
    audit["tasa_abandono"] = round(float(feat_df["abandono"].mean()), 4)
    audit["abandonos"] = int(feat_df["abandono"].sum())
    audit["activos"] = int(len(feat_df) - audit["abandonos"])
    audit["fin_ventana_etiqueta"] = horizon_end.isoformat()
    return feat_df, audit


def resolve_cutoffs(
    config: ChurnConfig,
    min_date: date,
    max_date: date,
    *,
    operational_max_date: date | None = None,
) -> tuple[list[date], date, date, date, list[str]]:
    """Resuelve o valida cortes cronológicos estrictamente separados por horizonte."""
    h = timedelta(days=config.horizon_days)
    operational_max = operational_max_date or max_date
    w = timedelta(days=config.feature_window_days)
    earliest = min_date + w
    latest_labeled = max_date - h
    discarded: list[str] = []

    if latest_labeled < earliest:
        raise ConfigError(
            f"Cobertura insuficiente ({min_date} .. {max_date}) para ventana {config.feature_window_days}d "
            f"y horizonte {config.horizon_days}d."
        )

    if config.cutoffs_mode == "explicit":
        if not config.train_cutoffs or config.val_cutoff is None or config.test_cutoff is None:
            raise ConfigError(
                "cortes.modo=explicit exige definir entrenamiento, validacion y prueba."
            )
        val_c = config.val_cutoff
        test_c = config.test_cutoff
        train_cs: list[date] = []
        for c in sorted(set(config.train_cutoffs)):
            if c + h > max_date:
                discarded.append(f"{c.isoformat()} (etiqueta incompleta > {max_date.isoformat()})")
                continue
            if c + h > val_c:
                raise ConfigError(
                    f"Fuga temporal: corte de entrenamiento {c} + {config.horizon_days}d > validación {val_c}."
                )
            train_cs.append(c)
        if not train_cs:
            raise ConfigError("No quedaron cortes de entrenamiento válidos tras validar observabilidad.")
        if val_c + h > test_c:
            raise ConfigError(
                f"Fuga temporal: corte de validación {val_c} + {config.horizon_days}d > prueba {test_c}."
            )
        if test_c + h > max_date:
            raise ConfigError(
                f"Corte de prueba {test_c} incompleto: requiere {test_c + h} <= {max_date}."
            )
        prod_c = min(config.prod_cutoff or config.cutoff, operational_max)
        if prod_c < val_c + h:
            raise ConfigError("El corte operativo precede al fin de las etiquetas de validación.")
        return train_cs, val_c, test_c, prod_c, discarded

    # Modo automático: cortes hacia atrás desde T_max garantizando separación exacta >= H.
    test_c = latest_labeled
    val_c = test_c - h
    train_end = val_c - h
    if train_end < earliest:
        raise ConfigError(
            f"Cobertura insuficiente para separar train, val y test con horizonte {config.horizon_days}d "
            f"({min_date} .. {max_date})."
        )
    step = timedelta(days=config.cutoff_step_days)
    train_cs_rev: list[date] = []
    cur = train_end
    while cur >= earliest:
        train_cs_rev.append(cur)
        cur -= step
    train_cs = sorted(train_cs_rev)

    # Registrar explícitamente que fechas posteriores a latest_labeled quedan descartadas para etiquetas.
    if config.cutoff > latest_labeled:
        discarded.append(
            f"{config.cutoff.isoformat()} (etiqueta futura incompleta; solo elegible para inferencia operativa)"
        )
    prod_c = min(config.prod_cutoff or config.cutoff, operational_max)
    if prod_c < val_c + h:
        raise ConfigError("El corte operativo precede al fin de las etiquetas de validación.")
    return train_cs, val_c, test_c, prod_c, discarded


def build_temporal_splits(
    tables: dict[str, pd.DataFrame],
    config: ChurnConfig,
) -> TemporalSplits:
    """Construye particiones train / val / test / prod estrictamente cronológicas."""
    _, _, base_audit = _normalize_tables(tables)
    min_date = date.fromisoformat(base_audit["fecha_min_venta"])
    max_date = config.max_observed_date or date.fromisoformat(base_audit["fecha_max_venta"])
    # La fecha configurada delimita lo observable en esta corrida, incluso si
    # la base contiene ventas posteriores.
    effective_max = min(max_date, config.cutoff, date.fromisoformat(base_audit["fecha_max_venta"]))

    # La última venta no tiene por qué ocurrir el día del corte. La cobertura
    # declarada limita la fecha operativa cuando se conoce.
    operational_max = min(config.cutoff, config.max_observed_date or config.cutoff)
    train_cs, val_c, test_c, prod_c, discarded = resolve_cutoffs(
        config, min_date, effective_max, operational_max_date=operational_max,
    )

    cutoff_summary: list[dict[str, Any]] = []
    train_frames: list[pd.DataFrame] = []
    for c in train_cs:
        df_c, aud_c = build_dataset_for_cutoff(
            tables, c,
            horizon_days=config.horizon_days,
            window_days=config.feature_window_days,
            max_observed_date=effective_max,
        )
        train_frames.append(df_c)
        cutoff_summary.append({
            "particion": "train",
            "fecha_corte": c.isoformat(),
            "fin_ventana_etiqueta": aud_c["fin_ventana_etiqueta"],
            "clientes_elegibles": aud_c["clientes_elegibles"],
            "clientes_sin_compra_previa": aud_c["clientes_sin_compra_previa"],
            "clientes_no_registrados": aud_c["clientes_no_registrados_al_corte"],
            "abandonos": aud_c["abandonos"],
            "activos": aud_c["activos"],
            "tasa_abandono": aud_c["tasa_abandono"],
        })

    train_df = pd.concat(train_frames, ignore_index=True) if train_frames else pd.DataFrame()
    val_df, val_aud = build_dataset_for_cutoff(
        tables, val_c,
        horizon_days=config.horizon_days,
        window_days=config.feature_window_days,
        max_observed_date=effective_max,
    )
    cutoff_summary.append({
        "particion": "val",
        "fecha_corte": val_c.isoformat(),
        "fin_ventana_etiqueta": val_aud["fin_ventana_etiqueta"],
        "clientes_elegibles": val_aud["clientes_elegibles"],
        "clientes_sin_compra_previa": val_aud["clientes_sin_compra_previa"],
        "clientes_no_registrados": val_aud["clientes_no_registrados_al_corte"],
        "abandonos": val_aud["abandonos"],
        "activos": val_aud["activos"],
        "tasa_abandono": val_aud["tasa_abandono"],
    })

    test_df, test_aud = build_dataset_for_cutoff(
        tables, test_c,
        horizon_days=config.horizon_days,
        window_days=config.feature_window_days,
        max_observed_date=effective_max,
    )
    cutoff_summary.append({
        "particion": "test",
        "fecha_corte": test_c.isoformat(),
        "fin_ventana_etiqueta": test_aud["fin_ventana_etiqueta"],
        "clientes_elegibles": test_aud["clientes_elegibles"],
        "clientes_sin_compra_previa": test_aud["clientes_sin_compra_previa"],
        "clientes_no_registrados": test_aud["clientes_no_registrados_al_corte"],
        "abandonos": test_aud["abandonos"],
        "activos": test_aud["activos"],
        "tasa_abandono": test_aud["tasa_abandono"],
    })

    prod_df, prod_aud = compute_features_at_cutoff(
        tables, prod_c, window_days=config.feature_window_days,
    )
    cutoff_summary.append({
        "particion": "produccion",
        "fecha_corte": prod_c.isoformat(),
        "fin_ventana_etiqueta": None,
        "clientes_elegibles": prod_aud["clientes_elegibles"],
        "clientes_sin_compra_previa": prod_aud["clientes_sin_compra_previa"],
        "clientes_no_registrados": prod_aud["clientes_no_registrados_al_corte"],
        "abandonos": None,
        "activos": None,
        "tasa_abandono": None,
    })

    audit = {
        **base_audit,
        "cortes_descartados_incompletos": discarded,
        "train_rows": int(len(train_df)),
        "train_tasa_abandono": round(float(train_df["abandono"].mean()), 4) if not train_df.empty else None,
        "val_rows": int(len(val_df)),
        "val_tasa_abandono": val_aud["tasa_abandono"],
        "test_rows": int(len(test_df)),
        "test_tasa_abandono": test_aud["tasa_abandono"],
        "prod_rows": int(len(prod_df)),
        "clientes_sin_compra_previa_en_prod": prod_aud["clientes_sin_compra_previa"],
    }
    return TemporalSplits(
        train=train_df,
        val=val_df,
        test=test_df,
        prod=prod_df,
        train_cutoffs=train_cs,
        val_cutoff=val_c,
        test_cutoff=test_c,
        prod_cutoff=prod_c,
        min_observed_date=min_date,
        max_observed_date=effective_max,
        audit=audit,
        cutoff_summary=cutoff_summary,
    )
