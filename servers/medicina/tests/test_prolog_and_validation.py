"""Pruebas unitarias del motor Prolog (vía janus_swi) y validaciones Pydantic."""

from __future__ import annotations

from pathlib import Path

import pytest

from servers.medicina.prolog_adapter import (
    DiagnosticarInput,
    InteraccionesInput,
    PrologEngine,
    RecomendarInput,
    SugerirAlternativaInput,
    ValidationFailure,
    validate_input,
)

PROLOG_DIR = Path(__file__).resolve().parent.parent / "prolog"


@pytest.fixture(scope="module")
def prolog_engine() -> PrologEngine:
    return PrologEngine(PROLOG_DIR)


def test_diagnosticar_valido_trazable_y_exclusion(prolog_engine: PrologEngine) -> None:
    params = validate_input(
        DiagnosticarInput,
        {
            "sintomas": ["fiebre_alta", "odinofagia", "exudado_amigdalar"],
            "edad": 28,
            "peso_kg": 70.0,
            "embarazo": False,
            "alergias": ["penicilina"],
            "medicamentos_actuales": [],
        },
    )
    res = prolog_engine.diagnosticar(params)
    assert res["estado"] == "resultado_valido"
    assert res["requiere_referencia"] is False
    assert res["destino_referencia"] is None
    compat_ids = {item["enfermedad_id"] for item in res["diagnosticos_compatibles"]}
    assert "faringitis_demo" in compat_ids
    discard_ids = {item["enfermedad_id"] for item in res["diagnosticos_descartados"]}
    assert "resfriado_demo" in discard_ids
    assert "aviso_academico" in res


def test_validacion_rechaza_entradas_invalidas_antes_de_prolog() -> None:
    with pytest.raises(ValidationFailure) as exc_info:
        validate_input(
            DiagnosticarInput,
            {
                "sintomas": ["fiebre"],
                "edad": -3,
                "peso_kg": 0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    payload = exc_info.value.to_payload()
    assert payload["estado"] == "error_validacion"
    assert payload["error_code"] == "VALIDATION_ERROR"
    campos = {item["campo"] for item in payload["errores"]}
    assert {"edad", "peso_kg"} <= campos

    with pytest.raises(ValidationFailure):
        validate_input(
            DiagnosticarInput,
            {
                "sintomas": [],
                "edad": True,
                "peso_kg": 60.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )

    with pytest.raises(ValidationFailure):
        validate_input(InteraccionesInput, {"medicamentos": ["paracetamol"]})


def test_alarma_prioriza_referencia_y_bloquea_recomendaciones(prolog_engine: PrologEngine) -> None:
    diag = prolog_engine.diagnosticar(
        validate_input(
            DiagnosticarInput,
            {
                "sintomas": ["fiebre_alta", "dolor_abdominal_intenso", "vomitos_persistentes"],
                "edad": 25,
                "peso_kg": 64.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert diag["estado"] == "referencia_prioritaria"
    assert diag["requiere_referencia"] is True
    assert diag["destino_referencia"] == "emergencias"
    assert diag["recomendaciones"] == []
    assert len(diag["alarmas_detectadas"]) >= 1

    rec = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "cuadro_febril_alarma_demo",
                "edad": 25,
                "peso_kg": 64.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert rec["estado"] == "referencia_prioritaria"
    assert rec["requiere_referencia"] is True
    assert rec["recomendaciones"] == []


def test_recomendar_descarta_por_alergia_edad_embarazo_y_no_inventa_dosis(prolog_engine: PrologEngine) -> None:
    res = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "faringitis_demo",
                "edad": 30,
                "peso_kg": 68.0,
                "embarazo": False,
                "alergias": ["penicilina"],
                "medicamentos_actuales": [],
            },
        )
    )
    assert res["estado"] == "resultado_valido"
    assert res["es_simulado"] is True
    recs = res["recomendaciones"]
    assert len(recs) == 1
    assert recs[0]["principio_activo"] == "compuesto_analgesico_demo"
    assert recs[0]["dosis_referencia"]["disponible"] is False
    assert recs[0]["dosis_referencia"]["valor"] is None
    assert recs[0]["dosis_referencia"]["fuente_oficial"] is None
    assert res["descartados"][0]["categoria_descarte"] == "alergia"
    assert res["descartados"][0]["principio_activo"] == "betalactamico_demo"

    # Edad pediátrica descarta AAS e ibuprofeno
    ped = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 8,
                "peso_kg": 27.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    desc_ped = {d["principio_activo"]: d["categoria_descarte"] for d in ped["descartados"]}
    assert desc_ped["acido_acetilsalicilico"] == "edad"
    assert desc_ped["ibuprofeno"] == "edad"

    # Embarazo descarta AINEs y conserva paracetamol
    emb = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 29,
                "peso_kg": 62.0,
                "embarazo": True,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert [r["principio_activo"] for r in emb["recomendaciones"]] == ["paracetamol"]


def test_datos_faltantes_y_interacciones_sin_fuente(prolog_engine: PrologEngine) -> None:
    insuf = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "infeccion_sin_ficha_demo",
                "edad": 26,
                "peso_kg": 60.0,
                "embarazo": True,
                "alergias": [],
                "medicamentos_actuales": ["medicamento_previo_demo"],
            },
        )
    )
    assert insuf["estado"] == "informacion_insuficiente"
    assert insuf["recomendaciones"] == []
    assert len(insuf["datos_faltantes"]) >= 1

    inter_doc = prolog_engine.verificar_interacciones(
        validate_input(InteraccionesInput, {"medicamentos": ["warfarina", "ibuprofeno"]})
    )
    assert inter_doc["estado"] == "resultado_valido"
    assert inter_doc["pares_con_interaccion"][0]["gravedad"] == "alta"

    inter_unknown = prolog_engine.verificar_interacciones(
        validate_input(InteraccionesInput, {"medicamentos": ["paracetamol", "medicamento_sin_ficha_demo"]})
    )
    assert inter_unknown["estado"] == "informacion_insuficiente"
    assert len(inter_unknown["pares_sin_fuente_suficiente"]) == 1


def test_recursos_prolog(prolog_engine: PrologEngine) -> None:
    enfs = prolog_engine.recurso_enfermedades()
    assert len(enfs["enfermedades"]) >= 12
    med = prolog_engine.recurso_medicamento("Acetaminofén")
    assert med["encontrado"] is True
    assert med["principio_activo"] == "paracetamol"
    assert med["dosis_referencia"]["disponible"] is False
    alarmas = prolog_engine.recurso_signos_alarma()
    assert len(alarmas["signos_alarma"]) >= 5

    alt_alarma = prolog_engine.candidatos_alternativa(
        validate_input(
            SugerirAlternativaInput,
            {
                "medicamento": "Aspirina",
                "sucursal": "Zona 10",
                "datos_del_paciente": {
                    "diagnostico": "cuadro_febril_alarma_demo",
                    "edad": 30,
                    "peso_kg": 70.0,
                    "embarazo": False,
                    "alergias": [],
                    "medicamentos_actuales": [],
                },
            },
        )
    )
    assert alt_alarma["estado"] == "referencia_prioritaria"
    assert alt_alarma["candidatos_seguros"] == []
