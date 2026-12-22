:- module(recursos, [
    recurso_enfermedades/1,
    recurso_ficha_medicamento/2,
    recurso_signos_alarma/1
]).

:- use_module(library(lists)).
:- use_module(hechos_auxiliar).
:- use_module(reglas_academicas).
:- use_module(alarmas).
:- use_module(interacciones).

/** <module> Proveedor lógico de los 3 recursos MCP de Medicina.

Expone:
  - `medicina://enfermedades`
  - `medicina://medicamentos/{principio_activo}`
  - `medicina://signos-alarma`
*/

%! recurso_enfermedades(-Payload) is det.
recurso_enfermedades(_{
    fuente_paquete_auxiliar: "db/farmacia/paquete/02_datos_ejemplo.sql",
    enfermedades: Lista,
    aviso_academico: "Catálogo académico y ficticio para aprendizaje; no sustituye evaluación médica."
}) :-
    findall(
        _{
            enfermedad_id: IdStr,
            nombre: NombreStr,
            origen: OrigenTipoStr,
            origen_dato: OrigenDatoStr,
            criterios_diagnostico: CritStrs,
            criterios_exclusion: ExclStrs
        },
        (
            reglas_academicas:enfermedad_academica(EnfId, NombreStr, OrigenTipo, Criterios, _Regla, OrigenDato),
            atom_string(EnfId, IdStr),
            atom_string(OrigenTipo, OrigenTipoStr),
            atom_string(OrigenDato, OrigenDatoStr),
            maplist(atom_string, Criterios, CritStrs),
            findall(
                ExclStr,
                (
                    reglas_academicas:regla_exclusion_diagnostico(EnfId, ExclSints, _R, _M),
                    member(ES, ExclSints),
                    atom_string(ES, ExclStr)
                ),
                ExclBrutos
            ),
            list_to_set(ExclBrutos, ExclStrs)
        ),
        Lista
    ).

%! recurso_ficha_medicamento(+PrincipioRaw, -Payload) is det.
recurso_ficha_medicamento(PrincipioRaw, Payload) :-
    interacciones:resolver_principio_canonico(PrincipioRaw, Principio),
    (   reglas_academicas:medicamento_ficha(Principio, NombreRef, Clase, ReqReceta, EsSimulado, OrigenDato, _ReglaBase)
    ->  findall(DiagStr, (reglas_academicas:medicamento_indicado(D, Principio, _), atom_string(D, DiagStr)), IndBrutas),
        list_to_set(IndBrutas, Indicaciones),
        findall(ContraStr, (
            reglas_academicas:medicamento_contraindicacion_regla(Principio, C, _, M),
            atom_string(C, CStr),
            format(string(ContraStr), "~s: ~s", [CStr, M])
        ), Contraindicaciones),
        findall(InterDict, (
            (   reglas_academicas:interaccion_documentada(Principio, Otro, Grav, Regla, Exp)
            ;   reglas_academicas:interaccion_documentada(Otro, Principio, Grav, Regla, Exp)
            ),
            atom_string(Otro, OtroStr),
            atom_string(Grav, GravStr),
            atom_string(Regla, ReglaStr),
            InterDict = _{con: OtroStr, gravedad: GravStr, regla_id: ReglaStr, explicacion: Exp}
        ), Interacciones),
        (   reglas_academicas:dosis_oficial_ficha(Principio, ValorStr, FuenteStr, UrlStr, ContextoStr)
        ->  Dosis = _{
                disponible: true,
                valor: ValorStr,
                fuente_oficial: FuenteStr,
                url_fuente: UrlStr,
                contexto: ContextoStr,
                motivo: "Dosis de referencia respaldada por fuente oficial verificable."
            },
            AvisoPendientes = "Ficha clínica con dosis de referencia verificable y reglas académicas de seguridad; validar edad, peso y juicio clínico antes de administrar."
        ;   Dosis = _{
                disponible: false,
                valor: @(none),
                fuente_oficial: @(none),
                url_fuente: @(none),
                contexto: @(none),
                motivo: "Dosis de referencia sin documentar: pendiente de ficha verificable o concentración específica del producto."
            },
            AvisoPendientes = "Datos clínicos oficiales parciales o pendientes de fuente verificable; no inventar dosis ni seguridad no documentada."
        ),
        (   reglas_academicas:medicamento_limite_edad(Principio, EdadMin, EdadMax, _)
        ->  (EdadMin == no_aplica -> EMinOut = @(none) ; EMinOut = EdadMin),
            (EdadMax == no_aplica -> EMaxOut = @(none) ; EMaxOut = EdadMax)
        ;   EMinOut = @(none),
            EMaxOut = @(none)
        ),
        (   reglas_academicas:medicamento_limite_embarazo(Principio, EmbSeg, _)
        ->  (   EmbSeg == si -> EmbOut = "documentado_compatible_academico"
            ;   EmbSeg == evaluacion_medica -> EmbOut = "requiere_evaluacion_medica"
            ;   EmbOut = "no_recomendado_o_contraindicado"
            )
        ;   EmbOut = "pendiente_fuente_oficial"
        ),
        atom_string(Principio, PStr),
        atom_string(Clase, ClaseStr),
        atom_string(OrigenDato, OrigenStr),
        Payload = _{
            encontrado: true,
            principio_activo: PStr,
            nombre_referencia: NombreRef,
            clase_terapeutica: ClaseStr,
            requiere_receta: ReqReceta,
            es_simulado: EsSimulado,
            indicaciones: Indicaciones,
            contraindicaciones: Contraindicaciones,
            interacciones: Interacciones,
            restricciones: _{edad_minima: EMinOut, edad_maxima: EMaxOut, embarazo: EmbOut},
            dosis_referencia: Dosis,
            fuente: OrigenStr,
            aviso_datos_pendientes: AvisoPendientes
        }
    ;   atom_string(Principio, PStr),
        Payload = _{
            encontrado: false,
            principio_activo: PStr,
            motivo: "No existe ficha registrada para el principio activo solicitado."
        }
    ).

%! recurso_signos_alarma(-Payload) is det.
recurso_signos_alarma(_{
    signos_alarma: Catalogo,
    regla_general: "Ante cualquier signo de alarma se prioriza referencia inmediata y se bloquean recomendaciones farmacológicas.",
    aviso_academico: "Catálogo académico de signos de alarma."
}) :-
    alarmas:catalogo_signos_alarma(Catalogo).
