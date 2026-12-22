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
    assert med["dosis_referencia"]["disponible"] is True
    assert "FDA" in med["dosis_referencia"]["fuente_oficial"]
    assert med["dosis_referencia"]["contexto"]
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


def test_regresion_alias_alergia_excluye_en_recomendacion_y_alternativas_preservando_filtros(
    prolog_engine: PrologEngine,
) -> None:
    rec = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "faringitis_demo",
                "edad": 30,
                "peso_kg": 68.0,
                "embarazo": False,
                "alergias": ["analgesico_simulado_demo"],
                "medicamentos_actuales": [],
            },
        )
    )
    assert rec["estado"] == "resultado_valido"
    rec_ids = {r["principio_activo"] for r in rec["recomendaciones"]}
    assert "compuesto_analgesico_demo" not in rec_ids
    assert "betalactamico_demo" in rec_ids
    desc_rec = {d["principio_activo"]: d["categoria_descarte"] for d in rec["descartados"]}
    assert desc_rec["compuesto_analgesico_demo"] == "alergia"

    alt = prolog_engine.candidatos_alternativa(
        validate_input(
            SugerirAlternativaInput,
            {
                "medicamento": "betalactamico_demo",
                "sucursal": "Zona 10",
                "datos_del_paciente": {
                    "diagnostico": "faringitis_demo",
                    "edad": 30,
                    "peso_kg": 68.0,
                    "embarazo": False,
                    "alergias": ["analgesico_simulado_demo"],
                    "medicamentos_actuales": [],
                },
            },
        )
    )
    assert alt["estado"] == "resultado_valido"
    cand_ids = {c["principio_activo"] for c in alt["candidatos_seguros"]}
    assert "compuesto_analgesico_demo" not in cand_ids
    desc_alt = {d["principio_activo"]: d["categoria_descarte"] for d in alt["descartados"]}
    assert desc_alt["compuesto_analgesico_demo"] == "alergia"

    # Combinando reactividad cruzada ('penicilina') + alias ('analgesico_simulado_demo'), no queda opción segura
    rec_ambos = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "faringitis_demo",
                "edad": 30,
                "peso_kg": 68.0,
                "embarazo": False,
                "alergias": ["penicilina", "analgesico_simulado_demo"],
                "medicamentos_actuales": [],
            },
        )
    )
    assert rec_ambos["estado"] == "sin_resultados"
    assert rec_ambos["motivo"] == "sin_opcion_segura"
    assert rec_ambos["recomendaciones"] == []

    # Preserva filtro por clase terapéutica ('aine') y reactividad cruzada ('penicilina')
    rec_clase = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 30,
                "peso_kg": 70.0,
                "embarazo": False,
                "alergias": ["aine"],
                "medicamentos_actuales": [],
            },
        )
    )
    activos_clase = {r["principio_activo"] for r in rec_clase["recomendaciones"]}
    assert activos_clase == {"paracetamol"}
    desc_clase = {d["principio_activo"]: d["categoria_descarte"] for d in rec_clase["descartados"]}
    assert desc_clase["ibuprofeno"] == "alergia"
    assert desc_clase["acido_acetilsalicilico"] == "alergia"


def test_cobertura_fichas_y_dosis_verificables_vs_pendientes(prolog_engine: PrologEngine) -> None:
    verificados = [
        "paracetamol",
        "ibuprofeno",
        "acido_acetilsalicilico",
        "omeprazol",
        "loratadina",
        "amoxicilina",
        "metformina",
        "sales_de_rehidratacion",
        "dimenhidrinato",
    ]
    for principio in verificados:
        ficha = prolog_engine.recurso_medicamento(principio)
        assert ficha["encontrado"] is True
        dosis = ficha["dosis_referencia"]
        assert dosis["disponible"] is True
        assert isinstance(dosis["valor"], str) and len(dosis["valor"]) > 10
        assert isinstance(dosis["fuente_oficial"], str) and len(dosis["fuente_oficial"]) > 5
        assert isinstance(dosis["url_fuente"], str) and dosis["url_fuente"].startswith("https://")
        assert isinstance(dosis["contexto"], str) and len(dosis["contexto"]) > 5

    sin_dosis_verificable = [
        "paracetamol_fenilefrina",
        "dextrometorfano",
        "acido_ascorbico",
        "compuesto_analgesico_demo",
        "betalactamico_demo",
        "gammaglobulina_estabilizada",
        "resonador_sonico_oral",
        "acido_ascorbico_vibranio",
        "antidoto_de_latveria",
    ]
    for principio in sin_dosis_verificable:
        ficha = prolog_engine.recurso_medicamento(principio)
        assert ficha["encontrado"] is True
        assert ficha["dosis_referencia"]["disponible"] is False
        assert ficha["dosis_referencia"]["fuente_oficial"] is None
        assert ficha["dosis_referencia"]["url_fuente"] is None

    vit_c = prolog_engine.recurso_medicamento("Vitamina C")
    assert vit_c["encontrado"] is True
    assert vit_c["principio_activo"] == "acido_ascorbico"
    assert vit_c["clase_terapeutica"] == "vitamina"


def test_regresion_contraindicaciones_interacciones_y_alergia_antigripal(
    prolog_engine: PrologEngine,
) -> None:
    # Alergia a paracetamol debe descartar también paracetamol_fenilefrina (Antigripal)
    rec_gripe = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "gripe",
                "edad": 25,
                "peso_kg": 68.0,
                "embarazo": False,
                "alergias": ["paracetamol"],
                "medicamentos_actuales": [],
            },
        )
    )
    rec_ids = {r["principio_activo"] for r in rec_gripe["recomendaciones"]}
    assert "paracetamol" not in rec_ids
    assert "paracetamol_fenilefrina" not in rec_ids
    desc_gripe = {d["principio_activo"]: d["categoria_descarte"] for d in rec_gripe["descartados"]}
    assert desc_gripe["paracetamol"] == "alergia"
    assert desc_gripe["paracetamol_fenilefrina"] == "alergia"

    # Interacciones clínicas documentadas y desconocidas
    inter_amox = prolog_engine.verificar_interacciones(
        validate_input(InteraccionesInput, {"medicamentos": ["amoxicilina", "warfarina"]})
    )
    assert inter_amox["estado"] == "resultado_valido"
    assert inter_amox["pares_con_interaccion"][0]["gravedad"] == "moderada"

    inter_met = prolog_engine.verificar_interacciones(
        validate_input(InteraccionesInput, {"medicamentos": ["metformina", "contraste_yodado"]})
    )
    assert inter_met["estado"] == "resultado_valido"
    assert inter_met["pares_con_interaccion"][0]["gravedad"] == "alta"

    inter_fic = prolog_engine.verificar_interacciones(
        validate_input(InteraccionesInput, {"medicamentos": ["antidoto_de_latveria", "paracetamol"]})
    )
    assert inter_fic["estado"] == "informacion_insuficiente"
    assert len(inter_fic["pares_sin_fuente_suficiente"]) == 1

    # Límite de edad para presentaciones adultas de omeprazol/loratadina/metformina
    ped_alergia = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "alergia_estacional",
                "edad": 10,
                "peso_kg": 32.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    desc_ped = {d["principio_activo"]: d["categoria_descarte"] for d in ped_alergia["descartados"]}
    assert desc_ped["loratadina"] == "edad"


def test_regresion_contexto_edad_pediatrica_y_metformina_embarazo(
    prolog_engine: PrologEngine,
) -> None:
    # Edad 8 años: paracetamol sigue compatible, pero NO recibe dosis de adulto (500 mg tabletas)
    rec_ped = prolog_engine.recomendar_medicamento(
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
    assert rec_ped["estado"] == "resultado_valido"
    item_par = next(r for r in rec_ped["recomendaciones"] if r["principio_activo"] == "paracetamol")
    assert item_par["dosis_referencia"]["disponible"] is False
    assert item_par["dosis_referencia"]["valor"] is None
    assert item_par["dosis_referencia"]["fuente_oficial"] is None
    assert item_par["dosis_referencia"]["url_fuente"] is None
    assert "pediátricos" in item_par["dosis_referencia"]["motivo"]

    # También en alternativas para edad 8 años se valida el contexto antes de devolver dosis
    alt_ped = prolog_engine.candidatos_alternativa(
        validate_input(
            SugerirAlternativaInput,
            {
                "medicamento": "Aspirina",
                "sucursal": "Zona 10",
                "datos_del_paciente": {
                    "diagnostico": "dolor_fiebre_demo",
                    "edad": 8,
                    "peso_kg": 27.0,
                    "embarazo": False,
                    "alergias": [],
                    "medicamentos_actuales": [],
                },
            },
        )
    )
    alt_par = next(c for c in alt_ped["candidatos_seguros"] if c["principio_activo"] == "paracetamol")
    assert alt_par["dosis_referencia"]["disponible"] is False
    assert alt_par["dosis_referencia"]["valor"] is None

    # Edad 30 años sí recibe dosis adulta verificable con enlace oficial directo
    rec_ad = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 30,
                "peso_kg": 70.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    ad_par = next(r for r in rec_ad["recomendaciones"] if r["principio_activo"] == "paracetamol")
    assert ad_par["dosis_referencia"]["disponible"] is True
    assert ad_par["dosis_referencia"]["url_fuente"] == (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b"
    )

    # Metformina en embarazo: NO se descarta de forma absoluta; exige evaluación médica
    met_emb = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "diabetes_tipo_2",
                "edad": 30,
                "peso_kg": 70.0,
                "embarazo": True,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert met_emb["descartados"] == []
    assert met_emb["estado"] == "informacion_insuficiente"
    assert "evaluacion_medica_embarazo_metformina" in met_emb["datos_faltantes"]

    ficha_met = prolog_engine.recurso_medicamento("metformina")
    assert ficha_met["restricciones"]["embarazo"] == "requiere_evaluacion_medica"
    assert ficha_met["dosis_referencia"]["url_fuente"] == (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=48846f1d-54df-479f-9f24-4c9adb1f8829"
    )


def test_regresion_ibuprofeno_paciente_12_anios_y_adulto(
    prolog_engine: PrologEngine,
) -> None:
    # Paciente de 12 años: la ficha DailyMed 400 mg no establece seguridad pediátrica (<18) -> no devuelve dosis adulta
    rec_12 = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 12,
                "peso_kg": 42.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert rec_12["estado"] == "resultado_valido"
    ibu_12 = next(r for r in rec_12["recomendaciones"] if r["principio_activo"] == "ibuprofeno")
    assert ibu_12["dosis_referencia"]["disponible"] is False
    assert ibu_12["dosis_referencia"]["valor"] is None
    assert ibu_12["dosis_referencia"]["fuente_oficial"] is None
    assert ibu_12["dosis_referencia"]["url_fuente"] is None
    assert "no están establecidas" in ibu_12["dosis_referencia"]["motivo"]

    # Paciente adulto (>=18 años): sí devuelve la dosis verificada en DailyMed 400 mg
    rec_adulto = prolog_engine.recomendar_medicamento(
        validate_input(
            RecomendarInput,
            {
                "diagnostico": "dolor_fiebre_demo",
                "edad": 30,
                "peso_kg": 70.0,
                "embarazo": False,
                "alergias": [],
                "medicamentos_actuales": [],
            },
        )
    )
    assert rec_adulto["estado"] == "resultado_valido"
    ibu_adulto = next(r for r in rec_adulto["recomendaciones"] if r["principio_activo"] == "ibuprofeno")
    assert ibu_adulto["dosis_referencia"]["disponible"] is True
    assert "400 mg" in ibu_adulto["dosis_referencia"]["valor"]
    assert ibu_adulto["dosis_referencia"]["url_fuente"] == (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28"
    )


def test_validacion_enlaces_oficiales_detecta_errores_y_valida_coherencia() -> None:
    import os
    from servers.medicina.scripts.validar_fuentes import (
        validate_live_urls,
        validate_offline_references,
    )

    # Consistencia Prolog <-> README <-> catálogo oficial (siempre determinista)
    assert validate_offline_references() == []

    # Detecta enlace roto 404 histórico (ibuprofeno a682035.html)
    readme_rotura = (
        "https://medlineplus.gov/druginfo/meds/a682035.html\n"
    )
    errs_404_readme = validate_offline_references(readme_text=readme_rotura)
    assert any("a682035.html" in e for e in errs_404_readme)

    # Validación simulada de enlaces HTTP detecta 404 o contenido de medicamento incorrecto
    def fake_fetcher(url: str) -> tuple[int, str, str]:
        if "a682035.html" in url:
            return 404, url, ""
        if "0ae64cdb" in url:
            return 200, url, "<html><title>Acetaminophen Extra Strength Caplet</title></html>"
        return 200, url, "<html><title>Ibuprofen 400 mg</title></html>"

    errs_http = validate_live_urls(
        fetcher=fake_fetcher,
        urls_keywords={
            "https://medlineplus.gov/druginfo/meds/a682035.html": ["ibuprofen"],
            "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88": ["aspirin"],
            "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28": ["ibuprofen", "400"],
        },
    )
    assert any("HTTP 404" in e for e in errs_http)
    assert any("aspirin" in e.lower() for e in errs_http)
    assert not any("8ea0e303" in e for e in errs_http)

    if os.getenv("VALIDATE_CLINICAL_URLS") == "1":
        assert validate_live_urls() == []
