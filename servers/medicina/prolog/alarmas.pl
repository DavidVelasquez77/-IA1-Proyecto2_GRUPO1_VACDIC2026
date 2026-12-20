:- module(alarmas, [
    evaluar_alarmas_sintomas/4,
    catalogo_signos_alarma/1
]).

:- use_module(library(lists)).
:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).

/** <module> Evaluación prioritaria de signos de alarma (adaptado de alarmas.pl).

Prioridad absoluta: cualquier síntoma o hallazgo de alarma presente en la
entrada del paciente activa `requiere_referencia = true`, determina el
destino (`emergencias` prevalece sobre `medico`) y bloquea recomendaciones
farmacológicas.
*/

%! evaluar_alarmas_sintomas(+SintomasRaw, -RequiereRef, -DestinoRef, -AlarmasDicts) is det.
evaluar_alarmas_sintomas(SintomasRaw, RequiereRef, DestinoRef, AlarmasDicts) :-
    is_list(SintomasRaw),
    maplist(hechos_auxiliar:normalizar_termino_aux, SintomasRaw, SintomasNorm),
    findall(
        alarma_item(AlarmaId, ReglaId, Destino, Sintoma),
        (
            member(Sintoma, SintomasNorm),
            reglas_academicas:regla_alarma(Sintoma, AlarmaId, ReglaId, Destino)
        ),
        Brutas
    ),
    sort(Brutas, Ordenadas),
    (   Ordenadas == []
    ->  RequiereRef = false,
        DestinoRef = @(none),
        AlarmasDicts = []
    ;   RequiereRef = true,
        resolver_destino(Ordenadas, DestinoRef),
        maplist(alarma_a_dict, Ordenadas, AlarmasDicts)
    ).

resolver_destino(Alarmas, emergencias) :-
    member(alarma_item(_, _, emergencias, _), Alarmas),
    !.
resolver_destino([alarma_item(_, _, Destino, _)|_], Destino).

alarma_a_dict(alarma_item(AlarmaId, ReglaId, Destino, Sintoma), _{
    alarma_id: AlarmaIdStr,
    regla_id: ReglaIdStr,
    sintoma_activador: SintomaStr,
    destino_referencia: DestinoStr,
    origen_dato: "academico_fixture",
    motivo: MotivoStr
}) :-
    atom_string(AlarmaId, AlarmaIdStr),
    atom_string(ReglaId, ReglaIdStr),
    atom_string(Sintoma, SintomaStr),
    atom_string(Destino, DestinoStr),
    (   Destino == emergencias
    ->  MotivoStr = "Signos de alarma compatibles con cuadro agudo que requiere atención urgente."
    ;   MotivoStr = "Signos de alarma que requieren evaluación médica presencial."
    ).

%! catalogo_signos_alarma(-Catalogo) is det.
catalogo_signos_alarma(Catalogo) :-
    findall(
        _{
            sintoma: SintomaStr,
            alarma_id: AlarmaIdStr,
            regla_id: ReglaIdStr,
            destino_referencia: DestinoStr,
            origen_dato: "academico_fixture"
        },
        (
            reglas_academicas:regla_alarma(Sintoma, AlarmaId, ReglaId, Destino),
            atom_string(Sintoma, SintomaStr),
            atom_string(AlarmaId, AlarmaIdStr),
            atom_string(ReglaId, ReglaIdStr),
            atom_string(Destino, DestinoStr)
        ),
        Catalogo
    ).
