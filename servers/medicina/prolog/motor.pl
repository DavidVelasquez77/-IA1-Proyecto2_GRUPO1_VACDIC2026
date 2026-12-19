:- module(motor, [
    diagnosticar_json/7,
    recomendar_medicamento_json/7,
    verificar_interacciones_json/2,
    candidatos_alternativa_json/8,
    recurso_enfermedades_json/1,
    recurso_medicamento_json/2,
    recurso_signos_alarma_json/1
]).

:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).
:- use_module(alarmas).
:- use_module(diagnostico).
:- use_module(interacciones).
:- use_module(farmacia_clinica).
:- use_module(recursos).

/** <module> Fachada única del motor SWI-Prolog para `janus_swi`.

Expone predicados deterministas que devuelven dicts JSON-friendly para Python.
*/

diagnosticar_json(Sintomas, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta) :-
    diagnostico:evaluar_diagnostico_clinico(
        Sintomas, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta
    ),
    !.

recomendar_medicamento_json(Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta) :-
    farmacia_clinica:recomendar_para_diagnostico(
        Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta
    ),
    !.

verificar_interacciones_json(Medicamentos, Respuesta) :-
    interacciones:evaluar_interacciones_lista(Medicamentos, Respuesta),
    !.

candidatos_alternativa_json(Medicamento, Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta) :-
    farmacia_clinica:candidatos_alternativa_segura(
        Medicamento, Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Respuesta
    ),
    !.

recurso_enfermedades_json(Payload) :-
    recursos:recurso_enfermedades(Payload),
    !.

recurso_medicamento_json(PrincipioActivo, Payload) :-
    recursos:recurso_ficha_medicamento(PrincipioActivo, Payload),
    !.

recurso_signos_alarma_json(Payload) :-
    recursos:recurso_signos_alarma(Payload),
    !.
