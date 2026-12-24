"""Datos sintéticos deterministas para reproducir el módulo 11 sin credenciales."""

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


def write_demo_csvs(directory: Path, seed: int = 19) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    start, end = date(2025, 1, 1), date(2026, 11, 30)
    clients, sales, details = [], [], []
    sale_id = 1
    for cid in range(1, 61):
        registered = start + timedelta(days=cid % 25)
        clients.append({
            "cliente_id": cid, "fecha_registro": registered.isoformat(),
            "afiliado_lealtad": cid % 2 == 0,
        })
        # Algunos clientes dejan de comprar en fechas distintas.
        last_day = min(end, start + timedelta(days=240 + cid * 9)) if cid % 3 == 0 else end
        day = registered + timedelta(days=2)
        while day <= last_day:
            product = int(rng.integers(1, 4))
            discount = 10.0 if rng.random() < 0.3 else 0.0
            price = float(30 + product * 10)
            sales.append({
                "venta_id": sale_id, "fecha": day.isoformat(),
                "sucursal_id": 1 + cid % 2, "cliente_id": cid,
                "total": price * (1 - discount / 100),
            })
            details.append({
                "detalle_id": sale_id, "venta_id": sale_id, "producto_id": product,
                "cantidad": 1, "precio_unitario": price, "descuento": discount,
            })
            sale_id += 1
            day += timedelta(days=int(rng.integers(12, 48)))
    tables = {
        "cliente": pd.DataFrame(clients),
        "venta": pd.DataFrame(sales),
        "detalle_venta": pd.DataFrame(details),
        "producto": pd.DataFrame([
            {"producto_id": i, "categoria": category, "principio_activo": "demo"}
            for i, category in enumerate(("analgésicos", "vitaminas", "higiene"), 1)
        ]),
        "sucursal": pd.DataFrame([
            {"sucursal_id": 1, "nombre": "Sucursal A", "region": "Región A"},
            {"sucursal_id": 2, "nombre": "Sucursal B", "region": "Región B"},
        ]),
    }
    for name, table in tables.items():
        table.to_csv(directory / f"{name}.csv", index=False, encoding="utf-8")
    return directory
