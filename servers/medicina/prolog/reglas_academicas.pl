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
    dosis_oficial_ficha/5,
    dosis_contexto_regla/5,
    alias_medicamento/2
]).

:- use_module(hechos_auxiliar).

/** <module> Reglas y fixtures académicos (adaptación de Logic Detective).

Mantiene separación estricta entre:
  - hechos del paquete del auxiliar (`origen_dato = auxiliar_paquete`),
  - fichas clínicas verificables (`dosis_oficial_ficha/5` con fuente y URL directa), y
  - reglas sintéticas académicas para pruebas y trazabilidad (`origen_dato = academico_fixture`).

Los compuestos simulados, las entidades ficticias y los productos reales sin concentración
específica en el catálogo permanecen sin dosis oficial (`disponible: false, fuente_oficial: null`).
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
medicamento_ficha(acido_ascorbico, "Vitamina C", vitamina, false, false, auxiliar_paquete, r_rec_aux_acido_ascorbico).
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
alias_medicamento(suero_de_rehidratacion, sales_de_rehidratacion).
alias_medicamento(sales_rehidratacion, sales_de_rehidratacion).
alias_medicamento(vitamina_c, acido_ascorbico).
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
medicamento_alergia_cruzada_regla(paracetamol_fenilefrina, paracetamol, r_desc_alergia_antigripal_paracetamol).
medicamento_alergia_cruzada_regla(paracetamol_fenilefrina, para_aminofenol, r_desc_alergia_antigripal_para_aminofenol).
medicamento_alergia_cruzada_regla(paracetamol_fenilefrina, fenilefrina, r_desc_alergia_antigripal_fenilefrina).
medicamento_alergia_cruzada_regla(dimenhidrinato, difenhidramina, r_desc_alergia_dimenhidrinato_difenhidramina).
medicamento_alergia_cruzada_regla(dimenhidrinato, etanolamina, r_desc_alergia_dimenhidrinato_etanolamina).

% Contraindicaciones por diagnóstico / condición (r_farm_desc_contraindicacion)
medicamento_contraindicacion_regla(ibuprofeno, gastritis, r_contra_ibuprofeno_gastritis, "Los AINE aumentan el riesgo de lesión e irritación gástrica en gastritis.").
medicamento_contraindicacion_regla(acido_acetilsalicilico, gastritis, r_contra_aas_gastritis, "El ácido acetilsalicílico está contraindicado en gastritis por irritación mucosal.").
medicamento_contraindicacion_regla(ibuprofeno, dengue, r_contra_ibuprofeno_dengue, "Los AINE están contraindicados ante sospecha de dengue por riesgo hemorrágico.").
medicamento_contraindicacion_regla(acido_acetilsalicilico, dengue, r_contra_aas_dengue, "El ácido acetilsalicílico está contraindicado en dengue por riesgo hemorrágico.").
medicamento_contraindicacion_regla(ibuprofeno, ulcera_peptica_activa, r_contra_ibuprofeno_ulcera, "AINE contraindicado en úlcera péptica activa o hemorragia digestiva (DailyMed/FDA).").
medicamento_contraindicacion_regla(acido_acetilsalicilico, ulcera_peptica_activa, r_contra_aas_ulcera, "Salicilato contraindicado en úlcera péptica activa o diátesis hemorrágica (DailyMed/FDA).").
medicamento_contraindicacion_regla(paracetamol, hepatopatia_grave, r_contra_paracetamol_hepatopatia, "Contraindicado en insuficiencia hepática o hepatopatía grave (MedlinePlus/FDA).").
medicamento_contraindicacion_regla(paracetamol_fenilefrina, hepatopatia_grave, r_contra_antigripal_hepatopatia, "Contiene paracetamol; contraindicado en hepatopatía grave.").
medicamento_contraindicacion_regla(paracetamol_fenilefrina, hipertension_arterial, r_contra_antigripal_hipertension, "La fenilefrina está contraindicada en hipertensión arterial grave o no controlada (DailyMed/FDA).").
medicamento_contraindicacion_regla(metformina, insuficiencia_renal_grave, r_contra_metformina_renal, "Contraindicada con eGFR < 30 mL/min/1.73 m2 por riesgo de acidosis láctica (DailyMed/FDA).").
medicamento_contraindicacion_regla(metformina, cetoacidosis_diabetica, r_contra_metformina_cetoacidosis, "Contraindicada en acidosis metabólica aguda o crónica, incluida cetoacidosis diabética (DailyMed/FDA).").
medicamento_contraindicacion_regla(sales_de_rehidratacion, obstruccion_intestinal, r_contra_suero_obstruccion, "Contraindicado por vía oral en obstrucción intestinal, íleo paralítico o vómitos incoercibles (OMS).").
medicamento_contraindicacion_regla(dimenhidrinato, glaucoma_angulo_cerrado, r_contra_dimenhidrinato_glaucoma, "Efecto anticolinérgico: contraindicado o restringido en glaucoma de ángulo cerrado (DailyMed/FDA).").
medicamento_contraindicacion_regla(acido_ascorbico, nefrolitiasis_oxalato, r_contra_ascorbico_litiasis, "Precaución o contraindicación en dosis altas ante nefrolitiasis por oxalato o hemocromatosis (MedlinePlus).").

% Límites de edad: medicamento_limite_edad(Principio, EdadMinOrNoAplica, EdadMaxOrNoAplica, ReglaId)
medicamento_limite_edad(acido_acetilsalicilico, 18, no_aplica, r_desc_edad_aas_pediatria).
medicamento_limite_edad(ibuprofeno, 12, no_aplica, r_desc_edad_ibuprofeno_pediatria).
medicamento_limite_edad(dextrometorfano, 6, no_aplica, r_desc_edad_dextrometorfano_pediatria).
medicamento_limite_edad(paracetamol_fenilefrina, 12, no_aplica, r_desc_edad_antigripal_pediatria).
medicamento_limite_edad(loratadina, 12, no_aplica, r_desc_edad_loratadina_pediatria).
medicamento_limite_edad(omeprazol, 18, no_aplica, r_desc_edad_omeprazol_pediatria).
medicamento_limite_edad(metformina, 18, no_aplica, r_desc_edad_metformina_pediatria).
medicamento_limite_edad(dimenhidrinato, 12, no_aplica, r_desc_edad_dimenhidrinato_pediatria).

% Límites de embarazo: medicamento_limite_embarazo(Principio, EstadoEmbarazo, ReglaId)
% Estados posibles: `si`, `no` (contraindicado/no recomendado) o `evaluacion_medica` (no es contraindicación absoluta; requiere valoración clínica individualizada).
medicamento_limite_embarazo(ibuprofeno, no, r_desc_embarazo_ibuprofeno).
medicamento_limite_embarazo(acido_acetilsalicilico, no, r_desc_embarazo_aas).
medicamento_limite_embarazo(paracetamol_fenilefrina, no, r_desc_embarazo_antigripal).
medicamento_limite_embarazo(metformina, evaluacion_medica, r_emb_metformina_evaluacion).
medicamento_limite_embarazo(compuesto_analgesico_demo, si, r_seguro_embarazo_compuesto_demo).
medicamento_limite_embarazo(paracetamol, si, r_seguro_embarazo_paracetamol).
medicamento_limite_embarazo(sales_de_rehidratacion, si, r_seguro_embarazo_suero).
medicamento_limite_embarazo(amoxicilina, si, r_seguro_embarazo_amoxicilina).

% --- 7. Interacciones documentadas ---
principio_conocido_interacciones(paracetamol).
principio_conocido_interacciones(acido_acetilsalicilico).
principio_conocido_interacciones(ibuprofeno).
principio_conocido_interacciones(amoxicilina).
principio_conocido_interacciones(loratadina).
principio_conocido_interacciones(omeprazol).
principio_conocido_interacciones(sales_de_rehidratacion).
principio_conocido_interacciones(metformina).
principio_conocido_interacciones(paracetamol_fenilefrina).
principio_conocido_interacciones(dimenhidrinato).
principio_conocido_interacciones(acido_ascorbico).
principio_conocido_interacciones(warfarina).
principio_conocido_interacciones(clopidogrel).
principio_conocido_interacciones(dextrometorfano).
principio_conocido_interacciones(fluoxetina).
principio_conocido_interacciones(metotrexato).
principio_conocido_interacciones(probenecid).
principio_conocido_interacciones(contraste_yodado).
principio_conocido_interacciones(alcohol).
principio_conocido_interacciones(compuesto_analgesico_demo).
principio_conocido_interacciones(betalactamico_demo).

interaccion_documentada(warfarina, ibuprofeno, alta, r_inter_warfarina_aine_demo, "Incremento de riesgo hemorrágico gastrointestinal y sistémico.").
interaccion_documentada(warfarina, acido_acetilsalicilico, alta, r_inter_warfarina_aas_demo, "Potenciación grave del riesgo de sangrado al combinar anticoagulante y salicilato.").
interaccion_documentada(warfarina, paracetamol, moderada, r_inter_warfarina_paracetamol, "El uso prolongado o en dosis altas de paracetamol puede potenciar el efecto anticoagulante de la warfarina (MedlinePlus/FDA).").
interaccion_documentada(omeprazol, clopidogrel, moderada, r_inter_omeprazol_clopidogrel_demo, "Posible reducción de la activación antiagregante del clopidogrel por inhibición de CYP2C19 (DailyMed/FDA).").
interaccion_documentada(ibuprofeno, acido_acetilsalicilico, moderada, r_inter_aine_duplicidad_demo, "Duplicidad terapéutica AINE con mayor riesgo gastrointestinal y posible antagonismo antiplaquetario.").
interaccion_documentada(dextrometorfano, fluoxetina, alta, r_inter_dxm_isrs_demo, "Riesgo de síndrome serotoninérgico e inhibición metabólica CYP2D6 (DailyMed/FDA).").
interaccion_documentada(amoxicilina, warfarina, moderada, r_inter_amoxicilina_warfarina, "Puede prolongar el tiempo de protrombina/INR en pacientes con anticoagulantes orales (DailyMed/FDA).").
interaccion_documentada(amoxicilina, metotrexato, moderada, r_inter_amoxicilina_metotrexato, "Las penicilinas pueden reducir la excreción renal de metotrexato y elevar su toxicidad (DailyMed/FDA).").
interaccion_documentada(amoxicilina, probenecid, moderada, r_inter_amoxicilina_probenecid, "El probenecid disminuye la secreción tubular renal de amoxicilina aumentando su concentración plasmática (DailyMed/FDA).").
interaccion_documentada(metformina, contraste_yodado, alta, r_inter_metformina_contraste, "Riesgo de acidosis láctica asociada a deterioro renal agudo por contraste yodado intravascular; suspender y reevaluar función renal (DailyMed/FDA).").
interaccion_documentada(metformina, alcohol, alta, r_inter_metformina_alcohol, "El consumo excesivo de alcohol potencia el efecto de metformina sobre el metabolismo del lactato (DailyMed/FDA).").
interaccion_documentada(dimenhidrinato, alcohol, alta, r_inter_dimenhidrinato_alcohol, "Efecto aditivo de depresión del sistema nervioso central y somnolencia marcada (DailyMed/FDA).").
interaccion_documentada(dimenhidrinato, dextrometorfano, moderada, r_inter_dimenhidrinato_dxm, "Potenciación de depresión del sistema nervioso central al combinar depresores/antihistamínicos sedantes (DailyMed/FDA).").
interaccion_documentada(paracetamol_fenilefrina, paracetamol, alta, r_inter_antigripal_duplicidad_paracetamol, "Duplicidad de principio activo con riesgo de sobredosis hepática por paracetamol.").
interaccion_documentada(paracetamol_fenilefrina, alcohol, alta, r_inter_antigripal_alcohol, "Mayor riesgo de hepatotoxicidad por el componente paracetamol.").

% --- 8. Dosis oficial verificable por presentación documentada y validación de contexto ---
% dosis_oficial_ficha(Principio, ValorStr, FuenteOficialStr, UrlFuenteStr, ContextoStr)
% Solo se incluyen formulaciones con concentración definida en el catálogo del paquete auxiliar y respaldo oficial verificable.
% Los fármacos sin concentración definida (p. ej. dextrometorfano jarabe sin mg/5 mL, antigripal sobres, vitamina C sin mg/tab),
% los compuestos simulados (*_demo) y las especialidades ficticias permanecen sin hecho de dosis (disponible: false).
:- dynamic dosis_oficial_ficha/5.

dosis_oficial_ficha(Principio, ValorStr, FuenteStr, ContextoStr) :-
    dosis_oficial_ficha(Principio, ValorStr, FuenteStr, _UrlStr, ContextoStr).

dosis_oficial_ficha(
    paracetamol,
    "Adultos y >=12 años (tabletas 500 mg): 1,000 mg (2 tabletas) vía oral cada 4 a 6 horas mientras persistan los síntomas; máximo 4,000 mg (8 tabletas) en 24 horas salvo indicación médica.",
    "DailyMed FDA Acetaminophen 500 mg (setid=38db0b09-37f8-4fed-903e-81e89486b39b) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b",
    "Referencia para adultos y >=12 años sobre presentación tabletas 500 mg; reducir límite en hepatopatía o consumo diario de alcohol (>=3 bebidas). En pediatría (<12 años) requiere presentación y dosificación por peso."
).
dosis_oficial_ficha(
    ibuprofeno,
    "Adultos con prescripción (tabletas 400 mg): 400 mg vía oral cada 4 a 6 horas para dolor leve a moderado según necesidad; no exceder 3,200 mg diarios en dosis total.",
    "DailyMed FDA Ibuprofen 400 mg (setid=8ea0e303-3967-4d71-8255-ac42a841ce28) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28",
    "Solo adultos (>=18 años): la ficha DailyMed de tabletas 400 mg indica que la seguridad y eficacia en pacientes pediátricos (<18) no han sido establecidas. Administrar con alimento o leche ante malestar gástrico; evitar en gastritis, úlcera activa, sospecha de dengue o embarazo."
).
dosis_oficial_ficha(
    acido_acetilsalicilico,
    "Adultos (tabletas 500 mg): 500 mg a 1,000 mg (1 a 2 tabletas) vía oral cada 4 a 6 horas con un vaso lleno de agua; no exceder 8 tabletas (4,000 mg) en 24 horas.",
    "DailyMed FDA Aspirin 500 mg (setid=0ae64cdb-4ea0-23af-e054-00144ff88e88) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88",
    "Solo adultos (>=18 años por regla académica frente a síndrome de Reye; ficha FDA advierte desde <12 años); evitar en gastritis, sospecha de dengue, úlcera activa o embarazo."
).
dosis_oficial_ficha(
    omeprazol,
    "Adultos >=18 años (cápsulas de liberación retardada 20 mg): 1 cápsula (20 mg) vía oral con un vaso de agua una vez al día antes de comer por la mañana durante 14 días; máximo 1 cápsula al día.",
    "DailyMed FDA Omeprazole 20 mg Capsule (setid=e7ccf584-acc2-49f4-9e0e-f35eebeb1fb1) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e7ccf584-acc2-49f4-9e0e-f35eebeb1fb1",
    "Solo adultos (>=18 años); tragar la cápsula entera con agua sin triturar ni masticar."
).
dosis_oficial_ficha(
    loratadina,
    "Adultos y >=12 años (tabletas 10 mg): 1 tableta (10 mg) vía oral una vez al día; no exceder 1 tableta (10 mg) en 24 horas.",
    "DailyMed FDA Loratadine 10 mg (setid=62bb2f56-3291-887d-e063-6394a90a7690) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb2f56-3291-887d-e063-6394a90a7690",
    "Etiqueta OTC contempla >=6 años; el perfil del servidor exige >=12 años para tableta de 10 mg y valoración médica en embarazo."
).
dosis_oficial_ficha(
    amoxicilina,
    "Adultos y pacientes >40 kg bajo prescripción médica (cápsulas 500 mg): 500 mg cada 12 h (o 250 mg cada 8 h) en infección leve-moderada ORL/piel/genitourinaria; 500 mg cada 8 h (u 875 mg cada 12 h) en infección grave o respiratoria baja.",
    "DailyMed FDA Amoxicillin 500 mg Capsule (setid=62bb4ef1-bda3-597b-e063-6294a90a4425) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb4ef1-bda3-597b-e063-6294a90a4425",
    "Medicamento con receta médica obligatoria para adultos y >=12 años con peso >=40 kg; menor edad o peso requiere cálculo pediátrico (20-45 mg/kg/día)."
).
dosis_oficial_ficha(
    metformina,
    "Adultos con diabetes tipo 2 bajo prescripción médica (tabletas 850 mg): dosis inicial de 850 mg vía oral una vez al día con alimentos; incrementar 850 mg cada 2 semanas hasta máximo 2,550 mg/día en dosis divididas.",
    "DailyMed FDA Metformin HCl 850 mg (setid=48846f1d-54df-479f-9f24-4c9adb1f8829) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=48846f1d-54df-479f-9f24-4c9adb1f8829",
    "Solo adultos (>=18 años); requiere receta médica y evaluación renal (contraindicada con eGFR < 30 mL/min/1.73 m2). En embarazo requiere valoración médica individualizada."
).
dosis_oficial_ficha(
    sales_de_rehidratacion,
    "Sobre para preparar 1 litro (OMS/UNICEF): disolver 1 sobre completo en 1 L de agua segura. Plan A tras cada evacuación líquida: <2 años 50 a 100 mL; 2 a 9 años 100 a 200 mL; >=10 años/adultos a demanda (aprox. hasta 2 L/día). Plan B (deshidratación leve-moderada): 75 mL/kg en las primeras 4 horas.",
    "OMS / UNICEF The Treatment of Diarrhoea (4th rev., WHO/FCH/CAH/05.1)",
    "https://iris.who.int/handle/10665/43209",
    "Válido para población pediátrica y adulta siguiendo el volumen correspondiente a la edad; desechar la solución preparada después de 24 horas."
).
dosis_oficial_ficha(
    dimenhidrinato,
    "Adultos y >=12 años en indicaciones reales de cinetosis o vértigo (tabletas 50 mg): 1 a 2 tabletas (50 a 100 mg) vía oral cada 4 a 6 horas; no exceder 8 tabletas (400 mg) en 24 horas.",
    "DailyMed FDA Dimenhydrinate 50 mg (setid=c4077301-db6c-473d-beb3-232d7134a13a) / MedlinePlus",
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=c4077301-db6c-473d-beb3-232d7134a13a",
    "Aplica exclusivamente al principio real dimenhidrinato en cinetosis/vértigo (>=12 años, primera dosis 30-60 min antes de actividad); no avala el cuadro ficticio 'mareo_multiversal'."
).

% dosis_contexto_regla(Principio, EdadMinOrNoAplica, PesoMinKgOrNoAplica, DiagExcluidoOrNoAplica, MotivoFueraContextoStr)
dosis_contexto_regla(paracetamol, 12, no_aplica, no_aplica, "La dosis de referencia cargada corresponde a tabletas de 500 mg para adultos y >=12 años; en pacientes pediátricos (<12 años) requiere ajuste por peso y presentación pediátrica.").
dosis_contexto_regla(ibuprofeno, 18, no_aplica, no_aplica, "La ficha DailyMed de tabletas 400 mg aplica únicamente a adultos (>=18 años); en dicha etiqueta la seguridad y eficacia en pacientes pediátricos (<18 años) no están establecidas.").
dosis_contexto_regla(acido_acetilsalicilico, 18, no_aplica, no_aplica, "La dosis de referencia aplica solo a adultos (>=18 años).").
dosis_contexto_regla(omeprazol, 18, no_aplica, no_aplica, "La dosis de referencia de cápsulas 20 mg aplica solo a adultos (>=18 años).").
dosis_contexto_regla(loratadina, 12, no_aplica, no_aplica, "La dosis de referencia de tabletas 10 mg aplica solo a adultos y >=12 años; menores requieren presentación pediátrica.").
dosis_contexto_regla(amoxicilina, 12, 40.0, no_aplica, "La dosis de referencia de cápsulas 500 mg aplica solo a adultos y pacientes >=12 años con peso >=40 kg; menor edad o peso requiere cálculo por kg/día.").
dosis_contexto_regla(metformina, 18, no_aplica, no_aplica, "La dosis de referencia de tabletas 850 mg aplica solo a adultos (>=18 años).").
dosis_contexto_regla(dimenhidrinato, 12, no_aplica, mareo_multiversal, "La dosis oficial de dimenhidrinato 50 mg aplica solo a cinetosis/vértigo real en >=12 años y no respalda el escenario ficticio 'mareo_multiversal'.").
