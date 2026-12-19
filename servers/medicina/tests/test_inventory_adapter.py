"""Pruebas unitarias de InventoryProvider / InventoryService y encadenamiento clínico completo."""

from __future__ import annotations

from pathlib import Path

import pytest

from servers.medicina.inventory import (
    FixtureInventoryProvider,
    InventoryService,
    UnavailableInventoryProvider,
    build_inventory_sql,
)
from servers.medicina.prolog_adapter import PrologEngine
from servers.medicina.server import MedicinaService

FIXTURE_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "inventario_simulado.json"
PROLOG_DIR = Path(__file__).resolve().parent.parent / "prolog"


@pytest.fixture
def inventory_service() -> InventoryService:
    return InventoryService(FixtureInventoryProvider(FIXTURE_PATH), page_limit=100, max_pages=5)


@pytest.mark.anyio
async def test_inventario_una_sucursal_y_cero_unidades(inventory_service: InventoryService) -> None:
    ok = await inventory_service.revisar_existencias("Acetaminofén", "Zona 10")
    assert ok["estado"] == "resultado_valido"
    assert ok["total_filas"] == 1
    assert ok["items"][0]["existencias"] == 42

    cero = await inventory_service.revisar_existencias("Aspirina", "Zona 10")
    assert cero["estado"] == "sin_resultados"
    assert cero["motivo"] == "existencias_cero"
    assert cero["total_filas"] == 1
    assert cero["items"][0]["existencias"] == 0


@pytest.mark.anyio
async def test_inventario_todas_sucursales_preserva_cero_y_separa_productos(inventory_service: InventoryService) -> None:
    multi = await inventory_service.revisar_existencias("ácido acetilsalicílico", None)
    assert multi["estado"] == "resultado_valido"
    assert multi["motivo"] == "multiples_productos_sin_fusionar"
    assert multi["requiere_precision"] is True
    assert multi["total_filas_consultadas"] == 4
    assert multi["total_filas"] == 3
    assert len(multi["sucursales_sin_existencias"]) == 1
    assert multi["sucursales_sin_existencias"][0]["sucursal"] == "Zona 10"
    assert multi["sucursales_sin_existencias"][0]["existencias"] == 0

    all_zero = await inventory_service.revisar_existencias("ProductoSinStockGlobalDemo", None)
    assert all_zero["estado"] == "sin_resultados"
    assert all_zero["motivo"] == "existencias_cero_todas_sucursales"
    assert all_zero["total_filas_consultadas"] == 2
    assert all_zero["total_filas"] == 0
    assert len(all_zero["sucursales_sin_existencias"]) == 2


@pytest.mark.anyio
async def test_inventario_no_encontrado_truncado_y_servicio_caido(inventory_service: InventoryService) -> None:
    nf = await inventory_service.revisar_existencias("MedicamentoInexistente", "Zona 10")
    assert nf["estado"] == "sin_resultados"
    assert nf["motivo"] == "no_encontrado"
    assert nf["total_filas"] == 0

    pag_ok = await inventory_service.revisar_existencias("principio_multipagina_demo", None, page_limit=2, max_pages=5)
    assert pag_ok["estado"] == "resultado_valido"
    assert pag_ok["paginas_consultadas"] == 2
    assert pag_ok["truncado"] is False
    assert pag_ok["resultado_parcial"] is False
    assert pag_ok["total_filas"] == 3

    pag_partial = await inventory_service.revisar_existencias("principio_multipagina_demo", None, page_limit=2, max_pages=1)
    assert pag_partial["estado"] == "resultado_valido"
    assert pag_partial["paginas_consultadas"] == 1
    assert pag_partial["truncado"] is True
    assert pag_partial["resultado_parcial"] is True
    assert pag_partial["total_filas"] == 2

    down_svc = InventoryService(UnavailableInventoryProvider())
    down = await down_svc.revisar_existencias("Acetaminofén", "Zona 10")
    assert down["estado"] == "servicio_indisponible"
    assert down["error_code"] == "INVENTORY_UNAVAILABLE"
    assert down["disponible_servicio"] is False


def test_build_inventory_sql_construye_cursores_y_rechaza_inyeccion() -> None:
    sql_p1 = build_inventory_sql("Acetaminofén", "Zona 10")
    assert "FROM farmacia.vw_inventario_vigente" in sql_p1
    assert "ORDER BY producto_id, sucursal_id" in sql_p1
    sql_p2 = build_inventory_sql("principio_multipagina_demo", None, cursor=(910, 2))
    assert "(producto_id, sucursal_id) > (910, 2)" in sql_p2
    with pytest.raises(ValueError):
        build_inventory_sql("Acetaminofén'; DROP TABLE venta;--")


@pytest.mark.anyio
async def test_encadenamiento_completo_diagnostico_existencias_y_alternativa() -> None:
    prolog = PrologEngine(PROLOG_DIR)
    svc = MedicinaService(prolog, InventoryService(FixtureInventoryProvider(FIXTURE_PATH)))

    diag = svc.diagnosticar({
        "sintomas": ["fiebre", "dolor_cabeza"],
        "edad": 34,
        "peso_kg": 72.0,
        "embarazo": False,
        "alergias": [],
        "medicamentos_actuales": [],
    })
    assert diag["estado"] == "resultado_valido"
    diag_id = diag["diagnosticos_compatibles"][0]["enfermedad_id"]
    assert diag_id == "dolor_fiebre_demo"

    rec = svc.recomendar_medicamento({
        "diagnostico": diag_id,
        "edad": 34,
        "peso_kg": 72.0,
        "embarazo": False,
        "alergias": [],
        "medicamentos_actuales": [],
    })
    assert rec["estado"] == "resultado_valido"

    stock = await svc.revisar_existencias({"medicamento": "Aspirina", "sucursal": "Zona 10"})
    assert stock["estado"] == "sin_resultados"
    assert stock["motivo"] == "existencias_cero"

    alt = await svc.sugerir_alternativa({
        "medicamento": "Aspirina",
        "sucursal": "Zona 10",
        "datos_del_paciente": {
            "diagnostico": diag_id,
            "edad": 34,
            "peso_kg": 72.0,
            "embarazo": False,
            "alergias": [],
            "medicamentos_actuales": [],
        },
    })
    assert alt["estado"] == "resultado_valido"
    productos_alt = {item["inventario"]["producto"] for item in alt["alternativas_disponibles"]}
    assert "Acetaminofén" in productos_alt
    assert "Aspirina" not in productos_alt

    # Si Base de datos falla, sugerir_alternativa propaga INVENTORY_UNAVAILABLE sin inventar stock
    down_svc = MedicinaService(prolog, InventoryService(UnavailableInventoryProvider()))
    alt_down = await down_svc.sugerir_alternativa({
        "medicamento": "Aspirina",
        "sucursal": "Zona 10",
        "datos_del_paciente": {
            "diagnostico": diag_id,
            "edad": 34,
            "peso_kg": 72.0,
            "embarazo": False,
            "alergias": [],
            "medicamentos_actuales": [],
        },
    })
    assert alt_down["estado"] == "servicio_indisponible"
    assert alt_down["error_code"] == "INVENTORY_UNAVAILABLE"
