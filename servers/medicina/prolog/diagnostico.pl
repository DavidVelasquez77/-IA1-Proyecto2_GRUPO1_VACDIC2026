:- module(diagnostico, [
    evaluar_diagnostico_clinico/7
]).

:- use_module(library(lists)).
:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).
:- use_module(alarmas).

/** <module> Motor diagnóstico lógico trazable (adaptado de compatibilidad.pl y diagnostico.pl).

Evalúa exclusivamente en Prolog:
  1. Signos de alarma (si existen -> `referencia_prioritaria`, recomendaciones bloqueadas).
  2. Exclusiones diagnósticas explícitas.
  3. Criterios cumplidos y puntaje basado en reglas (ratio criterios satisfechos).
  4. Estado final (`referencia_prioritaria`, `resultado_valido` o `sin_resultados`).
*/

%! evaluar_diagnostico_clinico(+SintomasRaw, +Edad, +PesoKg, +Embarazo, +AlergiasRaw, +MedsRaw, -RespuestaDict) is det.
evaluar_diagnostico_clinico(SintomasRaw, _Edad, _PesoKg, _Embarazo, _AlergiasRaw, _MedsRaw, RespuestaDict) :-
    expandir_sintomas(SintomasRaw, SintomasNorm),
    alarmas:evaluar_alarmas_sintomas(SintomasRaw, RequiereRef, DestinoRef, AlarmasDicts),
    (   RequiereRef == true
    ->  armar_diagnostico_alarma(SintomasNorm, DestinoRef, AlarmasDicts, RespuestaDict)
    ;   evaluar_hipotesis(SintomasNorm, Compatibles, Descartados),
        (   Compatibles == []
        ->  RespuestaDict = _{
                estado: "sin_resultados",
                motivo: "sin_coincidencias_clinicas",
                requiere_referencia: false,
                destino_referencia: @(none),
                alarmas_detectadas: [],
                diagnosticos_compatibles: [],
                diagnosticos_descartados: Descartados,
                aviso_academico: "Ninguna enfermedad modelada alcanza criterios suficientes con los síntomas reportados; evaluación médica recomendada si persisten."
            }
        ;   RespuestaDict = _{
                estado: "resultado_valido",
                requiere_referencia: false,
                destino_referencia: @(none),
                alarmas_detectadas: [],
                diagnosticos_compatibles: Compatibles,
                diagnosticos_descartados: Descartados,
                aviso_academico: "Resultado académico con fines de simulación; no sustituye evaluación médica profesional."
            }
        )
    ).

armar_diagnostico_alarma(SintomasNorm, DestinoRef, AlarmasDicts, _{
    estado: "referencia_prioritaria",
    requiere_referencia: true,
    destino_referencia: DestinoStr,
    alarmas_detectadas: AlarmasDicts,
    recomendaciones: [],
    diagnosticos_compatibles: [
        _{
            enfermedad_id: "cuadro_febril_alarma_demo",
            nombre: "Cuadro agudo con signos de alarma (ficticio)",
            nivel_probabilidad: "alto",
            puntaje_reglas: 0.9,
            criterios_cumplidos: CriteriosStrs,
            reglas_activadas: ReglasStrs,
            origen_dato: "academico_fixture",
            justificacion: "Prioridad absoluta de referencia médica; bloqueada cualquier recomendación farmacológica."
        }
    ],
    diagnosticos_descartados: [],
    aviso_academico: "Ante signo de alarma se ordena referencia inmediata y no se recomiendan medicamentos."
}) :-
    atom_string(DestinoRef, DestinoStr),
    findall(C, (member(S, SintomasNorm), atom_string(S, C)), CriteriosBrutos),
    list_to_set(CriteriosBrutos, CriteriosStrs),
    findall(R, (member(A, AlarmasDicts), get_dict(regla_id, A, R)), ReglasStrs).

expandir_sintomas(SintomasRaw, SintomasExpandidos) :-
    maplist(hechos_auxiliar:normalizar_termino_aux, SintomasRaw, Base),
    findall(S, (member(B, Base), (S = B ; reglas_academicas:sinonimo_sintoma(B, S))), Todos),
    sort(Todos, SintomasExpandidos).

evaluar_hipotesis(SintomasNorm, CompatiblesOrdenados, Descartados) :-
    findall(
        cand(EnfId, NombreStr, Criterios, Cumplidos, ReglaDiag, OrigenDato, ExclMotivo, ExclRegla),
        (
            reglas_academicas:enfermedad_academica(EnfId, NombreStr, _Tipo, Criterios, ReglaDiag, OrigenDato),
            findall(C, (member(C, Criterios), memberchk(C, SintomasNorm)), Cumplidos),
            (   reglas_academicas:regla_exclusion_diagnostico(EnfId, ExclReq, ExclRegla, ExclMotivo),
                forall(member(ER, ExclReq), memberchk(ER, SintomasNorm))
            ->  true
            ;   ExclMotivo = none,
                ExclRegla = none
            ),
            (Cumplidos \= [] ; ExclMotivo \== none)
        ),
        Brutas
    ),
    clasificar_candidatas(Brutas, CompatiblesCrudos, Descartados),
    sort(1, @>=, CompatiblesCrudos, OrdenadosConClave),
    findall(Dict, member(_Clave-Dict, OrdenadosConClave), CompatiblesOrdenados).

clasificar_candidatas([], [], []).
clasificar_candidatas(
    [cand(EnfId, NombreStr, Criterios, Cumplidos, ReglaDiag, OrigenDato, none, none)|Resto],
    CompatiblesOut,
    DescartadosOut
) :-
    length(Criterios, Total),
    length(Cumplidos, N),
    Total > 0,
    Ratio is N / Total,
    clasificar_puntaje(N, Ratio, Total, NivelStr, Puntaje),
    (   (N >= 2 ; N == Total)
    ->  atom_string(EnfId, EnfStr),
        atom_string(ReglaDiag, ReglaStr),
        atom_string(OrigenDato, OrigenStr),
        maplist(atom_string, Cumplidos, CumplidosStr),
        (   Ratio >= 0.99
        ->  format(string(Justif), "Cumple los ~d criterios modelados en Prolog sin exclusiones activas.", [Total])
        ;   format(string(Justif), "Cumple ~d de ~d criterios modelados en Prolog sin exclusiones activas.", [N, Total])
        ),
        Dict = _{
            enfermedad_id: EnfStr,
            nombre: NombreStr,
            nivel_probabilidad: NivelStr,
            puntaje_reglas: Puntaje,
            criterios_cumplidos: CumplidosStr,
            reglas_activadas: [ReglaStr],
            origen_dato: OrigenStr,
            justificacion: Justif
        },
        CompatiblesOut = [key(Puntaje, N, EnfId)-Dict|CompatiblesResto]
    ;   CompatiblesOut = CompatiblesResto
    ),
    !,
    clasificar_candidatas(Resto, CompatiblesResto, DescartadosOut).
clasificar_candidatas(
    [cand(EnfId, _NombreStr, _Criterios, _Cumplidos, _ReglaDiag, _OrigenDato, ExclMotivo, ExclRegla)|Resto],
    CompatiblesOut,
    [DescDict|DescartadosResto]
) :-
    atom_string(EnfId, EnfStr),
    atom_string(ExclRegla, ReglaStr),
    DescDict = _{
        enfermedad_id: EnfStr,
        motivo: ExclMotivo,
        regla_id: ReglaStr
    },
    clasificar_candidatas(Resto, CompatiblesOut, DescartadosResto).

clasificar_puntaje(_N, Ratio, Total, "alto", Puntaje) :-
    Ratio >= 0.99,
    Total >= 2,
    !,
    Puntaje = 0.85.
clasificar_puntaje(_N, Ratio, _Total, "medio", Puntaje) :-
    Ratio >= 0.5,
    !,
    Puntaje is round(Ratio * 80) / 100.
clasificar_puntaje(_N, Ratio, _Total, "bajo", Puntaje) :-
    Puntaje is round(Ratio * 60) / 100.
