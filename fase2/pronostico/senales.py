"""Señales opcionales con fecha de disponibilidad auditada para cada registro."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

import numpy as np
import pandas as pd

from .data import _normal_region


class SenalesDisponibles:
    """Solo usa versiones cuya disponibilidad fue documentada por el responsable."""

    def __init__(self, tablas, ruta):
        auditoria = pd.read_csv(ruta, dtype={"fuente": str})
        columnas = {"fuente", "id", "disponible_desde"}
        if not columnas.issubset(auditoria.columns):
            raise ValueError("La auditoría de señales requiere fuente,id,disponible_desde")
        if auditoria[list(columnas)].isna().any().any() or auditoria.duplicated(["fuente", "id"]).any():
            raise ValueError("La auditoría de señales tiene valores vacíos o claves duplicadas")
        fuentes = {"promocion", "evento", "epidemiologia"}
        ids = pd.to_numeric(auditoria["id"], errors="raise")
        if not auditoria["fuente"].isin(fuentes).all() or not ((ids > 0) & (ids % 1 == 0)).all():
            raise ValueError("La auditoría de señales contiene fuentes o identificadores inválidos")
        auditoria["id"] = ids.astype(int)
        if auditoria.duplicated(["fuente", "id"]).any():
            raise ValueError("La auditoría de señales repite una clave normalizada")
        auditoria["disponible_desde"] = pd.to_datetime(auditoria["disponible_desde"], errors="raise").dt.date
        fechas = {(r.fuente, int(r.id)): r.disponible_desde for r in auditoria.itertuples(index=False)}
        existentes = {"promocion": "promocion_id", "evento": "evento_id", "epidemiologia": "reporte_id"}
        ids_existentes = {f: set(tablas[f][col]) for f, col in existentes.items()}
        for fuente, identificador in fechas:
            if identificador not in ids_existentes[fuente]:
                raise ValueError(f"La auditoría referencia un registro inexistente de {fuente}")
        self.promos, self.eventos, self.epi = defaultdict(list), defaultdict(list), defaultdict(list)
        for fuente, tabla, id_col in (("promocion", "promocion", "promocion_id"),
                                       ("evento", "evento", "evento_id"),
                                       ("epidemiologia", "epidemiologia", "reporte_id")):
            for row in tablas[tabla].to_dict("records"):
                disponible = fechas.get((fuente, int(row[id_col])))
                if disponible is None:
                    continue
                row["_disponible"] = disponible
                if fuente == "promocion":
                    key = ("producto", int(row["producto_id"])) if pd.notna(row["producto_id"]) else ("categoria", str(row["categoria"]).casefold())
                    self.promos[key].append(row)
                elif fuente == "evento":
                    self.eventos[int(row["sucursal_id"])].append(row)
                else:
                    self.epi[_normal_region(row["region"])].append(row)

    def variables(self, producto, sucursal, categoria, region, origen, objetivo):
        fin_origen, fin_objetivo = origen + timedelta(days=6), objetivo + timedelta(days=6)
        descuentos = []
        for r in self.promos[("producto", int(producto))] + self.promos[("categoria", str(categoria).casefold())]:
            if (r["_disponible"] <= fin_origen and
                    (pd.isna(r["sucursal_id"]) or int(r["sucursal_id"]) == int(sucursal)) and
                    pd.Timestamp(r["fecha_inicio"]).date() <= fin_objetivo and
                    pd.Timestamp(r["fecha_fin"]).date() >= objetivo):
                descuentos.append(float(r["descuento_pct"]))
        eventos = [r for r in self.eventos[int(sucursal)]
                   if r["_disponible"] <= fin_origen and pd.Timestamp(r["fecha_inicio"]).date() <= fin_objetivo
                   and (pd.isna(r["fecha_fin"]) or pd.Timestamp(r["fecha_fin"]).date() >= objetivo)]
        epidemia = [r for r in self.epi[_normal_region(region)] if r["_disponible"] <= fin_origen
                    and pd.Timestamp(r["semana_inicio"]).date() <= origen]
        ultimo = max(epidemia, key=lambda r: (pd.Timestamp(r["semana_inicio"]), r["_disponible"])) if epidemia else None
        return {
            "descuento_promocion_objetivo_conocido": max(descuentos) if descuentos else np.nan,
            "cierre_objetivo_conocido": float(any(r["tipo"] == "cierre_temporal" for r in eventos)) if eventos else np.nan,
            "casos_ira_ultimo_reporte_conocido": float(ultimo["casos_ira"]) if ultimo else np.nan,
        }
