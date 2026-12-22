# Diseño de quiebres de ventas y pronóstico

**Issue:** #17 · RBT-M3-04 · Diseño, no implementación.
**Responsable del análisis:** David.
**Fuentes revisadas:** PR2.pdf, módulo 10; farmacia/01_esquema.sql, 00_crear_base.sql, 02_datos_ejemplo.sql y 03_verificar.sql; guía de trabajo de David y acuerdos del Grupo 1.

Este documento define un protocolo que Bruce puede orquestar y que Gahel puede consumir para el issue #32. No entrena modelos ni presenta métricas reales. El contrato de compras de este documento es la única fuente para el CSV de ejemplo.

## 1. Unidad, calendario y corte

![Flujo desde los datos de Farmacia hasta el análisis de quiebres y el CSV de compras](diagramas/01-flujo-quiebres-pronostico.png)

La unidad de la serie es **producto × sucursal × semana**. La clave natural del panel es (producto_id, sucursal_id, semana_inicio). El objetivo es unidades_vendidas, suma de detalle_venta.cantidad asignada a la semana de venta.fecha.

- **Semana:** lunes 00:00 a domingo 23:59:59, hora local America/Guatemala; semana_inicio es el lunes ISO. Los timestamp de venta.fecha no llevan zona horaria, así que interpretarlos como hora local es una propuesta pendiente de confirmar con Diego.
- **Corte:** fecha_corte es el domingo de la última semana completa disponible, inclusivo hasta el final de ese día. Por ejemplo, corte 2026-01-04 permite pronosticar las semanas que empiezan 2026-01-05, 2026-01-12, 2026-01-19 y 2026-01-26.
- **Semana parcial:** la semana en curso, la semana inicial incompleta del extracto y cualquier semana sin cobertura completa quedan señaladas y fuera del entrenamiento/evaluación estándar. No se extrapolan a cero. La cabecera de 02_datos_ejemplo.sql declara datos del 2025-06-01 al 2026-11-30; con semanas lunes-domingo, la primera y la última pueden ser parciales y deben comprobarse antes de usarlas.
- **Cero observado:** solo escribir 0 cuando la fuente confirma que la semana está completa, la sucursal y la combinación producto-sucursal estaban activas y el extracto de ventas está completo, sin líneas de detalle en esa semana.
- **Faltante o cobertura desconocida:** si no hay control de carga completa, evidencia de surtido/actividad o calendario histórico, la ausencia de una línea no basta para distinguir cero de dato faltante. Mantener NULL/estado desconocido hasta que Bruce/Diego confirmen cobertura; no inventar ceros antes del primer registro ni después del último.
- **Sucursal cerrada:** marcar cierre solo con evento_sucursal.tipo='cierre_temporal' y un intervalo que cruce la semana. Una semana cerrada completa no es cero de demanda. Cierres parciales se marcan como exposición parcial y no se comparan directamente con semanas completas. sucursal.estado es el estado actual, no una historia semanal.
- **Posible censura por stock:** ventas observadas no son demanda total si el producto pudo estar agotado. inventario.existencias=0 en una foto semanal es evidencia de posible censura, no prueba de que el producto estuviera agotado toda la semana. Guardar una marca de posible_stockout y excluirla o evaluarla aparte en el pronóstico; nunca reinterpretar ventas cero como demanda cero automáticamente.

El universo de series se arma con combinaciones producto-sucursal observadas en ventas o inventario. No hay tabla de surtido ni fechas de alta de producto por sucursal: las semanas sin evidencia de que la combinación estuviera activa quedan desconocidas, no cero. El estado de observación debe conservar al menos semana_completa, fuente_completa, sucursal_cerrada, combinacion_activa y posible_stockout (nombres de implementación propuestos).

## 2. Fuentes del SQL y límites de cobertura

01_esquema.sql es la autoridad para columnas, tipos y claves. Las columnas de precio_venta y costo en producto son valores actuales sin vigencia histórica; para venta monetaria histórica usar los importes de cada línea de detalle_venta.

| Tabla real | Grano y columnas que se usarán | Claves, fecha y regla antes de unir |
| --- | --- | --- |
| venta | Una cabecera por transacción: venta_id bigint, fecha timestamp, sucursal_id int, total numeric(12,2), cliente_id int NULL. | venta_id PK. Semana desde fecha; no sumar total después de expandir una venta a sus líneas de detalle. |
| detalle_venta | Una línea por producto vendido: detalle_id bigint, venta_id bigint, producto_id int, cantidad int, precio_unitario numeric(10,2), descuento numeric(5,2) en porcentaje. | detalle_id PK; FK venta_id, FK producto_id. Unir a cabecera por venta_id, calcular importes por línea y agregar a producto-sucursal-semana. |
| producto | Una fila por producto_id: nombre, principio_activo, laboratorio_id, categoria, precio_venta, costo, requiere_receta. | producto_id PK; una fila dimensional por ID. categoria, activo y receta describen la dimensión; precio/costo sin fecha no reconstruyen precio/costo histórico. |
| laboratorio | Una fila por laboratorio: laboratorio_id, nombre, tipo (marca/generico). | PK laboratorio_id; unir después de agregar detalle, a través de producto.laboratorio_id. Permite comparar marca y genérico por principio activo, no describe fecha de vigencia. |
| sucursal | Una fila por sucursal_id: nombre, region, fecha_apertura, estado. | PK sucursal_id; unir por sucursal. region es la dimensión para reportes epidemiológicos; estado solo refleja el estado almacenado, no el estado histórico. |
| inventario | Una foto por producto-sucursal-fecha, según comentario del esquema: inventario_id, producto_id, sucursal_id, fecha date, existencias int. | PK inventario_id; UNIQUE(producto_id,sucursal_id,fecha). No sumar fotos. Para señal del panel conservar la fecha y elegir la última foto válida al corte; registrar su antigüedad. |
| promocion | Una campaña: promocion_id, producto_id NULL, categoria NULL, sucursal_id NULL, fecha_inicio, fecha_fin, descuento_pct. | PK promocion_id; se aplica por producto o categoría y por sucursal o todas. Intervalo inclusivo de vigencia; no demuestra cuándo se publicó o cuándo se conoció el valor. No tiene fecha de creación/publicación ni bitácora de cambios. |
| abastecimiento | Una línea/registro de pedido para producto y sucursal: abastecimiento_id, laboratorio_id, producto_id, sucursal_id, fecha_pedido, fecha_entrega NULL, cantidad_pedida, cantidad_entregada, estado. Puede haber varios registros para la misma combinación. | PK abastecimiento_id; agregar pedidos/entregas por producto-sucursal-semana del evento correspondiente. estado y cantidades no tienen historial de cuándo se registró cada cambio. |
| evento_sucursal | Un evento con intervalo por sucursal: evento_id, sucursal_id, tipo, fecha_inicio, fecha_fin NULL, descripcion. | PK evento_id; unir por sucursal e intersección de intervalos. El intervalo describe vigencia, no cuándo se publicó o conoció el valor. Varios eventos en una semana se convierten en indicadores/conteos, no en varias copias de ventas. |
| reporte_epidemiologico | Una observación por región-semana: reporte_id, region, semana_inicio, casos_ira. | PK reporte_id; UNIQUE(region,semana_inicio). semana_inicio identifica el período reportado, no la fecha de publicación. El esquema no indica cuándo se publicó o conoció el valor. |

El paquete SQL de práctica declara su período de datos en el comentario de 02_datos_ejemplo.sql. 03_verificar.sql contiene conteos esperados de ventas, detalles y dimensiones, pero aquí no se ejecutó PostgreSQL ni se verificó que la carga cumpla esos conteos. Los datos del auxiliar y los de práctica se mantienen separados.

**No existen en el esquema:** tabla de calendario/días abiertos, surtido por producto-sucursal con vigencia, bitácora de completitud de cargas, movimientos diarios de inventario, faltantes diarios, fecha de publicación de promociones/eventos/reportes, costo/precio histórico, fecha prometida de entrega, tiempo de reposición, stock de seguridad o nivel de servicio. laboratorio identifica tipo/nombre de laboratorio; no hay una tabla separada de proveedores. No usar cliente, citas ni datos personales para este pronóstico de unidades.

## 3. Medidas monetarias

Calcular primero en la línea de venta, antes de cualquier join dimensional:

    importe_bruto_linea     = cantidad * precio_unitario
    importe_descuento_linea = importe_bruto_linea * descuento / 100
    importe_neto_linea      = importe_bruto_linea - importe_descuento_linea

Agregar por producto-sucursal-semana importe_bruto, importe_descuento e importe_neto, además de unidades. La moneda no está en una columna SQL; los ejemplos del proyecto usan quetzales, así que el reporte puede mostrar Q solo tras confirmarlo con Diego. La alerta monetaria compara el neto observado con la referencia móvil de neto y muestra también el cambio en unidades. No llamarlo margen: producto.costo no tiene vigencia histórica. Conciliar aparte, por venta_id, la suma de importe_neto_linea contra venta.total; registrar diferencias y no distribuir el total de cabecera entre productos sin una regla aprobada.

## 4. Orden de preparación y controles de joins

1. **Entrada de Bruce:** leer tablas limpias o la salida documentada de su módulo de limpieza. Conservar venta_id, detalle_id, llaves de producto/sucursal y fechas de origen. La limpieza resuelve duplicados, fechas, nulos, tipos imposibles y nombres inconsistentes y entrega reporte antes/después; no debe borrar ventas válidas solo porque parecen atípicas.
2. **Hecho de venta:** validar unicidad de detalle_id; unir cada detalle con una única cabecera por venta_id. Contar ventas sin detalle, detalles huérfanos, llaves nulas y correspondencias múltiples. Calcular importes por línea y agregar a (producto_id,sucursal_id,semana_inicio). Conservar conciliación de venta.total en una tabla por ticket separada.
3. **Dimensiones:** unir el agregado a producto y sucursal por PK y a laboratorio vía producto.laboratorio_id. Cada dimensión debe aportar como máximo una fila por llave. Agregar categoría/principio activo después para explicar y reportar por grupo; no volver a expandir el hecho.
4. **Señales:** preparar primero una salida a grano producto-sucursal-semana por cada fuente de muchas filas. Para inventario guardar la foto elegida y su fecha; para pedidos, pedidos/entregas agregados; para promociones, indicadores; para eventos, indicadores por tipo; para epidemiología, un único valor región-semana. Luego hacer LEFT JOIN desde el panel base. Estos joins pueden apoyar la explicación retrospectiva; para usarlos como predictores en un corte histórico, cada valor y versión debe tener evidencia verificable de que ya se conocía en ese corte.
5. **Panel y agregaciones superiores:** validar unicidad de la clave del panel después de cada unión. Categoría, región y total de sucursal se calculan desde el panel final, no se unen de vuelta al hecho de línea.

Reglas de agregación que evitan multiplicar ventas:

- **Promociones:** una campaña puede coincidir por producto o categoría, y su sucursal_id puede ser NULL para todas. Expandir primero a las combinaciones elegibles, deduplicar por promocion_id y combinación, y resumir hay_promocion, cantidad_promociones y descuento máximo. No sumar descuentos ni multiplicar líneas por campañas; el esquema no define si dos descuentos se acumulan. La vigencia no prueba disponibilidad histórica: para un predictor solo sirve si una fuente verificable prueba que ese valor concreto ya se conocía al corte; de lo contrario, se reserva para explicación retrospectiva.
- **Eventos:** cruzar cuando fecha_inicio <= fin_semana y (fecha_fin IS NULL o fecha_fin >= inicio_semana); resumir por tipo/semana. Un intervalo abierto requiere confirmar su significado antes de atribuir todas las semanas futuras. El intervalo por sí solo no prueba cuándo se conoció el evento; sin evidencia verificable de disponibilidad al corte, se usa solo para explicación retrospectiva.
- **Inventario:** nunca sumar fotos. Para cada corte, usar como predictor la última foto cuya fecha y procedencia permitan verificar que ya estaba disponible al corte. Reutilizar esa misma foto como referencia de inventario para los cuatro horizontes de ese corte: el pronóstico de las semanas 2, 3 y 4 no incorpora fotos posteriores al corte original. Un corte nuevo sí puede usar una foto más reciente si su fecha y procedencia verifican que estaba disponible en ese nuevo corte. Una foto posterior al corte puede mostrarse como evidencia retrospectiva al explicar una semana observada, claramente separada de las variables usadas para pronosticar.
- **Abastecimiento:** resumir cantidades por fecha del evento; no unir cada pedido a cada línea de venta. Para predicción histórica, fecha_pedido/fecha_entrega no bastan para saber cuándo se conoció el estado final del pedido; sin bitácora temporal usarlo para explicación retrospectiva y excluir estado/cantidad_entregada final como predictor point-in-time.
- **Epidemiología:** normalizar espacios/mayúsculas de sucursal.region y reporte_epidemiologico.region; solo unir coincidencias unívocas. No propagar un reporte a otra región. semana_inicio anterior al corte no demuestra que el reporte ya estuviera publicado en ese corte. Sin una marca verificable de publicación/conocimiento o una copia fechada con el valor concreto, conservarlo para explicación retrospectiva y excluirlo por defecto de los predictores, también como rezago. El reporte de la semana objetivo tampoco se puede usar como si se conociera de antemano.

En cada unión registrar: filas antes/después, claves duplicadas del lado agregado, cantidad de no-match, huérfanos y sumas de unidades/importe neto antes/después. Un LEFT JOIN de una fuente ya agregada debe conservar la cantidad de filas y las sumas del panel. Si cambian, detener el pipeline. Las dimensiones obligatorias sin match son errores; señales opcionales sin match quedan explícitas como NULL y se cuenta su cobertura. venta.total no puede duplicarse por sus múltiples detalles.

### Responsabilidad de limpieza

Bruce entrega tipos y fechas normalizados, reporte de nulos/duplicados/imposibles, y conserva llaves y filas fuente para auditar cambios. Este módulo aún valida la semana de corte y su completitud, unicidad de (producto,sucursal,semana), integridad de joins, ventas cero frente a datos ausentes, cierres/stockout, conciliación de importes, fugas temporales y cobertura común de evaluación. Un registro “corregido” por limpieza no sustituye evidencia de negocio.

## 5. Detector reproducible de quiebres

Primera versión propuesta, configurable por serie. Parámetros iniciales para calibrar con los datos limpios (no son umbrales ya evaluados): ventana W=8 semanas anteriores, mínimo 6 semanas completas válidas dentro de la ventana, cambio relativo τ=0.30 y magnitud mínima A=3 unidades.

Para serie (producto_id,sucursal_id) y semana completa t:

    R_t = mediana(y[t-W], ..., y[t-1]) sobre semanas completas válidas
    Δ_t = y[t] - R_t
    pct_t = Δ_t / R_t, si R_t > 0; en otro caso NULL

    si hay menos de 6 observaciones válidas en W: sin alerta (historia insuficiente)
    si R_t > 0 y abs(Δ_t) >= A y abs(Δ_t) / R_t >= τ: alertar
    si R_t = 0 y y[t] >= A: alertar como aparición de ventas; pct_t queda NULL
    si R_t = 0 y y[t] < A: no alertar por cambio relativo

La dirección es subida si Δ_t > 0, caída si Δ_t < 0. Semana parcial y cierre completo no entran a la referencia. Una semana con posible stockout todavía puede producir una alerta de ventas observadas, pero lleva la marca de censura y se evalúa separadamente; no prueba caída de demanda. Un umbral que marque cambios sirve para revisión, no para borrar observaciones.

La fila de alerta debe contener producto_id, sucursal_id, semana_inicio, unidades_observadas, referencia_unidades, delta_unidades, delta_pct (nulo si referencia cero), direccion, estado_observacion, importe_neto_observado, referencia_importe_neto, delta_importe_neto, evidencias (tabla/llave/fecha) y explicacion_tentativa. Una alerta se documenta con evidencia de al menos dos tablas según PR2; si no se encuentra, indicar “causa no confirmada”, no inventarla.

### Ejemplo ficticio y revisión de atípicos

Ejemplo sintético: producto_id=900001 (marca; principio activo ACTIVO-DEMO) en sucursal_id=9901. La mediana de las ocho semanas anteriores es 22 unidades; en la semana 2025-12-08 se observan 10. Δ=-12, delta_pct=-54.5%, supera A y τ. El importe neto de referencia es Q242 y el observado Q112, cambio ilustrativo de -Q130. Estas filas sintéticas muestran las señales a cruzar:

| Fuente y llave | Campos ficticios | Lectura permitida |
| --- | --- | --- |
| inventario, producto 900001/sucursal 9901 | fecha 2025-12-08, existencias 0 | Foto con cero unidades; posible stockout, no prueba de agotamiento durante toda la semana. |
| abastecimiento, registro 77001 | pedido 2025-12-05, entrega NULL, pedido 20, entregado 0, estado no_surtido | Pedido no surtido coincidente; el estado puede ser retrospectivo porque la tabla no tiene bitácora de cambios. |
| promocion, campaña 88001, producto 900002/sucursal 9901 | 2025-12-08 a 2025-12-14, descuento_pct 10 | Campaña ficticia para el genérico del mismo activo; sus ventas pasan de referencia 8 a 15 unidades. |

En este ejemplo las señales se consultan retrospectivamente para explicar la alerta; su fecha de vigencia/registro no implica que estuvieran disponibles como predictores en un corte histórico. La alerta de la marca se describe como caída compatible con posible falta de stock y cambio de mezcla durante una promoción, no como causa demostrada. Producto, laboratorio y ventas ficticias vinculan la marca/genérico por principio activo. Los importes Q242/Q112 también son inventados. Los IDs 900001, 900002 y 9901 no se afirman como filas existentes en la base.

La foto semanal no confirma por sí sola que no hubo stock todo el intervalo. La explicación correcta sería “caída de ventas compatible con posible falta de stock y cambio de mezcla coincidente con promoción”; la confirmación necesitaría movimientos/stock diario o una fuente equivalente. Para revisar cualquier atípico, primero graficar unidades y neto observados, mediana móvil y bandas de umbral; marcar cortes, cierres, promoción, inventario y abastecimiento. Luego comprobar filas fuente, duplicados, semana completa y conciliación de detalle/ticket. No descartar un valor hasta entender su contexto y dejar registrada la evidencia.

## 6. Pronóstico y evaluación temporal

### Horizontes, modelos y variables

Para corte domingo c, los horizontes h=1,2,3,4 predicen las semanas que empiezan c+1, c+8, c+15 y c+22 días. La meta sigue siendo unidades observadas por producto-sucursal; las semanas potencialmente censuradas se marcan y no se presentan como demanda verdadera.

Comparar sobre las mismas series elegibles, orígenes y semanas objetivo:

1. **Referencia ingenua de media móvil:** ŷ[c+h] = promedio(y de las últimas 4 semanas completas válidas hasta c), constante para los cuatro horizontes. Requiere cuatro semanas consecutivas utilizables; sin ellas, no reporta pronóstico baseline.
2. **Ridge** y **Random Forest Regressor:** propuesta de modelos globales agrupados por producto-sucursal, con un ajuste directo por horizonte h. Cada fila de entrenamiento representa una serie, un corte histórico y su objetivo y[c+h]. Esto evita usar ventas reales intermedias del horizonte al generar semanas 2–4. Congelar la lista de hiperparámetros antes de evaluar.
3. **SARIMA/SARIMAX (#33):** usa los mismos cortes, series objetivo y horizonte de cuatro semanas que #23. No se fija `s=52` solo por calendario. Para cada serie y corte se comparan `s=4,13,26,52` mediante tres bloques rolling internos de cuatro semanas anteriores al corte; un seasonal-naive debe bajar al menos 10% la MAE de la media de las últimas cuatro semanas y ganar en al menos dos bloques. Solo entonces se ajusta SARIMAX con ese periodo. En los paneles locales de demostración, `s=4,13,26` aumentaron la MAE agregada en los dos cortes; solo hubo elecciones aisladas de `s=26` en dos series de octubre y `s=13` en una de noviembre. La historia de ~78 semanas no permite evaluar `s=52`. Los motivos y métricas de los candidatos se publican en `candidatos_estacionalidad.csv`; una combinación sin evidencia no se cuenta como pronóstico SARIMA.

Características candidatas: lag_1, lag_2, lag_4, medias móviles de 4/8 semanas completas, producto_id, sucursal_id, categoría, principio activo, tipo de laboratorio, región, número de horizonte y calendario de semana objetivo (incluida codificación cíclica de semana del año). Inventario: última foto fechada no después del corte, antigüedad y marca de posible censura, siempre que la fecha/procedencia confirme que la foto estaba disponible entonces. Ajustar imputación, codificación de categorías y escalado de Ridge **solo con el fold de entrenamiento**; Random Forest usa el mismo conjunto de filas/variables, sin escalado si no lo requiere. Agregar indicadores de faltante; nunca imputar etiquetas ausentes como cero. Recortar predicciones negativas a cero antes de métricas y compras; mantener decimales para evaluación.

No hay columna creada_en/publicada_en ni bitácora de cambios en promocion, evento_sucursal o reporte_epidemiologico. La fecha del hecho, su intervalo de vigencia o semana reportada no demuestra cuándo se pudo conocer el dato. Regla conservadora para cada origen de backtest: excluir estas tres fuentes de los predictores por defecto, incluso sus rezagos. Solo incorporarlas si una fuente verificable demuestra que el valor concreto y su versión ya estaban disponibles al corte (por ejemplo, marca de publicación/registro o copia fechada). Una agenda externa incorporada en #23 debe reconstruirse “a la fecha” para cada corte/fold y usar únicamente la información disponible entonces. Si no hay evidencia, tratar la señal futura como desconocida, no como ausencia confirmada. Se pueden conservar promociones, eventos y reportes para explicar quiebres de forma retrospectiva, claramente separados de las variables predictoras. Tampoco usar inventario, ventas, estado final de pedidos ni cierres observados después del corte como predictores.

### Cortes, cobertura y métricas

Validación de origen rodante: elegir cortes dominicales que dispongan de cuatro semanas futuras completas y espaciar los orígenes cuatro semanas para no duplicar semanas objetivo entre folds. En cada corte, entrenar solo con ejemplos cuya etiqueta objetivo termina no después del corte; el test es exactamente las siguientes cuatro semanas. Nada de particiones aleatorias. Si el historial no permite tres o más cortes, reportar el número disponible y reducir la conclusión.

Para Ridge/Random Forest, el mínimo inicial de elegibilidad por serie es 12 semanas completas no censuradas anteriores al corte; es un parámetro pendiente de validar. Series con 4–11 semanas pueden mostrar solo la referencia ingenua y una bandera historia_insuficiente_modelo; con menos de 4 semanas, no producir pronóstico de comparación. SARIMA conserva los resultados del filtro estacional y el motivo de cada exclusión por serie, corte y horizonte. Reportar cobertura como series×semanas pronosticadas / series×semanas elegibles por modelo y horizonte. Publicar por separado la intersección común de todos los candidatos y la intersección base de ingenuo/Ridge/bosque; si la cobertura SARIMA queda reducida, la selección automática usa la intersección base y no compara MAE calculados en muestras distintas. Informar también el resultado y cobertura del conjunto completo.

    MAE_h  = promedio(|y[c+h] - ŷ[c+h]|)
    RMSE_h = raíz(promedio((y[c+h] - ŷ[c+h])²))

Las métricas se expresan en unidades por producto-sucursal-semana, globales y separadas para h=1..4; reportar cantidad de observaciones/cobertura de cada promedio. Elegir el modelo final en #23 examinando primero gráficas de series y quiebres, luego MAE/RMSE contra la baseline, errores por horizonte/serie y cobertura. Defender por qué generaliza mejor y dónde falla. PR2 exige no editar código para elegir el modelo y reportar al menos dos regresiones más la línea base. Este diseño no presenta valores de evaluación inventados.

Ejemplo de folds: con datos hasta el domingo 2026-01-04, el test es 2026-01-05 a 2026-02-01 (cuatro semanas); el siguiente origen no solapado sería 2026-02-01, con test 2026-02-02 a 2026-03-01. Para el despliegue, el corte actual se configura; fechas de ejemplo no son fechas de entrenamiento aprobadas.

## 7. Contrato de compras y fixture

El archivo fixtures/pronostico-compras-ejemplo.csv es un fixture ficticio de dos productos-sucursal, cuatro lunes consecutivos y un corte. Sus IDs 900001, 900002 y 9901 son marcadores sintéticos que pueden no existir en la base cargada. Separador coma, UTF-8, fechas YYYY-MM-DD, punto decimal y sin separador de miles.

| Campo CSV | Tipo / regla |
| --- | --- |
| producto_id | entero; FK lógica a producto.producto_id. |
| sucursal_id | entero; FK lógica a sucursal.sucursal_id. |
| semana_inicio | fecha ISO; lunes de cada semana prevista. Un registro por producto, sucursal, semana y corte. |
| unidades_pronosticadas | decimal no negativo; predicción sin redondear, NULL si no se pudo predecir. |
| fecha_corte | fecha ISO; domingo de la última semana completa usada. Igual en las cuatro filas de una misma combinación. |
| existencias_al_corte | entero no negativo o NULL; una foto, la última fila de inventario con fecha <= fecha_corte. Se repite por semana como referencia; no son cuatro inventarios. |
| stock_seguridad_unidades | entero no negativo o NULL. Propuesta: ceil(z * sigma_semanal * sqrt(L)), con z según nivel de servicio configurable, sigma_semanal como desviación muestral de errores de pronóstico a un paso calculados en orígenes históricos sin fuga, y L como plazo de reposición en semanas. Ni nivel de servicio ni plazo existen en el SQL; si faltan parámetros o historial suficiente para estimar sigma, la cantidad de compra queda NULL, no se supone buffer 0. Los valores del fixture son entradas sintéticas, no política aprobada. |
| cantidad_sugerida_total_4_semanas | entero no negativo o NULL: ceil(max(0, suma de las cuatro unidades_pronosticadas + stock_seguridad_unidades - existencias_al_corte)). Es una cantidad total para las cuatro semanas, no una cantidad semanal. El mismo total se repite en sus cuatro filas para conservar una fila por semana. #23 recorta a cero pronósticos negativos antes de este cálculo. |

La fórmula aplicada en **#23** es `ceil(max(0, suma del pronóstico de cuatro semanas + stock_seguridad_unidades - existencias_al_corte))`: se suma el stock de seguridad y se restan las existencias al corte, una sola vez. En #32, Gahel verifica que el total repetido coincida en las cuatro filas de cada (producto_id, sucursal_id, fecha_corte); si difiere, reporta inválida esa combinación. Toma el valor coincidente una sola vez para preparar la orden por proveedor: no suma el campo repetido ni vuelve a calcular el pronóstico, sumar el stock o restar inventario. Si falta cualquier pronóstico de las cuatro semanas, el snapshot, el stock de seguridad o un parámetro necesario, dejar la cantidad total vacía y reportar el caso; no convertir desconocido en cero. El SQL no trae fecha prometida de entrada ni plazo de entrega, así que si se decide descontar pedidos abiertos de abastecimiento hace falta que Diego/Compras acuerde qué pedidos llegan dentro del horizonte y cómo se conocen al corte.

Para probar la agrupación del issue #32 junto con el CSV, usar esta tabla auxiliar ficticia (no representa la fuente real de proveedor):

| producto_id | proveedor_demo |
| --- | --- |
| 900001 | Proveedor-Demo-A |
| 900002 | Proveedor-Demo-B |

Gahel puede asociar cada fila por producto_id, validar primero el total repetido por combinación/corte y luego agrupar una sola cantidad por proveedor. Con los datos actuales, la única fila de orden positiva sería Proveedor-Demo-A con 38 unidades (producto 900001). Si el exportador omite cantidades cero, 900002 no genera fila de orden para Proveedor-Demo-B; debe quedar registrado como caso omitido/cero en el reporte o registro de supresión, para distinguirlo de una combinación ausente o inválida. Esta asignación solo prueba la agrupación del fixture. En #32 debe acordarse la fuente real del proveedor y resolver cómo usar `producto.laboratorio_id` y `abastecimiento.laboratorio_id` cuando difieran.

## 8. Entrada, salida y comando previstos para #23

![Arquitectura técnica propuesta con PostgreSQL, Python, pandas y scikit-learn](diagramas/02-arquitectura-tecnica-pronostico.png)

Propuesta de interfaz para coordinar con Bruce en #16, #21 y #22; aún no existe el módulo ni el comando:

    python -m fase2.pronostico --config config/fase2.yaml

La configuración (no secretos en el repo) contendrá referencia DATABASE_URL, fecha_corte, zona horaria, horizonte 4, ventana/umbral de quiebre, historia mínima, folds temporales, modelos a comparar/seleccionar, parámetros de stock de seguridad y directorios de salida. Entrada: las tablas de Farmacia o la salida limpia acordada con Bruce, preservando llaves fuente y fecha. El corte se parametriza para repetir con la base del tutor sin editar código.

Rutas candidatas de #23, sujetas a acuerdo con Bruce: output/fase2/panel_semanal.parquet, output/fase2/quiebres.csv, output/fase2/pronostico_compras.csv, output/fase2/metricas_pronostico.csv y reports/fase2/pronostico.html. El CSV de compras conserva el contrato de esta sección; el reporte muestra gráficas, alertas, join evidence, métricas por horizonte/cobertura y al menos tres decisiones de precio/promoción sustentadas, sin convertir coincidencias en causalidad. Gahel puede empezar con el fixture mientras el pipeline real llega.

### Secuencia de una corrida prevista

![Secuencia de lectura, preparación, pronóstico y publicación de archivos](diagramas/03-secuencia-pronostico.png)

## 9. Decisiones pendientes con responsables

| Pendiente que puede cambiar el resultado | Responsable de resolver |
| --- | --- |
| Interpretar venta.fecha timestamp como hora local Guatemala y validar corte de domingo | Diego y David |
| Evidencia de carga completa, calendario histórico, combinaciones activas y ceros reales | Bruce (limpieza/pipeline) con Diego (Farmacia) |
| Historias de stock intraperiodo para distinguir ventas cero de demanda censurada | Diego; reportar disponibilidad limitada mientras no exista |
| Fecha en que una promoción/evento/reporte fue conocido y qué descuentos se acumulan | Diego; acordar entrada point-in-time con Bruce |
| Moneda SQL y si hay fuente de costo/precio histórico | Diego |
| Nivel de servicio z, lead time L, pedidos entrantes a descontar y si inventario al corte es actual suficiente | Gahel (#32) con Diego |
| Fuente real de proveedor y resolución de diferencias entre producto.laboratorio_id y abastecimiento.laboratorio_id | Gahel (#32) con Diego |
| Forma exacta de la salida de limpieza de Bruce, nombre del módulo/config y rutas definitivas del pipeline | Bruce con David |
| Calibrar W, mínimo histórico, umbral y folds con datos limpios sin borrar atípicos sin evidencia | David, revisión con Bruce |
