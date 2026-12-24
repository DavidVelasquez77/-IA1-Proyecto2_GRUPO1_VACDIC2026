# Verificación del módulo 12

Corrida integrada `qa-calibrada-20261224-031403`, con lectura autorizada de Farmacia de PC2 y corte `2026-11-29`. Las cinco etapas terminaron en 81,76 segundos. El validador del paquete de Marketing aceptó los artefactos de la corrida.

## Evaluación temporal

El entrenamiento de evaluación terminó el 25 de octubre. La prueba cubrió del 26 de octubre al 29 de noviembre. La publicación reajustó las reglas con el historial hasta el corte.

| Medida | Resultado |
| --- | --- |
| Consultas evaluadas | 365 |
| Acierto global de reglas | 62,47 % |
| Acierto de más vendidos | 72,60 % |
| Cobertura de reglas | 72,60 % |
| Acierto sobre consultas cubiertas | 86,04 % |
| Mejora relativa global | −13,96 % |

Las reglas quedaron por debajo de la línea base en esta muestra. El acierto sobre consultas cubiertas es diagnóstico y excluye las consultas sin candidatos. La comparación principal incluye todas las consultas.

La validación interna del 28 de septiembre al 25 de octubre sugirió soporte mínimo 1 % y confianza mínima 20 %, los mismos valores configurados. El reporte conserva las alternativas evaluadas. Se exportaron ocho reglas.

## Decisiones y límites

| Propuesta para revisión comercial | Lift | Margen conjunto por unidad de cada producto |
| --- | ---: | ---: |
| Suero oral y Multiversina | 8,04 | Q 21,50 |
| Vitamina C y Vibranium-C | 6,87 | Q 46,00 |
| Antigripal y pañuelos desechables | 4,26 | Q 27,00 |

La asociación destacada entre suero oral y Multiversina apareció en 182 de 6.089 canastas hasta el corte. No se observó descuento en los productos implicados dentro de esas canastas. La evidencia no permite atribuir la asociación a una promoción. Las propuestas requieren revisión de disponibilidad, receta y pertinencia comercial.

Para reproducir la corrida sobre otra base, sigue la [guía de ejecución del tutor](guia-ejecucion-tutor.md). El [notebook](../../fase2/notebooks/modulo12_reproducible.ipynb) contiene la demostración ejecutada con el SQL de ejemplo.
