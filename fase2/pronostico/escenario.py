"""Inventario hipotético reproducible para demostraciones aisladas."""
from __future__ import annotations

from datetime import timedelta
from math import ceil

import pandas as pd

from .data import _prepare_sales


def tablas_demo(corte):
    """Farmacia ficticia completa, con cuatro cambios conocidos y sin datos personales."""
    inicio = corte - timedelta(days=corte.weekday() + 7 * 59)
    tablas = {
        "producto": pd.DataFrame([
            dict(producto_id=1, nombre="Analgésico demo", principio_activo="Activo A", laboratorio_id=1, categoria="analgésico"),
            dict(producto_id=2, nombre="Genérico demo", principio_activo="Activo B", laboratorio_id=2, categoria="otro"),
            dict(producto_id=3, nombre="Marca demo", principio_activo="Activo B", laboratorio_id=1, categoria="otro"),
        ]),
        "laboratorio": pd.DataFrame([dict(laboratorio_id=1, nombre="Lab A", tipo="marca"),
                                     dict(laboratorio_id=2, nombre="Lab B", tipo="generico")]),
        "sucursal": pd.DataFrame([dict(sucursal_id=1, nombre="Demo Norte", region="Norte", estado="abierta"),
                                  dict(sucursal_id=2, nombre="Demo Sur", region="Sur", estado="abierta")]),
    }
    ventas, detalle, inventario, promos, eventos, epi, suministro = [], [], [], [], [], [], []
    promo_inicio = inicio + timedelta(weeks=20)
    promos.append(dict(promocion_id=1, producto_id=1, categoria=None, sucursal_id=1,
                       fecha_inicio=promo_inicio, fecha_fin=promo_inicio + timedelta(days=20), descuento_pct=15))
    evento_inicio = inicio + timedelta(weeks=42)
    eventos.append(dict(evento_id=1, sucursal_id=2, tipo="remodelacion",
                        fecha_inicio=evento_inicio, fecha_fin=evento_inicio + timedelta(days=13)))
    for semana in range(60):
        fecha = inicio + timedelta(weeks=semana)
        epi.append(dict(reporte_id=semana + 1, region="Norte", semana_inicio=fecha,
                        casos_ira=80 if 35 <= semana <= 38 else 10 + semana % 3))
        for sucursal in (1, 2):
            for producto in (1, 2, 3):
                unidades = 6 + producto + semana % 4
                if producto == 1 and sucursal == 1 and 20 <= semana <= 22:
                    unidades += 12
                if producto == 1 and sucursal == 1 and 35 <= semana <= 38:
                    unidades += 9
                if sucursal == 2 and 42 <= semana <= 43:
                    unidades = 2
                if sucursal == 1 and 45 <= semana <= 46:
                    if producto == 3:
                        unidades = 1
                        suministro.append(dict(abastecimiento_id=len(suministro) + 1, laboratorio_id=1,
                            producto_id=3, sucursal_id=1, fecha_pedido=fecha, fecha_entrega=fecha,
                            cantidad_pedida=30, cantidad_entregada=2, estado="parcial"))
                    if producto == 2:
                        unidades += 8
                ticket = len(ventas) + 1
                ventas.append(dict(venta_id=ticket, fecha=fecha, sucursal_id=sucursal, total=unidades * 10))
                detalle.append(dict(detalle_id=ticket, venta_id=ticket, producto_id=producto,
                                    cantidad=unidades, precio_unitario=10, descuento=0))
                inventario.append(dict(inventario_id=ticket, producto_id=producto, sucursal_id=sucursal,
                                       fecha=fecha, existencias=40))
    tablas.update(ventas=pd.DataFrame(ventas), detalle=pd.DataFrame(detalle), inventario=pd.DataFrame(inventario),
                  promocion=pd.DataFrame(promos), evento=pd.DataFrame(eventos),
                  epidemiologia=pd.DataFrame(epi), abastecimiento=pd.DataFrame(suministro))
    return tablas, inicio


def inventario_simulado(tablas, config, semanas_cobertura=4):
    """Cada foto usa solo ventas de semanas terminadas antes de su fecha."""
    if semanas_cobertura < 1:
        raise ValueError("La cobertura simulada debe ser positiva")
    ventas, _, _, _ = _prepare_sales(tablas)
    filas = []
    ultimo_lunes = min(config.cutoff, config.coverage_end)
    ultimo_lunes -= timedelta(days=ultimo_lunes.weekday())
    for (producto, sucursal), grupo in ventas.groupby(["producto_id", "sucursal_id"]):
        historial = grupo.sort_values("week_start")
        primer_lunes = max(historial["week_start"].min() + timedelta(weeks=1), config.coverage_start)
        primer_lunes += timedelta(days=(7 - primer_lunes.weekday()) % 7)
        for semana in pd.date_range(primer_lunes, ultimo_lunes, freq="W-MON"):
            fecha = semana.date()
            previas = historial[(historial["week_start"] >= fecha - timedelta(weeks=4)) &
                                (historial["week_start"] < fecha)]
            if previas.empty:
                continue
            promedio = float(previas["cantidad"].mean())
            filas.append({"producto_id": int(producto), "sucursal_id": int(sucursal), "fecha": fecha,
                          "existencias": max(1, ceil(promedio * semanas_cobertura))})
    inventario = pd.DataFrame(filas, columns=["producto_id", "sucursal_id", "fecha", "existencias"])
    inventario.insert(0, "inventario_id", range(1, len(inventario) + 1))
    return inventario
