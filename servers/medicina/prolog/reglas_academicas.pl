:- module(reglas_academicas, [
    regla_alarma/4,
    enfermedad_academica/6,
    regla_exclusion_diagnostico/4,
    sinonimo_sintoma/2,
    medicamento_ficha/7,
    medicamento_indicado/3,
    medicamento_alergia_cruzada_regla/3,
    medicamento_contraindicacion_regla/4,
    medicamento_limite_edad/4,
    medicamento_limite_embarazo/3,
    interaccion_documentada/5,
    principio_conocido_interacciones/1,
    dosis_oficial_ficha/4,
    alias_medicamento/2
]).

:- use_module(hechos_auxiliar).

/** <module> Reglas y fixtures académicos (adaptación de Logic Detective).

Mantiene separación estricta entre:
  - hechos del paquete del auxiliar (`origen_dato = auxiliar_paquete`), y
  - reglas sintéticas académicas para pruebas y trazabilidad (`origen_dato = academico_fixture`).

Ninguna dosis oficial ni fuente clínica verificable se inventa aquí:
`dosis_oficial_ficha/4` permanece vacío hasta contar con ficha oficial en el
paquete de calificación (`disponible: false, fuente_oficial: null`).
*/

% --- 1. Signos de alarma (adaptado de alarmas.pl de Logic Detective) ---
% regla_alarma(SintomaAtom, AlarmaId, ReglaId, DestinoReferencia)
regla_alarma(dolor_abdominal_intenso, alarma_dolor_abdominal_intenso_demo, r_alarma_emergencia_demo, emergencias).
regla_alarma(vomitos_persistentes, alarma_vomitos_persistentes_demo, r_alarma_vomitos_emergencia_demo, emergencias).
regla_alarma(dificultad_respiratoria, alarma_dificultad_respiratoria_demo, r_alarma_disnea_emergencias, emergencias).
regla_alarma(dolor_toracico, alarma_dolor_toracico_demo, r_alarma_toracico_emergencias, emergencias).
regla_alarma(sangrado_activo, alarma_sangrado_activo_demo, r_alarma_sangrado_emergencias, emergencias).
regla_alarma(alteracion_conciencia, alarma_alteracion_conciencia_demo, r_alarma_conciencia_emergencias, emergencias).
regla_alarma(deshidratacion_severa, alarma_deshidratacion_severa_demo, r_alarma_deshidratacion_medico, medico).

% --- 2. Sinónimos de síntomas para entrada natural o normalizada ---
sinonimo_sintoma(fiebre_alta, fiebre).
sinonimo_sintoma(dolor_de_garganta, odinofagia).
sinonimo_sintoma(dolor_de_garganta_intenso, odinofagia).
sinonimo_sintoma(dolor_garganta, odinofagia).
sinonimo_sintoma(placas_blancas, exudado_amigdalar).
sinonimo_sintoma(congestion_nasal, congestion).
sinonimo_sintoma(dolor_cabeza, dolor_de_cabeza).
sinonimo_sintoma(cefalea, dolor_de_cabeza).
sinonimo_sintoma(fotofobia, sensibilidad_a_la_luz).
sinonimo_sintoma(vertigo, mareo).
sinonimo_sintoma(nausea_despues_de_saltar_entre_universos, nausea).
sinonimo_sintoma(cansancio_despues_de_usar_trajes_de_vibranio, fatiga_vibranio).

% --- 3. Enfermedades y criterios mínimos (adaptado de compatibilidad.pl / diagnostico.pl) ---
% enfermedad_academica(EnfId, NombreStr, OrigenTipo, CriteriosMinimos, ReglaDiag, OrigenDato)

% Fixtures de contratos (#1)
enfermedad_academica(
    faringitis_demo,
    "Faringitis bacteriana (ficticio)",
    ficticia,
    [fiebre_alta, odinofagia, exudado_amigdalar],
    r_diag_faringitis_demo,
    academico_fixture
).
enfermedad_academica(
    resfriado_demo,
    "Resfriado común (ficticio)",
    ficticia,
    [congestion_nasal, estornudos, malestar_leve],
    r_diag_resfriado_demo,
    academico_fixture
).
enfermedad_academica(
    dolor_fiebre_demo,
    "Cuadro febril doloroso leve (ficticio)",
    ficticia,
    [fiebre, dolor_cabeza],
    r_diag_dolor_fiebre_demo,
    academico_fixture
).

% Enfermedades del paquete del auxiliar (enlace declarativo)
enfermedad_academica(EnfId, NombreStr, OrigenTipo, SintomasLista, ReglaDiag, auxiliar_paquete) :-
    hechos_auxiliar:aux_enfermedad(EnfId, NombreStr, OrigenTipo, SintomasLista, _Gravedad),
    atom_concat(r_diag_aux_, EnfId, ReglaDiag).

% Reglas de exclusión diagnóstica explícitas (adaptado de diagnostico.pl)
% regla_exclusion_diagnostico(EnfId, SintomasExcluyentes, ReglaId, MotivoStr)
regla_exclusion_diagnostico(
    resfriado_demo,
    [fiebre_alta, exudado_amigdalar],
    r_excl_resfriado_demo,
    "Excluida por fiebre alta y exudado amigdalar."
).
regla_exclusion_diagnostico(
    dolor_de_cabeza,
    [fiebre_alta, exudado_amigdalar],
    r_excl_cefalea_simple,
    "Excluida por presencia de cuadro febril con foco amigdalar."
).

% --- 4. Catálogo farmacológico académico y puente al paquete auxiliar ---
% medicamento_ficha(PrincipioAtom, NombreRefStr, ClaseFarm, RequiereReceta, EsSimulado, OrigenDato, ReglaBase)
medicamento_ficha(compuesto_analgesico_demo, "Analgésico Simulado Demo", analgesico_demo, false, true, academico_fixture, r_rec_compuesto_demo).
medicamento_ficha(betalactamico_demo, "Betalactámico Simulado Demo", betalactamico, true, true, academico_fixture, r_rec_betalactamico_demo).

% Productos reales del paquete auxiliar enlazados a ficha clínica académica (sin inventar dosis)
medicamento_ficha(paracetamol, "Acetaminofén", para_aminofenol, false, false, auxiliar_paquete, r_rec_aux_paracetamol).
medicamento_ficha(acido_acetilsalicilico, "Ácido acetilsalicílico / Aspirina", aine, false, false, auxiliar_paquete, r_rec_aux_aas).
medicamento_ficha(ibuprofeno, "Ibuprofeno", aine, false, false, auxiliar_paquete, r_rec_aux_ibuprofeno).
medicamento_ficha(amoxicilina, "Amoxicilina", betalactamico, true, false, auxiliar_paquete, r_rec_aux_amoxicilina).
medicamento_ficha(loratadina, "Loratadina", antihistaminico, false, false, auxiliar_paquete, r_rec_aux_loratadina).
medicamento_ficha(omeprazol, "Omeprazol", inhibidor_bomba_protones, false, false, auxiliar_paquete, r_rec_aux_omeprazol).
medicamento_ficha(sales_de_rehidratacion, "Suero oral", rehidratacion_oral, false, false, auxiliar_paquete, r_rec_aux_suero_oral).
medicamento_ficha(dextrometorfano, "Jarabe para la tos", antitusivo, false, false, auxiliar_paquete, r_rec_aux_dextrometorfano).
medicamento_ficha(paracetamol_fenilefrina, "Antigripal", combinacion_antigripal, false, false, auxiliar_paquete, r_rec_aux_antigripal).
medicamento_ficha(metformina, "Metformina", biguanida, true, false, auxiliar_paquete, r_rec_aux_metformina).
medicamento_ficha(dimenhidrinato, "Multiversina", antihistaminico, false, false, auxiliar_paquete, r_rec_aux_dimenhidrinato).
medicamento_ficha(gammaglobulina_estabilizada, "Suero Antigamma", especialidad_ficticia, true, false, auxiliar_paquete, r_rec_aux_antigamma).
medicamento_ficha(resonador_sonico_oral, "Simbiolax", especialidad_ficticia, true, false, auxiliar_paquete, r_rec_aux_simbiolax).
medicamento_ficha(acido_ascorbico_vibranio, "Vibranium-C", vitamina_ficticia, false, false, auxiliar_paquete, r_rec_aux_vibranium_c).
medicamento_ficha(antidoto_de_latveria, "Latverina", especialidad_ficticia, true, false, auxiliar_paquete, r_rec_aux_latverina).

% Aliases de búsqueda hacia principio activo canónico
alias_medicamento(acetaminofen, paracetamol).
alias_medicamento(tylenol, paracetamol).
alias_medicamento(aspirina, acido_acetilsalicilico).
alias_medicamento(aas, acido_acetilsalicilico).
alias_medicamento(suero_oral, sales_de_rehidratacion).
alias_medicamento(antigripal, paracetamol_fenilefrina).
alias_medicamento(jarabe_para_la_tos, dextrometorfano).
alias_medicamento(multiversina, dimenhidrinato).
alias_medicamento(suero_antigamma, gammaglobulina_estabilizada).
alias_medicamento(simbiolax, resonador_sonico_oral).
alias_medicamento(vibranium_c, acido_ascorbico_vibranio).
alias_medicamento(latverina, antidoto_de_latveria).
alias_medicamento(analgesico_simulado_demo, compuesto_analgesico_demo).
alias_medicamento(betalactamico_simulado_demo, betalactamico_demo).

% --- 5. Indicaciones terapéuticas ---
% medicamento_indicado(DiagId, PrincipioAtom, ReglaId)
medicamento_indicado(faringitis_demo, compuesto_analgesico_demo, r_rec_compuesto_demo).
medicamento_indicado(faringitis_demo, betalactamico_demo, r_rec_betalactamico_demo).

medicamento_indicado(dolor_fiebre_demo, acido_acetilsalicilico, r_rec_dolor_fiebre_aas_demo).
medicamento_indicado(dolor_fiebre_demo, ibuprofeno, r_rec_dolor_fiebre_ibuprofeno_demo).
medicamento_indicado(dolor_fiebre_demo, paracetamol, r_rec_dolor_fiebre_paracetamol_demo).

medicamento_indicado(resfriado_demo, paracetamol, r_rec_resfriado_paracetamol_demo).
medicamento_indicado(resfriado_demo, loratadina, r_rec_resfriado_loratadina_demo).

% Indicaciones derivadas del paquete auxiliar (farmacia.producto_enfermedad)
medicamento_indicado(EnfId, Principio, ReglaId) :-
    hechos_auxiliar:aux_producto_enfermedad(ProdId, EnfId),
    hechos_auxiliar:aux_producto(ProdId, _Nom, Principio, _Pres, _Cat, _Rec),
    Principio \== no_aplica,
    atom_concat(r_aux_ind_, Principio, ReglaId).

% --- 6. Reglas de seguridad (adaptado de farmacia_filtros.pl de Logic Detective) ---
% Alergias / reactividad cruzada
medicamento_alergia_cruzada_regla(betalactamico_demo, penicilina, r_desc_alergia_betalactamico_demo).
medicamento_alergia_cruzada_regla(amoxicilina, penicilina, r_desc_alergia_amoxicilina_penicilina).
medicamento_alergia_cruzada_regla(amoxicilina, betalactamico, r_desc_alergia_amoxicilina_betalactamico).
medicamento_alergia_cruzada_regla(ibuprofeno, aine, r_desc_alergia_ibuprofeno_aine).
medicamento_alergia_cruzada_regla(acido_acetilsalicilico, aine, r_desc_alergia_aas_aine).
medicamento_alergia_cruzada_regla(acido_acetilsalicilico, salicilatos, r_desc_alergia_aas_salicilato).

% Contraindicaciones por diagnóstico / condición (r_farm_desc_contraindicacion)
medicamento_contraindicacion_regla(ibuprofeno, gastritis, r_contra_ibuprofeno_gastritis, "Los AINE aumentan el riesgo de lesión e irritación gástrica en gastritis.").
medicamento_contraindicacion_regla(acido_acetilsalicilico, gastritis, r_contra_aas_gastritis, "El ácido acetilsalicílico está contraindicado en gastritis por irritación mucosal.").
medicamento_contraindicacion_regla(ibuprofeno, dengue, r_contra_ibuprofeno_dengue, "Los AINE están contraindicados ante sospecha de dengue por riesgo hemorrágico.").
medicamento_contraindicacion_regla(acido_acetilsalicilico, dengue, r_contra_aas_dengue, "El ácido acetilsalicílico está contraindicado en dengue por riesgo hemorrágico.").

% Límites de edad: medicamento_limite_edad(Principio, EdadMinOrNoAplica, EdadMaxOrNoAplica, ReglaId)
medicamento_limite_edad(acido_acetilsalicilico, 18, no_aplica, r_desc_edad_aas_pediatria).
medicamento_limite_edad(ibuprofeno, 12, no_aplica, r_desc_edad_ibuprofeno_pediatria).
medicamento_limite_edad(dextrometorfano, 6, no_aplica, r_desc_edad_dextrometorfano_pediatria).
medicamento_limite_edad(paracetamol_fenilefrina, 12, no_aplica, r_desc_edad_antigripal_pediatria).

% Límites de embarazo: medicamento_limite_embarazo(Principio, SeguroEnEmbarazo, ReglaId)
% Nota: solo se marca `si` o `no` en reglas académicas de prueba; lo no documentado se trata como falta de fuente oficial.
medicamento_limite_embarazo(ibuprofeno, no, r_desc_embarazo_ibuprofeno).
medicamento_limite_embarazo(acido_acetilsalicilico, no, r_desc_embarazo_aas).
medicamento_limite_embarazo(paracetamol_fenilefrina, no, r_desc_embarazo_antigripal).
medicamento_limite_embarazo(metformina, no, r_desc_embarazo_metformina).
medicamento_limite_embarazo(compuesto_analgesico_demo, si, r_seguro_embarazo_compuesto_demo).
medicamento_limite_embarazo(paracetamol, si, r_seguro_embarazo_paracetamol).
medicamento_limite_embarazo(sales_de_rehidratacion, si, r_seguro_embarazo_suero).
medicamento_limite_embarazo(amoxicilina, si, r_seguro_embarazo_amoxicilina).

% --- 7. Interacciones documentadas (academico_fixture) ---
principio_conocido_interacciones(paracetamol).
principio_conocido_interacciones(acido_acetilsalicilico).
principio_conocido_interacciones(ibuprofeno).
principio_conocido_interacciones(amoxicilina).
principio_conocido_interacciones(loratadina).
principio_conocido_interacciones(omeprazol).
principio_conocido_interacciones(sales_de_rehidratacion).
principio_conocido_interacciones(warfarina).
principio_conocido_interacciones(clopidogrel).
principio_conocido_interacciones(dextrometorfano).
principio_conocido_interacciones(fluoxetina).
principio_conocido_interacciones(compuesto_analgesico_demo).
principio_conocido_interacciones(betalactamico_demo).

interaccion_documentada(warfarina, ibuprofeno, alta, r_inter_warfarina_aine_demo, "Incremento de riesgo hemorrágico gastrointestinal y sistémico.").
interaccion_documentada(warfarina, acido_acetilsalicilico, alta, r_inter_warfarina_aas_demo, "Potenciación grave del riesgo de sangrado al combinar anticoagulante y salicilato.").
interaccion_documentada(omeprazol, clopidogrel, moderada, r_inter_omeprazol_clopidogrel_demo, "Posible reducción de la activación antiagregante del clopidogrel.").
interaccion_documentada(ibuprofeno, acido_acetilsalicilico, moderada, r_inter_aine_duplicidad_demo, "Duplicidad terapéutica AINE con mayor riesgo gastrointestinal y posible antagonismo antiplaquetario.").
interaccion_documentada(dextrometorfano, fluoxetina, alta, r_inter_dxm_isrs_demo, "Riesgo de síndrome serotoninérgico e inhibición metabólica CYP2D6.").

% --- 8. Dosis oficial verificable (pendiente de actualización del auxiliar) ---
% Sin hechos activos hasta que el paquete oficial de calificación publique tablas verificables.
:- dynamic dosis_oficial_ficha/4.
dosis_oficial_ficha(_, _, _, _) :- fail.
