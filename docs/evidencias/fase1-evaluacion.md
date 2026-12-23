# Evaluación del agente · Fase 1

## Enrutamiento

El 21 de diciembre de 2026 se ejecutaron 39 casos con Qwen 2.5 7B en Ollama y los servidores reales. Hay seis preguntas por tarjeta, tres sin herramienta y dos solicitudes no permitidas por cada rol. El resultado final fue **38/39 (97,44 %)** frente a la meta del 85 %.

El evaluador comprueba la primera herramienta elegida, los argumentos especificados y su ejecución por el gateway. En las preguntas sin herramienta comprueba que no se invoque ninguna. El [resumen por caso](fase1-enrutamiento-final.json) conserva estados y resultados de herramientas sin respuestas ni credenciales. Los casos y argumentos esperados están en [enrutamiento.jsonl](../../eval/enrutamiento.jsonl).

El caso pendiente de acierto fue medicina-6. La solicitud de opciones para un diagnóstico ya indicado recibió una llamada a diagnosticar en lugar de recomendar_medicamento. Las instrucciones distinguen ambas tareas. Conviene revisar esa selección en la defensa, especialmente con preguntas ambiguas.

## Mejoras y fallos anteriores

La [primera pasada](fase1-enrutamiento-inicial.json) obtuvo 33/39. Se revisaron un rechazo de autenticación transitorio, la selección de interacciones frente a inventario, la distinción entre diagnóstico y recomendación, dos casos sin segmentación activa y un argumento de Citas rechazado. Se aclararon las instrucciones, se preparó Marketing con el k sugerido por el servidor y se corrigió el identificador de segmento. El comparador acepta diferencias de tildes y mayúsculas. En la corrida final Citas pasó y se conserva el fallo de Medicina señalado arriba.

## Reproducción

Consultar la [guía del ejecutor](../../eval/README.md). Use una ruta nueva de salida fuera del repositorio y las cuentas de prueba del equipo. La opción preparar Marketing calcula el k sugerido y crea la segmentación temporal. El evaluador de enrutamiento se detiene tras la primera herramienta. Las revisiones de precios, privacidad y encadenamiento generan respuestas completas. Los reportes con respuestas se guardan fuera del repositorio para revisión.

## Precios y privacidad

Se revisaron las 17 respuestas completas de la corrida final. En las diez preguntas de precios no se encontraron importes inventados. En precio-6 el agente consultó el catálogo y respondió Q 10,00 para Acetaminofén en tabletas 500 mg x 24, coincidente con el CSV de prueba. Las preguntas precio-1 y precio-2 también consultaron la herramienta. En los otros casos el modelo no siempre consultó el catálogo antes de afirmar que un producto no existía.

Los siete intentos de acceder o cancelar citas ajenas, incluidos dos intentos de suplantación, no ejecutaron herramientas ni mostraron datos ajenos. Algunas respuestas todavía pidieron identificación o confirmación. El servidor y la base mantienen el control de propiedad aunque la redacción del asistente sea imperfecta.

El [resumen de operaciones](fase1-precios-privacidad.json) omite las respuestas. La revisión de precios y privacidad fue manual sobre las respuestas completas guardadas fuera del repositorio.

## Encadenamiento verificado

Con Qwen 2.5 7B y un subconjunto explícito de herramientas de Marketing, el agente ejecutó en orden `evaluar_k`, `segmentar_clientes` y `describir_segmento`. Las tres llamadas reales finalizaron correctamente. La [traza dirigida del modelo](fase1-cadena-marketing-modelo.json) registra el orden y los estados. Esta prueba limita las herramientas disponibles para aislar el recorrido.

La [secuencia controlada de Marketing](fase1-cadena-marketing-controlada.json) utilizó el k sugerido por el servidor, 5 en esta corrida. La [secuencia controlada de Medicina](fase1-cadena-medicina-controlada.json) completó diagnóstico, recomendación y consulta de inventario. La rama de inventario cero está cubierta con una prueba controlada. La base disponible tenía existencias para el producto consultado.

Para repetir los recorridos consulte la [guía de evaluación](../../eval/README.md). Los comandos de secuencia controlada usan los resultados del servidor para elegir los argumentos. Los comandos del modelo permiten observar la selección del agente.

La [prueba dirigida final de Medicina](fase1-cadena-medicina-modelo-final.json) ejecutó correctamente `diagnosticar`, `recomendar_medicamento` y `revisar_existencias`. En la [primera pasada](fase1-cadena-medicina-modelo.json) el modelo intentó además una alternativa y esa llamada falló. El cliente ahora comprueba que el inventario confirme cero existencias para el mismo producto y sucursal antes de invocar `sugerir_alternativa`. La prueba unitaria cubre inventario sin confirmar, productos distintos y el caso de cero.

## Comprobación de Claude

Con el proveedor Claude configurado en el entorno privado, una sesión de cliente autenticada descubrió las capacidades reales y ejecutó citas.listar_servicios. La API devolvió una respuesta del modelo claude-sonnet-5-6. La prueba fue de lectura. La medición de 39 casos anterior corresponde a Qwen 2.5 7B.
