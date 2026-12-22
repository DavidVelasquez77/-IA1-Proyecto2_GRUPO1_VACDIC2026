:- begin_tests(medicina_motor).

:- use_module('../motor').
:- use_module('../hechos_auxiliar').
:- use_module('../reglas_academicas').

test(diagnostico_valido_trazable_y_exclusion) :-
    motor:diagnosticar_json([fiebre_alta, odinofagia, exudado_amigdalar], 28, 70.0, false, [penicilina], [], Resp),
    assertion(get_dict(estado, Resp, "resultado_valido")),
    assertion(get_dict(requiere_referencia, Resp, false)),
    get_dict(diagnosticos_compatibles, Resp, Comps),
    assertion((member(C, Comps), get_dict(enfermedad_id, C, "faringitis_demo"))),
    get_dict(diagnosticos_descartados, Resp, Descs),
    assertion((member(D, Descs), get_dict(enfermedad_id, D, "resfriado_demo"))).

test(diagnostico_paquete_auxiliar_gripe) :-
    motor:diagnosticar_json(["fiebre", "dolor de cuerpo", "congestión", "tos"], 32, 70.0, false, [], [], Resp),
    assertion(get_dict(estado, Resp, "resultado_valido")),
    get_dict(diagnosticos_compatibles, Resp, Comps),
    assertion((member(C, Comps), get_dict(enfermedad_id, C, "gripe"), get_dict(origen_dato, C, "auxiliar_paquete"))).

test(diagnostico_sin_coincidencia) :-
    motor:diagnosticar_json([sintoma_inexistente_xyz], 25, 65.0, false, [], [], Resp),
    assertion(get_dict(estado, Resp, "sin_resultados")),
    assertion(get_dict(motivo, Resp, "sin_coincidencias_clinicas")),
    assertion(get_dict(diagnosticos_compatibles, Resp, [])).

test(signo_alarma_prioriza_referencia_y_bloquea_recomendaciones) :-
    motor:diagnosticar_json([fiebre_alta, dolor_abdominal_intenso, vomitos_persistentes], 25, 64.0, false, [], [], Resp),
    assertion(get_dict(estado, Resp, "referencia_prioritaria")),
    assertion(get_dict(requiere_referencia, Resp, true)),
    assertion(get_dict(destino_referencia, Resp, "emergencias")),
    assertion(get_dict(recomendaciones, Resp, [])),
    get_dict(alarmas_detectadas, Resp, Alarmas),
    assertion(Alarmas \= []).

test(recomendar_con_alergia_descarta_y_no_inventa_dosis) :-
    motor:recomendar_medicamento_json(faringitis_demo, 30, 68.0, false, [penicilina], [], Resp),
    assertion(get_dict(estado, Resp, "resultado_valido")),
    assertion(get_dict(es_simulado, Resp, true)),
    get_dict(recomendaciones, Resp, Recs),
    assertion((
        member(R, Recs),
        get_dict(principio_activo, R, "compuesto_analgesico_demo"),
        get_dict(dosis_referencia, R, Dosis),
        get_dict(disponible, Dosis, false),
        get_dict(fuente_oficial, Dosis, @(none))
    )),
    get_dict(descartados, Resp, Descs),
    assertion((
        member(D, Descs),
        get_dict(principio_activo, D, "betalactamico_demo"),
        get_dict(categoria_descarte, D, "alergia")
    )).

test(recomendar_bloquea_por_edad_y_embarazo) :-
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 8, 28.0, false, [], [], RespEdad),
    assertion(get_dict(estado, RespEdad, "resultado_valido")),
    get_dict(descartados, RespEdad, DescEdad),
    assertion((member(D1, DescEdad), get_dict(principio_activo, D1, "acido_acetilsalicilico"), get_dict(categoria_descarte, D1, "edad"))),
    assertion((member(D2, DescEdad), get_dict(principio_activo, D2, "ibuprofeno"), get_dict(categoria_descarte, D2, "edad"))),
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 29, 62.0, true, [], [], RespEmb),
    assertion(get_dict(estado, RespEmb, "resultado_valido")),
    get_dict(recomendaciones, RespEmb, RecsEmb),
    assertion((length(RecsEmb, 1), member(R, RecsEmb), get_dict(principio_activo, R, "paracetamol"))).

test(recomendar_sin_fuente_oficial_devuelve_informacion_insuficiente) :-
    motor:recomendar_medicamento_json(infeccion_sin_ficha_demo, 26, 60.0, true, [], [medicamento_previo_demo], Resp),
    assertion(get_dict(estado, Resp, "informacion_insuficiente")),
    assertion(get_dict(recomendaciones, Resp, [])),
    get_dict(datos_faltantes, Resp, Falt),
    assertion(Falt \= []).

test(verificar_interacciones_documentadas_limpias_e_insuficientes) :-
    motor:verificar_interacciones_json([warfarina, ibuprofeno], R1),
    assertion(get_dict(estado, R1, "resultado_valido")),
    get_dict(pares_con_interaccion, R1, P1),
    assertion((member(X, P1), get_dict(gravedad, X, "alta"))),
    motor:verificar_interacciones_json([paracetamol, amoxicilina], R2),
    assertion(get_dict(estado, R2, "resultado_valido")),
    get_dict(pares_sin_interaccion_documentada, R2, P2),
    assertion(length(P2, 1)),
    motor:verificar_interacciones_json([paracetamol, compuesto_sin_ficha_xyz], R3),
    assertion(get_dict(estado, R3, "informacion_insuficiente")),
    get_dict(pares_sin_fuente_suficiente, R3, P3),
    assertion(length(P3, 1)).

test(candidatos_alternativa_respeta_seguridad_y_alarma) :-
    motor:candidatos_alternativa_json(aspirina, dolor_fiebre_demo, 30, 70.0, false, [salicilatos], [], Resp),
    assertion(get_dict(estado, Resp, "resultado_valido")),
    get_dict(candidatos_seguros, Resp, Cands),
    assertion(\+ (member(C, Cands), get_dict(principio_activo, C, "acido_acetilsalicilico"))),
    assertion((member(C2, Cands), get_dict(principio_activo, C2, "paracetamol"))),
    motor:candidatos_alternativa_json(aspirina, cuadro_febril_alarma_demo, 30, 70.0, false, [], [], RespAlarma),
    assertion(get_dict(estado, RespAlarma, "referencia_prioritaria")),
    assertion(get_dict(candidatos_seguros, RespAlarma, [])).

test(alias_alergia_excluye_en_recomendacion_y_alternativa) :-
    motor:recomendar_medicamento_json(faringitis_demo, 30, 68.0, false, [analgesico_simulado_demo], [], RespRec),
    assertion(get_dict(estado, RespRec, "resultado_valido")),
    get_dict(recomendaciones, RespRec, RecsRec),
    assertion(\+ (member(R, RecsRec), get_dict(principio_activo, R, "compuesto_analgesico_demo"))),
    get_dict(descartados, RespRec, DescsRec),
    assertion((member(D, DescsRec), get_dict(principio_activo, D, "compuesto_analgesico_demo"), get_dict(categoria_descarte, D, "alergia"))),
    motor:candidatos_alternativa_json(betalactamico_demo, faringitis_demo, 30, 68.0, false, [analgesico_simulado_demo], [], RespAlt),
    assertion(get_dict(estado, RespAlt, "resultado_valido")),
    get_dict(candidatos_seguros, RespAlt, CandsAlt),
    assertion(\+ (member(C, CandsAlt), get_dict(principio_activo, C, "compuesto_analgesico_demo"))),
    get_dict(descartados, RespAlt, DescsAlt),
    assertion((member(D2, DescsAlt), get_dict(principio_activo, D2, "compuesto_analgesico_demo"), get_dict(categoria_descarte, D2, "alergia"))),
    motor:recomendar_medicamento_json(faringitis_demo, 30, 68.0, false, [penicilina, analgesico_simulado_demo], [], RespSinOpt),
    assertion(get_dict(estado, RespSinOpt, "sin_resultados")),
    assertion(get_dict(motivo, RespSinOpt, "sin_opcion_segura")),
    assertion(get_dict(recomendaciones, RespSinOpt, [])).

test(recursos_mcp_completos) :-
    motor:recurso_enfermedades_json(Enfs),
    get_dict(enfermedades, Enfs, Lista),
    assertion(length(Lista, 15)),
    motor:recurso_medicamento_json(paracetamol, Med),
    assertion(get_dict(encontrado, Med, true)),
    motor:recurso_medicamento_json(no_existe_xyz, MedNo),
    assertion(get_dict(encontrado, MedNo, false)),
    motor:recurso_signos_alarma_json(Al),
    get_dict(signos_alarma, Al, CatAl),
    assertion(CatAl \= []).

test(dosis_verificables_vs_pendientes_y_vitamina_c) :-
    forall(
        member(P, [paracetamol, ibuprofeno, acido_acetilsalicilico, omeprazol, loratadina, amoxicilina, metformina, sales_de_rehidratacion, dimenhidrinato]),
        (
            motor:recurso_medicamento_json(P, Ficha),
            assertion(get_dict(encontrado, Ficha, true)),
            get_dict(dosis_referencia, Ficha, Dosis),
            assertion(get_dict(disponible, Dosis, true)),
            get_dict(fuente_oficial, Dosis, Fuente),
            assertion((string(Fuente), Fuente \= "")),
            get_dict(url_fuente, Dosis, Url),
            assertion((string(Url), sub_string(Url, 0, 8, _, "https://"))),
            get_dict(contexto, Dosis, Ctx),
            assertion((string(Ctx), Ctx \= ""))
        )
    ),
    forall(
        member(PPend, [paracetamol_fenilefrina, dextrometorfano, acido_ascorbico, compuesto_analgesico_demo, betalactamico_demo, gammaglobulina_estabilizada, resonador_sonico_oral, acido_ascorbico_vibranio, antidoto_de_latveria]),
        (
            motor:recurso_medicamento_json(PPend, FichaP),
            assertion(get_dict(encontrado, FichaP, true)),
            get_dict(dosis_referencia, FichaP, DosisP),
            assertion(get_dict(disponible, DosisP, false)),
            assertion(get_dict(fuente_oficial, DosisP, @(none))),
            assertion(get_dict(url_fuente, DosisP, @(none)))
        )
    ),
    motor:recurso_medicamento_json(vitamina_c, FichaVitC),
    assertion(get_dict(encontrado, FichaVitC, true)),
    assertion(get_dict(principio_activo, FichaVitC, "acido_ascorbico")).

test(contraindicaciones_interacciones_y_alergia_cruzada_ampliadas) :-
    motor:verificar_interacciones_json([amoxicilina, warfarina], RAmox),
    assertion(get_dict(estado, RAmox, "resultado_valido")),
    get_dict(pares_con_interaccion, RAmox, PAmox),
    assertion((member(X1, PAmox), get_dict(gravedad, X1, "moderada"))),
    motor:verificar_interacciones_json([metformina, contraste_yodado], RMet),
    assertion(get_dict(estado, RMet, "resultado_valido")),
    get_dict(pares_con_interaccion, RMet, PMet),
    assertion((member(X2, PMet), get_dict(gravedad, X2, "alta"))),
    motor:verificar_interacciones_json([antidoto_de_latveria, paracetamol], RFic),
    assertion(get_dict(estado, RFic, "informacion_insuficiente")),
    motor:recomendar_medicamento_json(gripe, 30, 70.0, false, [paracetamol], [], RGripe),
    get_dict(descartados, RGripe, DescGripe),
    assertion((member(DA, DescGripe), get_dict(principio_activo, DA, "paracetamol_fenilefrina"), get_dict(categoria_descarte, DA, "alergia"))),
    motor:recurso_medicamento_json(metformina, FMet),
    get_dict(contraindicaciones, FMet, ContraMet),
    assertion(ContraMet \= []).

test(contexto_edad_pediatrica_no_devuelve_dosis_adulta) :-
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 8, 28.0, false, [], [], RespPed),
    assertion(get_dict(estado, RespPed, "resultado_valido")),
    get_dict(recomendaciones, RespPed, RecsPed),
    assertion((
        member(RPed, RecsPed),
        get_dict(principio_activo, RPed, "paracetamol"),
        get_dict(dosis_referencia, RPed, DosisPed),
        get_dict(disponible, DosisPed, false),
        get_dict(valor, DosisPed, @(none)),
        get_dict(fuente_oficial, DosisPed, @(none)),
        get_dict(url_fuente, DosisPed, @(none))
    )),
    motor:candidatos_alternativa_json(aspirina, dolor_fiebre_demo, 8, 28.0, false, [], [], AltPed),
    get_dict(candidatos_seguros, AltPed, CandsPed),
    assertion((
        member(CPed, CandsPed),
        get_dict(principio_activo, CPed, "paracetamol"),
        get_dict(dosis_referencia, CPed, AltDosisPed),
        get_dict(disponible, AltDosisPed, false)
    )),
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 28, 70.0, false, [], [], RespAd),
    get_dict(recomendaciones, RespAd, RecsAd),
    assertion((
        member(RAd, RecsAd),
        get_dict(principio_activo, RAd, "paracetamol"),
        get_dict(dosis_referencia, RAd, DosisAd),
        get_dict(disponible, DosisAd, true),
        get_dict(url_fuente, DosisAd, "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b")
    )),
    motor:recomendar_medicamento_json(diarrea_aguda, 8, 28.0, false, [], [], RespSro),
    get_dict(recomendaciones, RespSro, RecsSro),
    assertion((
        member(RSro, RecsSro),
        get_dict(principio_activo, RSro, "sales_de_rehidratacion"),
        get_dict(dosis_referencia, RSro, DosisSro),
        get_dict(disponible, DosisSro, true)
    )),
    motor:recomendar_medicamento_json(mareo_multiversal, 30, 70.0, false, [], [], RespFic),
    get_dict(recomendaciones, RespFic, RecsFic),
    assertion((
        member(RFicItem, RecsFic),
        get_dict(principio_activo, RFicItem, "dimenhidrinato"),
        get_dict(dosis_referencia, RFicItem, DosisFic),
        get_dict(disponible, DosisFic, false)
    )).

test(metformina_embarazo_requiere_evaluacion_no_descarte_absoluto) :-
    motor:recomendar_medicamento_json(diabetes_tipo_2, 30, 70.0, true, [], [], RespEmb),
    assertion(get_dict(estado, RespEmb, "informacion_insuficiente")),
    assertion(get_dict(descartados, RespEmb, [])),
    assertion(get_dict(recomendaciones, RespEmb, [])),
    get_dict(datos_faltantes, RespEmb, Falt),
    assertion(member("evaluacion_medica_embarazo_metformina", Falt)),
    motor:recurso_medicamento_json(metformina, FMet),
    get_dict(restricciones, FMet, Rest),
    assertion(get_dict(embarazo, Rest, "requiere_evaluacion_medica")).

test(ibuprofeno_paciente_12_anios_sin_dosis_adulta_y_adulto_con_dosis) :-
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 12, 42.0, false, [], [], Resp12),
    assertion(get_dict(estado, Resp12, "resultado_valido")),
    get_dict(recomendaciones, Resp12, Recs12),
    assertion((
        member(RIbu12, Recs12),
        get_dict(principio_activo, RIbu12, "ibuprofeno"),
        get_dict(dosis_referencia, RIbu12, DosisIbu12),
        get_dict(disponible, DosisIbu12, false),
        get_dict(valor, DosisIbu12, @(none)),
        get_dict(fuente_oficial, DosisIbu12, @(none)),
        get_dict(url_fuente, DosisIbu12, @(none))
    )),
    motor:recomendar_medicamento_json(dolor_fiebre_demo, 30, 70.0, false, [], [], RespAd),
    assertion(get_dict(estado, RespAd, "resultado_valido")),
    get_dict(recomendaciones, RespAd, RecsAd),
    assertion((
        member(RIbuAd, RecsAd),
        get_dict(principio_activo, RIbuAd, "ibuprofeno"),
        get_dict(dosis_referencia, RIbuAd, DosisIbuAd),
        get_dict(disponible, DosisIbuAd, true),
        get_dict(url_fuente, DosisIbuAd, "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28")
    )).

:- end_tests(medicina_motor).
