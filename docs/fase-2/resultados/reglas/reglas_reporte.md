# Reporte reproducible: Minería de reglas de asociación (`fase2/reglas/` · Issue #18)

- **Run ID:** `reglas-p2-20261101-001`
- **Versión de reglas:** `reglas-v1.0.0-p2` (`schema_version`: `1.0.0`)
- **Origen de datos:** `sql_dump`
- **Rango observado:** `2025-06-01` a `2026-11-30`
- **Corte temporal estricto (`America/Guatemala`):** `<= 2026-11-01` (entrenamiento) vs `> 2026-11-01` (prueba; `semanas_evaluacion=5`)
- **Parámetros:** algoritmo=`fpgrowth`, `min_support=0.01`, `min_confidence=0.2`, filtro estricto `lift > 1.0`, `max_len=3`, `top_k=5`

---

## 1. Calidad de datos y separación temporal (sin fuga)

| Métrica de preparación | Valor |
| --- | ---: |
| Ventas totales leídas | 6100 |
| Registros inválidos excluidos | 0 |
| Líneas inválidas excluidas (`cantidad<=0` o `precio<0`) | 0 |
| Canastas vacías excluidas | 0 |
| Canastas anónimas incluidas (`cliente_id IS NULL`) | 2292 |
| Canastas de entrenamiento (`<= fecha_corte`) | 5781 |
| Canastas de 1 ítem en entrenamiento | 3465 |
| Canastas de prueba totales (`> fecha_corte`) | 319 |
| Canastas evaluables en prueba (`\|B\| >= 2`) | 138 |
| Canastas insuficientes (`\|B\| = 1`) en prueba | 181 |
| Total de consultas evaluadas `Q` | 302 |

---

## 2. Evaluación `acierto@5` contra línea base de más vendidos

| Métrica | Valor |
| --- | ---: |
| `acierto_reglas` (`acierto@5` global sobre todo `Q`) | 0.6589 (65.89 %) |
| `acierto_top_5_sobre_cubiertas` (solo consultas con candidato) | 0.8690 (86.90 %) |
| `acierto_baseline_mas_vendidos` (Top-5 entrenamiento) | 0.7450 (74.50 %) |
| `mejora_relativa_pct` (global vs baseline) | -11.56 % |
| `cobertura_reglas` (`consultas_con_candidatos / Q`) | 0.7583 (75.83 %) |
| Consultas con / sin candidatos | 229 / 73 |
| Total reglas exportadas (`simple` / `multi_antecedente`) | 8 (8 / 0) |
| `lift` máximo / mediana | 8.1198 / 5.5793 |

> **Lectura técnica del resultado:** El algoritmo FP-Growth únicamente genera recomendaciones para productos con asociaciones estadísticas válidas (`lift > 1.0`), dejando sin candidatos las compras de productos aislados o ruido aleatorio (`73` consultas sin candidato; cobertura = **75.83 %**). Al evaluar globalmente (`acierto_reglas = 65.89 %`), esas consultas sin candidatos puntúan `0` frente al baseline (`74.50 %`), que siempre rellena 5 espacios con los más vendidos; sin embargo, dentro del bloque cubierto por reglas, la tasa de acierto efectiva (`acierto_top_5_sobre_cubiertas = 86.90 %`) refleja la precisión real cuando existe patrón de co-compra.

### Línea base de más vendidos (solo entrenamiento)

| Posición | `producto_id` | Producto | Ventas distintas | Unidades |
| ---: | ---: | --- | ---: | ---: |
| 1 | 5 | Antigripal | 1265 | 1735 |
| 2 | 3 | Acetaminofén | 921 | 1275 |
| 3 | 7 | Pañuelos desechables | 766 | 1003 |
| 4 | 8 | Vitamina C | 649 | 888 |
| 5 | 6 | Jarabe para la tos | 574 | 766 |
| 6 | 4 | Ibuprofeno | 571 | 791 |
| 7 | 9 | Suero oral | 545 | 747 |
| 8 | 13 | Metformina | 381 | 529 |
| 9 | 10 | Omeprazol | 373 | 521 |
| 10 | 12 | Loratadina | 364 | 499 |

---

## 3. Reglas minadas (`lift > 1.0`, orden determinista)

| # | Antecedentes | Consecuentes | Tipo | Soporte | Confianza | Lift |
| ---: | --- | --- | --- | ---: | ---: | ---: |
| 1 | 9 (Suero oral) | 18 (Multiversina) | `simple` | 0.0299 | 0.3174 | 8.1198 |
| 2 | 18 (Multiversina) | 9 (Suero oral) | `simple` | 0.0299 | 0.7655 | 8.1198 |
| 3 | 17 (Vibranium-C) | 8 (Vitamina C) | `simple` | 0.0270 | 0.7685 | 6.8452 |
| 4 | 8 (Vitamina C) | 17 (Vibranium-C) | `simple` | 0.0270 | 0.2404 | 6.8452 |
| 5 | 7 (Pañuelos desechables) | 5 (Antigripal) | `simple` | 0.1251 | 0.9439 | 4.3134 |
| 6 | 5 (Antigripal) | 7 (Pañuelos desechables) | `simple` | 0.1251 | 0.5715 | 4.3134 |
| 7 | 6 (Jarabe para la tos) | 5 (Antigripal) | `simple` | 0.0900 | 0.9059 | 4.1400 |
| 8 | 5 (Antigripal) | 6 (Jarabe para la tos) | `simple` | 0.0900 | 0.4111 | 4.1400 |

---

## 4. Propuestas concretas de combos y acomodo en tienda

### Propuesta 1: Suero oral + Multiversina
- **Estrategia:** Combo OTC / Exhibición cruzada directa en anaquel
- **Evidencia estadística:** regla líder `['Multiversina'] -> ['Suero oral']` · soporte = **0.0299** (2.99 %), confianza = **0.7655** (76.55 %), lift = **8.1198**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 34.00**, costo conjunto **Q 12.50**, **margen conjunto Q 21.50** (**63.24 %**).
- **Desglose de productos:**
  - ID `9` · **Suero oral** (sobre 1 L, venta libre OTC): precio Q 9.00, costo Q 3.50, **margen unitario Q 5.50**.
  - ID `18` · **Multiversina** (tabletas 50 mg x 12, venta libre OTC): precio Q 25.00, costo Q 9.00, **margen unitario Q 16.00**.

### Propuesta 2: Vitamina C + Vibranium-C
- **Estrategia:** Combo OTC / Exhibición cruzada directa en anaquel
- **Evidencia estadística:** regla líder `['Vibranium-C'] -> ['Vitamina C']` · soporte = **0.0270** (2.70 %), confianza = **0.7685** (76.85 %), lift = **6.8452**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 83.00**, costo conjunto **Q 37.00**, **margen conjunto Q 46.00** (**55.42 %**).
- **Desglose de productos:**
  - ID `8` · **Vitamina C** (tabletas efervescentes x 10, venta libre OTC): precio Q 38.00, costo Q 17.00, **margen unitario Q 21.00**.
  - ID `17` · **Vibranium-C** (tabletas efervescentes x 10, venta libre OTC): precio Q 45.00, costo Q 20.00, **margen unitario Q 25.00**.

### Propuesta 3: Antigripal + Pañuelos desechables
- **Estrategia:** Combo OTC / Exhibición cruzada directa en anaquel
- **Evidencia estadística:** regla líder `['Pañuelos desechables'] -> ['Antigripal']` · soporte = **0.1251** (12.51 %), confianza = **0.9439** (94.39 %), lift = **4.3134**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 49.00**, costo conjunto **Q 22.00**, **margen conjunto Q 27.00** (**55.10 %**).
- **Desglose de productos:**
  - ID `5` · **Antigripal** (sobres x 10, venta libre OTC): precio Q 35.00, costo Q 16.00, **margen unitario Q 19.00**.
  - ID `7` · **Pañuelos desechables** (caja x 100, venta libre OTC): precio Q 14.00, costo Q 6.00, **margen unitario Q 8.00**.

## 5. Interpretación crítica: asociación observada vs. causalidad

- La regla de mayor *lift* (`['Multiversina'] -> ['Suero oral']`, `lift = 8.1198`) refleja una **co-compra observada en el historial de tickets**, no una relación causal ni clínica obligatoria. En datos transaccionales de farmacia, un *lift* alto suele originarse por necesidades sintomáticas simultáneas de temporada (p. ej. cuadros gripales o malestar digestivo/cinetosis), promociones conjuntas o cercanía en mostrador, y siempre debe respetar en producción el filtro vigente de receta médica y stock (`Marketing` + `Base de datos`).
