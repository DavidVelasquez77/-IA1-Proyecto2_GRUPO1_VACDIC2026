"""Hipótesis de quiebre sustentadas en evidencia retrospectiva por ámbito y periodo."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
import json
import statistics
import unicodedata

import pandas as pd


def _normal(valor):
    if valor is None or pd.isna(valor):
        return ""
    texto = unicodedata.normalize("NFKD", str(valor))
    return " ".join("".join(c for c in texto if not unicodedata.combining(c)).casefold().split())


def _fecha(valor):
    return None if valor is None or pd.isna(valor) else pd.Timestamp(valor).date()


def explicar_quiebres(alertas, panel, tablas):
    """Conserva la alerta aunque no haya evidencia suficiente para atribuirle una causa."""
    if alertas.empty:
        return alertas.assign(tipo_quiebre=pd.Series(dtype=str), evidencia_causal=pd.Series(dtype=str))
    productos = panel.drop_duplicates("producto_id").set_index("producto_id")
    ramas = panel.drop_duplicates("sucursal_id").set_index("sucursal_id")
    promos = defaultdict(list)
    for r in tablas["promocion"].to_dict("records"):
        inicio, fin = _fecha(r["fecha_inicio"]), _fecha(r["fecha_fin"])
        if inicio and fin and float(r["descuento_pct"] or 0) > 0:
            promos[(inicio, fin)].append(r)
    eventos = defaultdict(list)
    for r in tablas["evento"].to_dict("records"):
        if _fecha(r["fecha_inicio"]):
            eventos[int(r["sucursal_id"])].append(r)
    abastecimiento = defaultdict(list)
    for r in tablas["abastecimiento"].to_dict("records"):
        abastecimiento[(int(r["producto_id"]), int(r["sucursal_id"]))].append(r)
    inventario = defaultdict(list)
    for r in tablas["inventario"].to_dict("records"):
        inventario[(int(r["producto_id"]), int(r["sucursal_id"]))].append(r)
    epi = defaultdict(list)
    for r in tablas["epidemiologia"].to_dict("records"):
        if _fecha(r["semana_inicio"]):
            epi[_normal(r["region"])].append(r)
    series = {(int(p), int(s)): g for (p, s), g in panel.groupby(["producto_id", "sucursal_id"])}
    from .decisions import _normalize_active
    pares = defaultdict(list)
    dimension = panel.drop_duplicates(["producto_id", "sucursal_id"]).copy()
    dimension["_activo"] = dimension["principio_activo"].map(_normalize_active)
    for (_, sucursal), grupo in dimension.dropna(subset=["_activo"]).groupby(["_activo", "sucursal_id"]):
        for fila in grupo.itertuples(index=False):
            tipo = _normal(fila.tipo_laboratorio)
            opuesto = {"marca": "generico", "generico": "marca"}.get(tipo)
            if opuesto:
                pares[(int(fila.producto_id), int(sucursal))] = [
                    int(r.producto_id) for r in grupo.itertuples(index=False) if _normal(r.tipo_laboratorio) == opuesto
                ]
    branch_series = panel[panel["demand_eligible"].astype(bool)].groupby(
        ["sucursal_id", "week_start"])["units"].sum()
    results = []
    for a in alertas.to_dict("records"):
        p, s = int(a["producto_id"]), int(a["sucursal_id"])
        semana = _fecha(a["semana_inicio"])
        fin = semana + timedelta(days=6)
        meta = productos.loc[p]
        region = _normal(ramas.loc[s]["region"])
        delta = float(a["delta_unidades"])
        evidence = []
        tipos = []
        base = {"delta_unidades": delta, "delta_importe_neto": a.get("delta_importe_neto")}
        for (inicio, termino), registros in promos.items():
            if inicio > fin or termino < semana:
                continue
            for r in registros:
                producto = r["producto_id"]
                coincide = (int(producto) == p if pd.notna(producto) else
                            bool(_normal(r["categoria"])) and _normal(r["categoria"]) == _normal(meta["categoria"]))
                if coincide and (pd.isna(r["sucursal_id"]) or int(r["sucursal_id"]) == s):
                    tipos.append("promocion")
                    evidence.append({"fuente": "promocion", "id": int(r["promocion_id"]),
                                     "inicio": inicio, "fin": termino, "descuento_pct": r["descuento_pct"], **base})
        if delta > 0 and _normal(meta["categoria"]) in {"antigripal", "antigripales", "analgesico", "analgesicos"}:
            actual = [r for r in epi[region] if _fecha(r["semana_inicio"]) == semana]
            previos = [float(r["casos_ira"]) for r in epi[region]
                       if semana - timedelta(weeks=4) <= _fecha(r["semana_inicio"]) < semana]
            if len(actual) == 1 and previos:
                referencia = statistics.median(previos)
                if float(actual[0]["casos_ira"]) > referencia:
                    tipos.append("brote_regional")
                    evidence.append({"fuente": "reporte_epidemiologico", "id": int(actual[0]["reporte_id"]),
                                     "region": region, "casos": float(actual[0]["casos_ira"]),
                                     "mediana_previa": referencia, **base})
        for r in eventos[s]:
            inicio, termino = _fecha(r["fecha_inicio"]), _fecha(r["fecha_fin"])
            if inicio <= fin and (termino is None or termino >= semana):
                actual = branch_series.get((s, semana))
                previos = [float(branch_series.get((s, semana - timedelta(weeks=i))))
                           for i in range(1, 5) if (s, semana - timedelta(weeks=i)) in branch_series.index]
                if actual is not None and previos:
                    referencia = statistics.median(previos)
                    if float(actual) != referencia:
                        tipos.append("evento_sucursal")
                        evidence.append({"fuente": "evento_sucursal", "id": int(r["evento_id"]),
                                         "tipo": r["tipo"], "inicio": inicio, "fin": termino,
                                         "unidades_sucursal": float(actual), "referencia_sucursal": referencia, **base})
        for otro in pares[(p, s)]:
            otra = series[(otro, s)]
            otra = otra[otra["demand_eligible"].astype(bool) & otra["units"].notna()]
            actual = otra[otra["week_start"] == semana]["units"]
            anteriores = otra[(otra["week_start"] >= semana - timedelta(weeks=8)) &
                              (otra["week_start"] < semana)]["units"]
            if len(actual) and len(anteriores) >= 4:
                referencia = float(anteriores.median())
                cambio = float(actual.iloc[0]) - referencia
                if delta * cambio < 0:
                    tipos.append("posible_sustitucion_marca_generico")
                    evidence.append({"fuente": "venta_producto", "producto_comparable": otro,
                                     "principio_activo": str(meta["principio_activo"]),
                                     "unidades_comparable": float(actual.iloc[0]),
                                     "referencia_comparable": referencia, **base})
        if delta < 0 and _normal(meta.get("tipo_laboratorio")) == "marca":
            for r in abastecimiento[(p, s)]:
                entrega = _fecha(r["fecha_entrega"])
                if (entrega and semana <= entrega <= fin and pd.notna(r["cantidad_pedida"]) and
                        pd.notna(r["cantidad_entregada"]) and float(r["cantidad_entregada"]) < float(r["cantidad_pedida"])):
                    tipos.append("desabasto")
                    evidence.append({"fuente": "abastecimiento", "id": int(r["abastecimiento_id"]),
                                     "pedido": r["cantidad_pedida"], "entregado": r["cantidad_entregada"], **base})
            for r in inventario[(p, s)]:
                fecha = _fecha(r["fecha"])
                if fecha and semana <= fecha <= fin and float(r["existencias"]) == 0:
                    tipos.append("desabasto")
                    evidence.append({"fuente": "inventario", "id": int(r["inventario_id"]),
                                     "fecha": fecha, "existencias": 0, **base})
        a["tipo_quiebre"] = "|".join(dict.fromkeys(tipos)) or "sin_causa_confirmada"
        a["evidencia_causal"] = json.dumps(evidence, ensure_ascii=False, default=str)
        a["explicacion_tentativa"] = (
            "Hipótesis respaldada por coincidencia de ámbito y periodo: " + a["tipo_quiebre"] +
            ". Revisar evidencia; la coincidencia no demuestra causalidad."
            if evidence else "Causa no confirmada. No hay evidencia específica suficiente para atribuir esta alerta."
        )
        results.append(a)
    return pd.DataFrame(results)
