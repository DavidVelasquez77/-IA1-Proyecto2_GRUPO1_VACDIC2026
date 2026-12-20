:- module(interacciones, [
    evaluar_interacciones_lista/2,
    resolver_principio_canonico/2,
    par_ordenado/4
]).

:- use_module(library(lists)).
:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).

/** <module> Evaluación lógica de interacciones medicamento-medicamento.

Evalúa todos los pares únicos de una lista de medicamentos y distingue de forma
explícita entre:
  - interacción documentada (`pares_con_interaccion`),
  - ambos principios conocidos sin interacción documentada (`pares_sin_interaccion_documentada`),
  - al menos un medicamento sin ficha suficiente (`pares_sin_fuente_suficiente` -> `informacion_insuficiente`).
*/

%! resolver_principio_canonico(+Raw, -PrincipioAtom) is det.
resolver_principio_canonico(Raw, PrincipioAtom) :-
    hechos_auxiliar:normalizar_termino_aux(Raw, Norm),
    (   reglas_academicas:alias_medicamento(Norm, Canon)
    ->  PrincipioAtom = Canon
    ;   reglas_academicas:medicamento_ficha(Norm, _, _, _, _, _, _)
    ->  PrincipioAtom = Norm
    ;   PrincipioAtom = Norm
    ).

par_ordenado(A, B, A, B) :- A @=< B, !.
par_ordenado(A, B, B, A).

%! evaluar_interacciones_lista(+MedsRaw, -RespuestaDict) is det.
evaluar_interacciones_lista(MedsRaw, RespuestaDict) :-
    maplist(resolver_principio_canonico, MedsRaw, MedsCanonRaw),
    list_to_set(MedsCanonRaw, MedsCanon),
    generar_pares(MedsCanon, Pares),
    clasificar_pares(Pares, ConInter, SinInter, SinFuente),
    (   SinFuente \= []
    ->  EstadoStr = "informacion_insuficiente"
    ;   EstadoStr = "resultado_valido"
    ),
    RespuestaDict = _{
        estado: EstadoStr,
        medicamentos_evaluados: MedsStr,
        pares_con_interaccion: ConInter,
        pares_sin_interaccion_documentada: SinInter,
        pares_sin_fuente_suficiente: SinFuente,
        aviso_academico: "Verificación académica basada en hechos modelados; consultar profesional ante duda clínica."
    },
    maplist(atom_string, MedsCanon, MedsStr).

generar_pares([], []).
generar_pares([X|Resto], Pares) :-
    findall(X-Y, member(Y, Resto), ParesX),
    generar_pares(Resto, ParesResto),
    append(ParesX, ParesResto, Pares).

clasificar_pares([], [], [], []).
clasificar_pares([A-B|Resto], ConInterOut, SinInterOut, SinFuenteOut) :-
    par_ordenado(A, B, P1, P2),
    atom_string(A, AStr),
    atom_string(B, BStr),
    (   (
            reglas_academicas:interaccion_documentada(P1, P2, Grav, ReglaId, Explicacion)
        ;   reglas_academicas:interaccion_documentada(P2, P1, Grav, ReglaId, Explicacion)
        )
    ->  atom_string(Grav, GravStr),
        atom_string(ReglaId, ReglaStr),
        Item = _{
            medicamento_a: AStr,
            medicamento_b: BStr,
            gravedad: GravStr,
            explicacion: Explicacion,
            regla_id: ReglaStr,
            origen_dato: "academico_fixture"
        },
        ConInterOut = [Item|ConResto],
        SinInterOut = SinResto,
        SinFuenteOut = FuenteResto
    ;   (   reglas_academicas:principio_conocido_interacciones(A),
            reglas_academicas:principio_conocido_interacciones(B)
        )
    ->  Item = _{
            medicamento_a: AStr,
            medicamento_b: BStr,
            estado_par: "sin_interaccion_documentada",
            origen_dato: "academico_fixture"
        },
        ConInterOut = ConResto,
        SinInterOut = [Item|SinResto],
        SinFuenteOut = FuenteResto
    ;   Item = _{
            medicamento_a: AStr,
            medicamento_b: BStr,
            motivo: "Uno o ambos principios carecen de ficha oficial de interacciones; ausencia de registro no implica seguridad.",
            origen_dato: "sin_fuente_oficial"
        },
        ConInterOut = ConResto,
        SinInterOut = SinResto,
        SinFuenteOut = [Item|FuenteResto]
    ),
    !,
    clasificar_pares(Resto, ConResto, SinResto, FuenteResto).
