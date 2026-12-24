# Reporte reproducible: Minería de reglas de asociación (`fase2/reglas/` · Issue #18)

- **Run ID:** `reglas-p2-20261101-001`
- **Versión de reglas:** `reglas-v1.0.0-p2` (`schema_version`: `1.0.0`)
- **Origen de datos:** `sql_dump`
- **Rango observado:** `2025-06-01` a `2026-11-30`
- **Evaluación temporal (America/Guatemala):** entrenamiento hasta `2026-09-27`; prueba de `2026-09-28` a `2026-11-01`.
- **Publicación:** reglas reajustadas con todas las ventas hasta el corte. Las métricas proceden del ajuste anterior al periodo de prueba.
- **Estado de evaluación:** `evaluado`.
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
| Canastas para publicación (`<= fecha_corte`) | 5781 |
| Canastas de entrenamiento de evaluación | 5390 |
| Canastas de 1 ítem en entrenamiento | 3465 |
| Canastas de prueba en las semanas reservadas | 391 |
| Canastas evaluables en prueba (`\|B\| >= 2`) | 163 |
| Canastas insuficientes (`\|B\| = 1`) en prueba | 228 |
| Total de consultas evaluadas `Q` | 352 |

---

## 2. Evaluación `acierto@5` contra línea base de más vendidos

| Métrica | Valor |
| --- | ---: |
| `acierto_reglas` (`acierto@5` global sobre todo `Q`) | 0.5852 (58.52 %) |
| `acierto_top_5_sobre_cubiertas` (solo consultas con candidato) | 0.8443 (84.43 %) |
| `acierto_baseline_mas_vendidos` (Top-5 entrenamiento) | 0.7017 (70.17 %) |
| `mejora_relativa_pct` (global vs baseline) | -16.60 % |
| `cobertura_reglas` (`consultas_con_candidatos / Q`) | 0.6932 (69.32 %) |
| Consultas con / sin candidatos | 244 / 108 |
| Total reglas exportadas (`simple` / `multi_antecedente`) | 8 (8 / 0) |
| `lift` máximo / mediana | 8.1198 / 5.5793 |

> El acierto global cuenta como fallo las consultas sin candidatos. Ambos métodos usan las mismas consultas. Sin consultas evaluables no hay estimación de acierto.

### Línea base de más vendidos (solo entrenamiento)

| Posición | `producto_id` | Producto | Ventas distintas | Unidades |
| ---: | ---: | --- | ---: | ---: |
| 1 | 5 | Antigripal | 1176 | 1617 |
| 2 | 3 | Acetaminofén | 851 | 1170 |
| 3 | 7 | Pañuelos desechables | 707 | 931 |
| 4 | 8 | Vitamina C | 614 | 839 |
| 5 | 4 | Ibuprofeno | 533 | 741 |
| 6 | 6 | Jarabe para la tos | 532 | 711 |
| 7 | 9 | Suero oral | 519 | 713 |
| 8 | 13 | Metformina | 356 | 498 |
| 9 | 12 | Loratadina | 342 | 463 |
| 10 | 10 | Omeprazol | 341 | 475 |

### Diagnóstico de mínimos

Validación interna de 2026-08-31 a 2026-09-27. Se compara acierto global en el tramo anterior a la prueba final. Los mínimos aplicados son los configurados.

| Soporte mínimo | Confianza mínima | Reglas | Acierto | Línea base |
| ---: | ---: | ---: | ---: | ---: |
| 0.0020 | 0.0500 | 9 | 0.6194 | 0.6642 |
| 0.0020 | 0.1000 | 9 | 0.6194 | 0.6642 |
| 0.0020 | 0.2000 | 9 | 0.6194 | 0.6642 |
| 0.0050 | 0.0500 | 8 | 0.6194 | 0.6642 |
| 0.0050 | 0.1000 | 8 | 0.6194 | 0.6642 |
| 0.0050 | 0.2000 | 8 | 0.6194 | 0.6642 |
| 0.0100 | 0.0500 | 8 | 0.6194 | 0.6642 |
| 0.0100 | 0.1000 | 8 | 0.6194 | 0.6642 |
| 0.0100 | 0.2000 | 8 | 0.6194 | 0.6642 |
Parámetros sugeridos por validación interna: {'min_support': 0.01, 'min_confidence': 0.2}.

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
- **Criterio:** Margen conjunto positivo verificable, luego lift y margen; confirmar stock antes de exhibir..
- **Evidencia estadística:** regla líder `['Multiversina'] -> ['Suero oral']` · soporte = **0.0299** (2.99 %), confianza = **0.7655** (76.55 %), lift = **8.1198**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 34.00**, costo conjunto **Q 12.50**, **margen conjunto Q 21.50** (**63.24 %**).
- **Desglose de productos:**
  - ID `9` · **Suero oral** (sobre 1 L, venta libre OTC): precio Q 9.00, costo Q 3.50, **margen unitario Q 5.50**.
  - ID `18` · **Multiversina** (tabletas 50 mg x 12, venta libre OTC): precio Q 25.00, costo Q 9.00, **margen unitario Q 16.00**.

### Propuesta 2: Vitamina C + Vibranium-C
- **Estrategia:** Combo OTC / Exhibición cruzada directa en anaquel
- **Criterio:** Margen conjunto positivo verificable, luego lift y margen; confirmar stock antes de exhibir..
- **Evidencia estadística:** regla líder `['Vibranium-C'] -> ['Vitamina C']` · soporte = **0.0270** (2.70 %), confianza = **0.7685** (76.85 %), lift = **6.8452**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 83.00**, costo conjunto **Q 37.00**, **margen conjunto Q 46.00** (**55.42 %**).
- **Desglose de productos:**
  - ID `8` · **Vitamina C** (tabletas efervescentes x 10, venta libre OTC): precio Q 38.00, costo Q 17.00, **margen unitario Q 21.00**.
  - ID `17` · **Vibranium-C** (tabletas efervescentes x 10, venta libre OTC): precio Q 45.00, costo Q 20.00, **margen unitario Q 25.00**.

### Propuesta 3: Antigripal + Pañuelos desechables
- **Estrategia:** Combo OTC / Exhibición cruzada directa en anaquel
- **Criterio:** Margen conjunto positivo verificable, luego lift y margen; confirmar stock antes de exhibir..
- **Evidencia estadística:** regla líder `['Pañuelos desechables'] -> ['Antigripal']` · soporte = **0.1251** (12.51 %), confianza = **0.9439** (94.39 %), lift = **4.3134**.
- **Economía del combo (por unidad de cada producto):** precio conjunto **Q 49.00**, costo conjunto **Q 22.00**, **margen conjunto Q 27.00** (**55.10 %**).
- **Desglose de productos:**
  - ID `5` · **Antigripal** (sobres x 10, venta libre OTC): precio Q 35.00, costo Q 16.00, **margen unitario Q 19.00**.
  - ID `7` · **Pañuelos desechables** (caja x 100, venta libre OTC): precio Q 14.00, costo Q 6.00, **margen unitario Q 8.00**.

## 5. Interpretación crítica de una regla destacada

- Suero oral → Multiversina. Lift 8.1198; 173 de 5781 canastas.
- Canastas de la regla con descuento en alguno de esos productos: 0. Distribución mensual: {'2025-07': 17, '2025-09': 13, '2026-02': 13, '2026-05': 13, '2026-09': 13, '2025-06': 12, '2025-08': 11, '2026-03': 11, '2025-11': 10, '2026-07': 10, '2025-10': 9, '2026-01': 9, '2025-12': 8, '2026-08': 7, '2026-10': 7, '2026-04': 6, '2026-06': 4}.
- Descuento en los productos implicados, entre canastas con el antecedente: 0 de 545.
- La frecuencia de descuento observada no aporta evidencia de una mayor concentración en la regla. Conviene revisar el periodo y posibles quiebres antes de atribuir una causa.
