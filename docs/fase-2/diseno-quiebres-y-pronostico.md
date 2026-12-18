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
