:- module(farmacia_clinica, [
    recomendar_para_diagnostico/7,
    candidatos_alternativa_segura/8,
    normalizar_booleano/2
]).

:- use_module(library(lists)).
:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).
:- use_module(interacciones).

/** <module> Recomendación segura, filtros de seguridad y alternativas (adaptado de farmacia.pl y farmacia_filtros.pl).

Aplica filtros independientes de:
  1. Alergia y reactividad cruzada.
  2. Contraindicación por diagnóstico.
  3. Edad mínima / máxima.
  4. Embarazo (sin asumir seguridad cuando falta documentación).
  5. Interacciones con medicamentos actuales (sin asumir ausencia cuando falta ficha).

Dosis oficial: consulta `dosis_oficial_ficha/4`; si no existe, devuelve
`dosis_referencia: {disponible: false, valor: null, fuente_oficial: null}`.
*/

normalizar_booleano(@(true), true) :- !.
normalizar_booleano(true, true) :- !.
normalizar_booleano(@(false), false) :- !.
normalizar_booleano(false, false) :- !.

%! recomendar_para_diagnostico(+DiagRaw, +Edad, +PesoKg, +EmbRaw, +AlergiasRaw, +MedsRaw, -RespuestaDict) is det.
recomendar_para_diagnostico(DiagRaw, Edad, PesoKg, EmbRaw, AlergiasRaw, MedsRaw, RespuestaDict) :-
    hechos_auxiliar:normalizar_termino_aux(DiagRaw, DiagAtom),
    normalizar_booleano(EmbRaw, Embarazo),
    maplist(interacciones:resolver_principio_canonico, AlergiasRaw, AlergiasNorm),
    maplist(interacciones:resolver_principio_canonico, MedsRaw, MedsNorm),
    (   diagnostico_con_alarma(DiagAtom)
    ->  armar_respuesta_alarma(DiagAtom, RespuestaDict)
    ;   candidatos_indicados(DiagAtom, Candidatos),
        (   Candidatos == []
        ->  resolver_sin_candidatos(DiagAtom, Embarazo, MedsNorm, RespuestaDict)
        ;   evaluar_candidatos(Candidatos, DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm,
                               Aptos, Descartados, DatosFaltantes),
            resolver_salida_recomendacion(DiagAtom, Edad, PesoKg, Aptos, Descartados, DatosFaltantes, RespuestaDict)
        )
    ).

diagnostico_con_alarma(cuadro_febril_alarma_demo) :- !.
diagnostico_con_alarma(DiagAtom) :-
    sub_atom(DiagAtom, _, _, _, alarma),
    !.
diagnostico_con_alarma(DiagAtom) :-
    sub_atom(DiagAtom, _, _, _, emergencia).

armar_respuesta_alarma(DiagAtom, _{
    estado: "referencia_prioritaria",
    diagnostico: DiagStr,
    requiere_referencia: true,
    destino_referencia: "emergencias",
    recomendaciones: [],
    descartados: [],
    motivo: "El diagnóstico implica signo de alarma activo; prioridad absoluta de referencia médica.",
    aviso_academico: "Ante signo de alarma se ordena referencia inmediata y no se recomiendan medicamentos."
}) :-
    atom_string(DiagAtom, DiagStr).

candidatos_indicados(DiagAtom, PrincipiosOrdenados) :-
    findall(
        Principio,
        reglas_academicas:medicamento_indicado(DiagAtom, Principio, _ReglaId),
        Brutos
    ),
    sort(Brutos, PrincipiosOrdenados).

resolver_sin_candidatos(DiagAtom, Embarazo, MedsNorm, RespuestaDict) :-
    atom_string(DiagAtom, DiagStr),
    faltantes_contexto_sin_ficha(DiagAtom, Embarazo, MedsNorm, Faltantes),
    (   Faltantes \= []
    ->  RespuestaDict = _{
            estado: "informacion_insuficiente",
            diagnostico: DiagStr,
            requiere_referencia: false,
            destino_referencia: @(none),
            recomendaciones: [],
            descartados: [],
            datos_faltantes: Faltantes,
            motivo: "La base clínica oficial pendiente del auxiliar no documenta seguridad ni dosis para este escenario; no se inventa autorización.",
            aviso_academico: "Ausencia de información clínica nunca equivale a seguridad ni autorización."
        }
    ;   RespuestaDict = _{
            estado: "sin_resultados",
            motivo: "sin_coincidencias_clinicas",
            diagnostico: DiagStr,
            requiere_referencia: false,
            destino_referencia: @(none),
            recomendaciones: [],
            descartados: [],
            aviso_academico: "No existen opciones farmacológicas modeladas para el diagnóstico solicitado."
        }
    ).

faltantes_contexto_sin_ficha(DiagAtom, Embarazo, MedsNorm, Faltantes) :-
    (   Embarazo == true
    ->  F1 = ["dosis_oficial_embarazo"]
    ;   F1 = []
    ),
    findall(
        FMed,
        (
            member(M, MedsNorm),
            \+ reglas_academicas:principio_conocido_interacciones(M),
            atom_string(M, MStr),
            string_concat("interaccion_", MStr, FMed)
        ),
        F2
    ),
    (   (F1 == [], F2 == [], sub_atom(DiagAtom, _, _, _, sin_ficha))
    ->  F3 = ["ficha_clinica_oficial_diagnostico"]
    ;   F3 = []
    ),
    append([F1, F2, F3], FaltantesBrutos),
    list_to_set(FaltantesBrutos, Faltantes).

evaluar_candidatos([], _Diag, _Edad, _Emb, _Alergias, _Meds, [], [], []).
evaluar_candidatos(
    [Principio|Resto], DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm,
    AptosOut, DescartadosOut, FaltantesOut
) :-
    evaluar_filtros_principio(Principio, DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm, DescartesP, FaltantesP),
    evaluar_candidatos(Resto, DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm, AptosR, DescR, FaltR),
    (   DescartesP == [], FaltantesP == []
    ->  AptosOut = [Principio|AptosR],
        DescartadosOut = DescR,
        FaltantesOut = FaltR
    ;   AptosOut = AptosR,
        append(DescartesP, DescR, DescartadosOut),
        append(FaltantesP, FaltR, FaltantesTmp),
        list_to_set(FaltantesTmp, FaltantesOut)
    ).

evaluar_filtros_principio(Principio, DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm, Descartes, Faltantes) :-
    filtro_alergia(Principio, AlergiasNorm, DAlergia),
    filtro_contraindicacion(Principio, DiagAtom, DContra),
    filtro_edad(Principio, Edad, DEdad),
    filtro_embarazo(Principio, Embarazo, DEmb, FEmb),
    filtro_interacciones_paciente(Principio, MedsNorm, DInter, FInter),
    append([DAlergia, DContra, DEdad, DEmb, DInter], Descartes),
    append(FEmb, FInter, Faltantes).

% --- 1. Alergias ---
filtro_alergia(Principio, AlergiasNorm, Descartes) :-
    reglas_academicas:medicamento_ficha(Principio, _Nom, Clase, _Rec, _Sim, _Orig, _ReglaBase),
    findall(
        _{
            principio_activo: PStr,
            categoria_descarte: "alergia",
            motivo: MotivoStr,
            regla_id: ReglaStr
        },
        (
            member(Alergia, AlergiasNorm),
            (
                Alergia == Principio,
                atom_concat(r_desc_alergia_, Principio, ReglaId),
                format(string(MotivoStr), "Paciente reporta alergia directa a ~w.", [Principio])
            ;   Alergia == Clase,
                atom_concat(r_desc_alergia_clase_, Alergia, ReglaId),
                format(string(MotivoStr), "Paciente reporta alergia a la clase terapéutica ~w.", [Alergia])
            ;   reglas_academicas:medicamento_alergia_cruzada_regla(Principio, Alergia, ReglaId),
                format(string(MotivoStr), "Alergia a ~w registrada en el paciente (reactividad cruzada académica).", [Alergia])
            ),
            atom_string(Principio, PStr),
            atom_string(ReglaId, ReglaStr)
        ),
        Brutos
    ),
    list_to_set(Brutos, Descartes),
    !.
filtro_alergia(_, _, []).

% --- 2. Contraindicación por diagnóstico ---
filtro_contraindicacion(Principio, DiagAtom, [_{
    principio_activo: PStr,
    categoria_descarte: "contraindicacion",
    motivo: MotivoStr,
    regla_id: ReglaStr
}]) :-
    reglas_academicas:medicamento_contraindicacion_regla(Principio, DiagAtom, ReglaId, MotivoStr),
    !,
    atom_string(Principio, PStr),
    atom_string(ReglaId, ReglaStr).
filtro_contraindicacion(_, _, []).

% --- 3. Edad ---
filtro_edad(Principio, Edad, [_{
    principio_activo: PStr,
    categoria_descarte: "edad",
    motivo: MotivoStr,
    regla_id: ReglaStr
}]) :-
    reglas_academicas:medicamento_limite_edad(Principio, MinEdad, MaxEdad, ReglaId),
    (   (MinEdad \== no_aplica, Edad < MinEdad)
    ;   (MaxEdad \== no_aplica, Edad > MaxEdad)
    ),
    !,
    atom_string(Principio, PStr),
    atom_string(ReglaId, ReglaStr),
    format(string(MotivoStr), "Edad del paciente (~w años) fuera del rango académico seguro (~w..~w).", [Edad, MinEdad, MaxEdad]).
filtro_edad(_, _, []).

% --- 4. Embarazo ---
filtro_embarazo(Principio, true, [_{
    principio_activo: PStr,
    categoria_descarte: "embarazo",
    motivo: "Contraindicado o no recomendado en embarazo según regla académica.",
    regla_id: ReglaStr
}], []) :-
    reglas_academicas:medicamento_limite_embarazo(Principio, no, ReglaId),
    !,
    atom_string(Principio, PStr),
    atom_string(ReglaId, ReglaStr).
filtro_embarazo(Principio, true, [], []) :-
    reglas_academicas:medicamento_limite_embarazo(Principio, si, _ReglaId),
    !.
filtro_embarazo(Principio, true, [], [FaltanteStr]) :-
    reglas_academicas:medicamento_limite_embarazo(Principio, evaluacion_medica, _ReglaId),
    !,
    atom_string(Principio, PStr),
    string_concat("evaluacion_medica_embarazo_", PStr, FaltanteStr).
filtro_embarazo(Principio, true, [], [FaltanteStr]) :-
    !,
    atom_string(Principio, PStr),
    string_concat("seguridad_embarazo_", PStr, FaltanteStr).
filtro_embarazo(_, false, [], []).

% --- 5. Interacciones con medicamentos actuales ---
filtro_interacciones_paciente(Principio, MedsNorm, Descartes, Faltantes) :-
    findall(
        _{
            principio_activo: PStr,
            categoria_descarte: "interaccion",
            motivo: MotivoStr,
            regla_id: ReglaStr
        },
        (
            member(MedActual, MedsNorm),
            interacciones:par_ordenado(Principio, MedActual, P1, P2),
            (   reglas_academicas:interaccion_documentada(P1, P2, Grav, ReglaId, Explicacion)
            ;   reglas_academicas:interaccion_documentada(P2, P1, Grav, ReglaId, Explicacion)
            ),
            atom_string(Principio, PStr),
            atom_string(ReglaId, ReglaStr),
            atom_string(MedActual, MStr),
            format(string(MotivoStr), "Interacción ~w con ~w: ~s", [Grav, MStr, Explicacion])
        ),
        DescartesBrutos
    ),
    list_to_set(DescartesBrutos, Descartes),
    findall(
        FaltStr,
        (
            member(MedActual, MedsNorm),
            (   \+ reglas_academicas:principio_conocido_interacciones(Principio)
            ;   \+ reglas_academicas:principio_conocido_interacciones(MedActual)
            ),
            atom_string(MedActual, MStr),
            string_concat("interaccion_", MStr, FaltStr)
        ),
        FaltBrutos
    ),
    list_to_set(FaltBrutos, Faltantes).

resolver_salida_recomendacion(DiagAtom, _Edad, _PesoKg, [], Descartados, Faltantes, RespuestaDict) :-
    Faltantes \= [],
    !,
    atom_string(DiagAtom, DiagStr),
    RespuestaDict = _{
        estado: "informacion_insuficiente",
        diagnostico: DiagStr,
        requiere_referencia: false,
        destino_referencia: @(none),
        recomendaciones: [],
        descartados: Descartados,
        datos_faltantes: Faltantes,
        motivo: "Faltan datos clínicos oficiales verificables o se requiere valoración médica individualizada (embarazo, dosis o interacciones) para recomendar de forma segura.",
        aviso_academico: "Ausencia de información clínica nunca equivale a seguridad ni autorización."
    }.
resolver_salida_recomendacion(DiagAtom, _Edad, _PesoKg, [], Descartados, [], RespuestaDict) :-
    !,
    atom_string(DiagAtom, DiagStr),
    RespuestaDict = _{
        estado: "sin_resultados",
        motivo: "sin_opcion_segura",
        diagnostico: DiagStr,
        requiere_referencia: false,
        destino_referencia: @(none),
        recomendaciones: [],
        descartados: Descartados,
        aviso_academico: "Todas las opciones evaluadas fueron descartadas por seguridad clínica; se sugiere valoración médica."
    }.
resolver_salida_recomendacion(DiagAtom, Edad, PesoKg, Aptos, Descartados, _Faltantes, RespuestaDict) :-
    atom_string(DiagAtom, DiagStr),
    maplist(construir_item_recomendacion(DiagAtom, Edad, PesoKg), Aptos, RecDicts),
    (   exists_simulated(RecDicts)
    ->  EsSimulado = true,
        AvisoStr = "Simulación académica con medicamento ficticio; no sustituye criterio médico."
    ;   all_have_verified_dose(RecDicts)
    ->  EsSimulado = false,
        AvisoStr = "Recomendación académica basada en hechos del paquete auxiliar, reglas de seguridad y dosis de referencia verificables; validar siempre con criterio médico."
    ;   EsSimulado = false,
        AvisoStr = "Recomendación académica basada en hechos del paquete auxiliar y reglas sintéticas; parte de las dosis oficiales sigue pendiente de ficha verificable."
    ),
    RespuestaDict = _{
        estado: "resultado_valido",
        diagnostico: DiagStr,
        requiere_referencia: false,
        destino_referencia: @(none),
        es_simulado: EsSimulado,
        recomendaciones: RecDicts,
        descartados: Descartados,
        aviso_academico: AvisoStr
    }.

exists_simulated(RecDicts) :-
    member(R, RecDicts),
    get_dict(es_simulado, R, true),
    !.

all_have_verified_dose([R | Rest]) :-
    !,
    forall(member(Item, [R | Rest]), (
        get_dict(dosis_referencia, Item, Dosis),
        get_dict(disponible, Dosis, true)
    )).
all_have_verified_dose([]) :- fail.

construir_item_recomendacion(DiagAtom, Edad, PesoKg, Principio, Dict) :-
    reglas_academicas:medicamento_ficha(Principio, NombreRef, _Clase, _Rec, EsSimulado, OrigenDato, ReglaBase),
    (   reglas_academicas:medicamento_indicado(DiagAtom, Principio, ReglaInd)
    ->  ReglaFinal = ReglaInd
    ;   ReglaFinal = ReglaBase
    ),
    dosis_para_principio(Principio, DiagAtom, Edad, PesoKg, DosisDict),
    atom_string(Principio, PStr),
    atom_string(ReglaFinal, ReglaStr),
    atom_string(OrigenDato, OrigenStr),
    (   EsSimulado == true
    ->  Justif = "Opción ficticia compatible en Prolog sin alergia ni interacción activa."
    ;   Justif = "Opción compatible en Prolog sin contraindicaciones ni interacciones activas detectadas."
    ),
    Dict = _{
        principio_activo: PStr,
        nombre_referencia: NombreRef,
        es_simulado: EsSimulado,
        origen_dato: OrigenStr,
        dosis_referencia: DosisDict,
        regla_id: ReglaStr,
        justificacion: Justif
    }.

dosis_fuera_de_contexto(Principio, DiagAtom, Edad, PesoKg, MotivoNoAplica) :-
    reglas_academicas:dosis_contexto_regla(Principio, EdadMin, PesoMin, DiagExcl, MotivoNoAplica),
    (   (EdadMin \== no_aplica, Edad < EdadMin)
    ;   (PesoMin \== no_aplica, PesoKg < PesoMin)
    ;   (DiagExcl \== no_aplica, DiagAtom == DiagExcl)
    ),
    !.

dosis_para_principio(Principio, DiagAtom, Edad, PesoKg, _{
    disponible: false,
    valor: @(none),
    fuente_oficial: @(none),
    url_fuente: @(none),
    contexto: ContextoStr,
    motivo: MotivoNoAplica
}) :-
    reglas_academicas:dosis_oficial_ficha(Principio, _ValorStr, _FuenteStr, _UrlStr, ContextoStr),
    dosis_fuera_de_contexto(Principio, DiagAtom, Edad, PesoKg, MotivoNoAplica),
    !.
dosis_para_principio(Principio, _DiagAtom, _Edad, _PesoKg, _{
    disponible: true,
    valor: ValorStr,
    fuente_oficial: FuenteStr,
    url_fuente: UrlStr,
    contexto: ContextoStr,
    motivo: "Dosis de referencia respaldada por fuente oficial verificable y compatible con el contexto del paciente."
}) :-
    reglas_academicas:dosis_oficial_ficha(Principio, ValorStr, FuenteStr, UrlStr, ContextoStr),
    !.
dosis_para_principio(_, _DiagAtom, _Edad, _PesoKg, _{
    disponible: false,
    valor: @(none),
    fuente_oficial: @(none),
    url_fuente: @(none),
    contexto: @(none),
    motivo: "Dosis de referencia sin documentar: pendiente de ficha verificable o concentración específica del producto."
}).

%! candidatos_alternativa_segura(+MedRaw, +DiagRaw, +Edad, +PesoKg, +EmbRaw, +AlergiasRaw, +MedsRaw, -RespuestaProlog) is det.
%
%  Evalúa en Prolog qué principios alternativos seguros (incluyendo el mismo
%  principio activo solo si NO está contraindicado para el paciente) pueden
%  verificarse luego contra el inventario de la sucursal solicitada.
candidatos_alternativa_segura(MedRaw, DiagRaw, Edad, PesoKg, EmbRaw, AlergiasRaw, MedsRaw, RespuestaProlog) :-
    interacciones:resolver_principio_canonico(MedRaw, MedOrigPrincipio),
    hechos_auxiliar:normalizar_termino_aux(DiagRaw, DiagAtom),
    normalizar_booleano(EmbRaw, Embarazo),
    maplist(interacciones:resolver_principio_canonico, AlergiasRaw, AlergiasNorm),
    maplist(interacciones:resolver_principio_canonico, MedsRaw, MedsNorm),
    (   diagnostico_con_alarma(DiagAtom)
    ->  atom_string(DiagAtom, DiagStr),
        RespuestaProlog = _{
            estado: "referencia_prioritaria",
            diagnostico: DiagStr,
            requiere_referencia: true,
            destino_referencia: "emergencias",
            candidatos_seguros: [],
            descartados: [],
            aviso_academico: "Ante signo de alarma se ordena referencia inmediata y no se sugieren alternativas."
        }
    ;   candidatos_indicados(DiagAtom, Indicados),
        evaluar_candidatos(Indicados, DiagAtom, Edad, Embarazo, AlergiasNorm, MedsNorm,
                           Aptos, Descartados, Faltantes),
        separar_principio_original(Aptos, MedOrigPrincipio, MismoPrincipioApto, OtrosAptos),
        append(MismoPrincipioApto, OtrosAptos, CandidatosAptos),
        (   CandidatosAptos == [], Faltantes \= []
        ->  EstadoStr = "informacion_insuficiente"
        ;   CandidatosAptos == []
        ->  EstadoStr = "sin_resultados"
        ;   EstadoStr = "resultado_valido"
        ),
        maplist(construir_item_recomendacion(DiagAtom, Edad, PesoKg), CandidatosAptos, CandidatoDicts),
        atom_string(MedOrigPrincipio, MedOrigStr),
        atom_string(DiagAtom, DiagStr),
        RespuestaProlog = _{
            estado: EstadoStr,
            medicamento_original_principio: MedOrigStr,
            diagnostico: DiagStr,
            requiere_referencia: false,
            destino_referencia: @(none),
            candidatos_seguros: CandidatoDicts,
            descartados: Descartados,
            datos_faltantes: Faltantes,
            aviso_academico: "Alternativas filtradas en Prolog; disponibilidad sujeta a inventario vigente en sucursal."
        }
    ).

separar_principio_original(Aptos, Orig, [Orig], Resto) :-
    memberchk(Orig, Aptos),
    !,
    exclude(==(Orig), Aptos, Resto).
separar_principio_original(Aptos, _Orig, [], Aptos).
