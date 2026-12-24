"""Validación del contenido de las salidas reales antes de usarlas en el paquete (#22).

Cada validador recibe la carpeta de la etapa y el corte de la corrida y devuelve una
lista de problemas. Una lista vacía significa que la salida cumple su contrato.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from pathlib import Path

# Contrato de pronostico_compras.csv (docs/fase-2/diseno-quiebres-y-pronostico.md §7).
COLUMNAS_PRONOSTICO = [
    "producto_id", "sucursal_id", "semana_inicio", "unidades_pronosticadas", "fecha_corte",
    "existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas",
]
SEMANAS = 4
MAX_PROBLEMAS = 5


def _entero_no_negativo(texto: str) -> bool:
    return texto == "" or (texto.isdigit())


def _decimal_no_negativo(texto: str) -> bool:
    if texto == "":
        return True
    try:
        return float(texto) >= 0
    except ValueError:
        return False


def validar_pronostico(carpeta: Path, fecha_corte: date) -> list[str]:
    ruta = carpeta / "pronostico_compras.csv"
    if not ruta.is_file():
        return ["falta pronostico_compras.csv"]
    with ruta.open(encoding="utf-8", newline="") as archivo:
        lector = csv.DictReader(archivo)
        if lector.fieldnames != COLUMNAS_PRONOSTICO:
            return [f"pronostico_compras.csv no tiene las columnas del contrato: {lector.fieldnames}"]
        filas = list(lector)
    if not filas:
        return ["pronostico_compras.csv no tiene filas"]
    problemas: list[str] = []
    grupos: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for numero, fila in enumerate(filas, start=2):
        if fila["fecha_corte"] != fecha_corte.isoformat():
            problemas.append(f"línea {numero}: fecha_corte {fila['fecha_corte']} distinta del corte {fecha_corte}")
        try:
            if date.fromisoformat(fila["semana_inicio"]).isoweekday() != 1:
                problemas.append(f"línea {numero}: semana_inicio no es lunes")
        except ValueError:
            problemas.append(f"línea {numero}: semana_inicio no es una fecha ISO")
        if not _decimal_no_negativo(fila["unidades_pronosticadas"]):
            problemas.append(f"línea {numero}: unidades_pronosticadas negativa o no numérica")
        for campo in ("existencias_al_corte", "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas"):
            if not _entero_no_negativo(fila[campo]):
                problemas.append(f"línea {numero}: {campo} debe ser entero no negativo o vacío")
        grupos[(fila["producto_id"], fila["sucursal_id"])].append(fila)
    for (producto, sucursal), grupo in grupos.items():
        if len(grupo) != SEMANAS or len({f["semana_inicio"] for f in grupo}) != SEMANAS:
            problemas.append(f"producto {producto}, sucursal {sucursal}: se esperaban {SEMANAS} semanas distintas")
        if len({f["cantidad_sugerida_total_4_semanas"] for f in grupo}) != 1:
            problemas.append(f"producto {producto}, sucursal {sucursal}: el total sugerido no se repite igual")
    if len(problemas) > MAX_PROBLEMAS:
        problemas = problemas[:MAX_PROBLEMAS] + [f"y {len(problemas) - MAX_PROBLEMAS} problemas más"]
    return problemas


VALIDADORES: dict[str, Callable[[Path, date], list[str]]] = {
    "pronostico": validar_pronostico,
}

# Reportes que se copian a paquete/reportes cuando la etapa los produjo.
REPORTES = {
    "limpieza": ("reporte_calidad.json", "reporte_calidad.md"),
    "pronostico": ("reporte-quiebres-pronostico.html", "metricas.png", "series_y_quiebres.png", "quiebres.png",
                  "metricas_pronostico.csv", "pronostico_compras.csv", "quiebres.csv",
                  "decisiones_precio_promocion.csv", "importancia_variables.csv"),
    "compras": ("reporte_compras.md",),
}
