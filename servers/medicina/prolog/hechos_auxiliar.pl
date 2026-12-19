:- module(hechos_auxiliar, [
    aux_enfermedad/5,
    aux_producto/6,
    aux_producto_enfermedad/2,
    aux_fuente_oficial_clinica/2,
    normalizar_termino_aux/2
]).

:- use_module(library(lists)).

/** <module> Hechos declarativos provenientes del paquete del auxiliar.

Derivado exclusivamente de las tablas `farmacia.enfermedad`,
`farmacia.producto` y `farmacia.producto_enfermedad` en
`db/farmacia/paquete/02_datos_ejemplo.sql`.

Toda regla o ficha posológica/contraindicación que NO existe en dicho SQL
permanece marcada explícitamente como `pendiente` (`sin_fuente_oficial`).
*/

%! aux_fuente_oficial_clinica(?TipoDato, ?Estado) is nondet.
%  Registra explícitamente qué cobertura clínica falta en el paquete inicial.
aux_fuente_oficial_clinica(enfermedad, disponible_auxiliar_paquete).
aux_fuente_oficial_clinica(producto, disponible_auxiliar_paquete).
aux_fuente_oficial_clinica(producto_enfermedad, disponible_auxiliar_paquete).
aux_fuente_oficial_clinica(dosis_oficial, sin_fuente_oficial).
aux_fuente_oficial_clinica(contraindicaciones_oficiales, sin_fuente_oficial).
aux_fuente_oficial_clinica(interacciones_oficiales, sin_fuente_oficial).

%! aux_enfermedad(?IdAtom, ?NombreStr, ?OrigenEnf, ?SintomasAtomos, ?Gravedad) is nondet.
%  Las 12 enfermedades de `farmacia.enfermedad` (7 comunes, 5 ficticias).
aux_enfermedad(gripe, "Gripe", comun, [fiebre, dolor_de_cuerpo, congestion, tos], moderada).
aux_enfermedad(dolor_de_cabeza, "Dolor de cabeza", comun, [dolor_de_cabeza, sensibilidad_a_la_luz], leve).
aux_enfermedad(diarrea_aguda, "Diarrea aguda", comun, [evacuaciones_liquidas, deshidratacion], moderada).
aux_enfermedad(gastritis, "Gastritis", comun, [ardor_de_estomago, acidez, nausea], leve).
aux_enfermedad(faringitis_bacteriana, "Faringitis bacteriana", comun, [dolor_de_garganta_intenso, fiebre, placas_blancas], moderada).
aux_enfermedad(alergia_estacional, "Alergia estacional", comun, [estornudos, picazon_de_ojos, congestion], leve).
aux_enfermedad(diabetes_tipo_2, "Diabetes tipo 2", comun, [sed, orina_frecuente, glucosa_alta], grave).
aux_enfermedad(fiebre_gamma, "Fiebre gamma", ficticia, [piel_verdosa, irritabilidad, fuerza_descontrolada], grave).
aux_enfermedad(simbiosis_parasitaria, "Simbiosis parasitaria", ficticia, [manchas_negras_en_la_piel, voz_doble, hambre_intensa], grave).
aux_enfermedad(fatiga_de_vibranio, "Fatiga de vibranio", ficticia, [cansancio_despues_de_usar_trajes_de_vibranio], leve).
aux_enfermedad(mareo_multiversal, "Mareo multiversal", ficticia, [vertigo, nausea_despues_de_saltar_entre_universos], leve).
aux_enfermedad(fiebre_de_doom, "Fiebre de Doom", ficticia, [piel_metalica, delirios_de_grandeza, deseo_de_gobernar_el_mundo], grave).

%! aux_producto(?ProductoId, ?NombreStr, ?PrincipioAtom, ?PresentacionStr, ?CategoriaStr, ?RequiereReceta) is nondet.
%  Los 19 productos de `farmacia.producto` en el paquete del auxiliar.
aux_producto(1, "Aspirina", acido_acetilsalicilico, "tabletas 500 mg x 20", "analgésico", false).
aux_producto(2, "Ácido acetilsalicílico", acido_acetilsalicilico, "tabletas 500 mg x 20", "analgésico", false).
aux_producto(3, "Acetaminofén", paracetamol, "tabletas 500 mg x 24", "analgésico", false).
aux_producto(4, "Ibuprofeno", ibuprofeno, "tabletas 400 mg x 20", "analgésico", false).
aux_producto(5, "Antigripal", paracetamol_fenilefrina, "sobres x 10", "antigripal", false).
aux_producto(6, "Jarabe para la tos", dextrometorfano, "frasco 120 ml", "antigripal", false).
aux_producto(7, "Pañuelos desechables", no_aplica, "caja x 100", "cuidado personal", false).
aux_producto(8, "Vitamina C", acido_ascorbico, "tabletas efervescentes x 10", "vitaminas", false).
aux_producto(9, "Suero oral", sales_de_rehidratacion, "sobre 1 L", "gastrointestinal", false).
aux_producto(10, "Omeprazol", omeprazol, "cápsulas 20 mg x 14", "gastrointestinal", false).
aux_producto(11, "Amoxicilina", amoxicilina, "cápsulas 500 mg x 21", "antibiótico", true).
aux_producto(12, "Loratadina", loratadina, "tabletas 10 mg x 10", "antialérgico", false).
aux_producto(13, "Metformina", metformina, "tabletas 850 mg x 30", "crónicos", true).
aux_producto(14, "Bloqueador solar", no_aplica, "tubo 120 ml", "cuidado personal", false).
aux_producto(15, "Suero Antigamma", gammaglobulina_estabilizada, "ampolla 10 ml", "especialidades", true).
aux_producto(16, "Simbiolax", resonador_sonico_oral, "cápsulas x 10", "especialidades", true).
aux_producto(17, "Vibranium-C", acido_ascorbico_vibranio, "tabletas efervescentes x 10", "vitaminas", false).
aux_producto(18, "Multiversina", dimenhidrinato, "tabletas 50 mg x 12", "gastrointestinal", false).
aux_producto(19, "Latverina", antidoto_de_latveria, "tabletas x 7", "especialidades", true).

%! aux_producto_enfermedad(?ProductoId, ?EnfermedadId) is nondet.
%  Los 17 vínculos de `farmacia.producto_enfermedad`.
aux_producto_enfermedad(5, gripe).
aux_producto_enfermedad(6, gripe).
aux_producto_enfermedad(3, gripe).
aux_producto_enfermedad(1, dolor_de_cabeza).
aux_producto_enfermedad(2, dolor_de_cabeza).
aux_producto_enfermedad(3, dolor_de_cabeza).
aux_producto_enfermedad(4, dolor_de_cabeza).
aux_producto_enfermedad(9, diarrea_aguda).
aux_producto_enfermedad(10, gastritis).
aux_producto_enfermedad(11, faringitis_bacteriana).
aux_producto_enfermedad(12, alergia_estacional).
aux_producto_enfermedad(13, diabetes_tipo_2).
aux_producto_enfermedad(15, fiebre_gamma).
aux_producto_enfermedad(16, simbiosis_parasitaria).
aux_producto_enfermedad(17, fatiga_de_vibranio).
aux_producto_enfermedad(18, mareo_multiversal).
aux_producto_enfermedad(19, fiebre_de_doom).

%! normalizar_termino_aux(+Entrada, -AtomoNormalizado) is det.
%  Convierte texto/átomo con espacios, guiones o acentos frecuentes a un átomo snake_case.
normalizar_termino_aux(Entrada, AtomoNormalizado) :-
    (   atom(Entrada)
    ->  atom_string(Entrada, RawStr)
    ;   string(Entrada)
    ->  RawStr = Entrada
    ;   term_string(Entrada, RawStr)
    ),
    string_lower(RawStr, LowerStr),
    normalize_space(string(TrimStr), LowerStr),
    string_codes(TrimStr, Codes),
    maplist(normalizar_codigo_char, Codes, MappedCodes),
    string_codes(CleanStr, MappedCodes),
    colapsar_guiones(CleanStr, FinalStr),
    atom_string(AtomoNormalizado, FinalStr).

normalizar_codigo_char(0'á, 0'a) :- !.
normalizar_codigo_char(0'é, 0'e) :- !.
normalizar_codigo_char(0'í, 0'i) :- !.
normalizar_codigo_char(0'ó, 0'o) :- !.
normalizar_codigo_char(0'ú, 0'u) :- !.
normalizar_codigo_char(0'ü, 0'u) :- !.
normalizar_codigo_char(0'ñ, 0'n) :- !.
normalizar_codigo_char(0' , 0'_) :- !.
normalizar_codigo_char(0'-, 0'_) :- !.
normalizar_codigo_char(C, C).

colapsar_guiones(In, Out) :-
    split_string(In, "_", "_", Parts),
    exclude(=(""), Parts, NonEmpty),
    (   NonEmpty == []
    ->  Out = ""
    ;   atomic_list_concat(NonEmpty, '_', AtomTmp),
        atom_string(AtomTmp, Out)
    ).
