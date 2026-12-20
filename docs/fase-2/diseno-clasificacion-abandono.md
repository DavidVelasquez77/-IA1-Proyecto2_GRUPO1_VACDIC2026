# Diseño metodológico: clasificación de clientes en riesgo de abandono

**Issue:** #15 · `RBT-M3-03` (Diseño, no entrenamiento ni exportación real; la implementación ejecutable corresponde a #19)  
**Responsable:** Diego (`DiegoUConstanza`)  
**Documentos complementarios:** [etiqueta, ventanas y variables al corte](abandono-variables-y-etiqueta.md) y [contrato ONNX y metadatos](../../contracts/abandono-onnx.md).  
**Fuentes revisadas:** `PR2.pdf` (Módulo 11, págs. 22–23 y §9.3–9.6), `farmacia/01_esquema.sql`, [contrato de Marketing](../../contracts/marketing.md) y [diseño de quiebres y pronóstico](diseno-quiebres-y-pronostico.md).

---

## 1. Resumen del flujo y prevención de fugas

El clasificador estima en una fecha de corte $t_c$ la probabilidad de que un cliente identificado no realice compras en los próximos $H = 60$ días. La definición formal de unidad, exclusión de ventas anónimas, elegibilidad, ventanas $(t_c - 90\text{ d}, t_c]$ vs. $(t_c, t_c + 60\text{ d}]$ y separación de PII se detallan en [abandono-variables-y-etiqueta.md](abandono-variables-y-etiqueta.md).

---

## 2. Protocolo de validación cronológica

**Prohibición absoluta:** nunca dividir clientes aleatoriamente (`train_test_split` aleatorio o `KFold` aleatorio mezclando fechas). El mismo cliente puede aportar observaciones en distintos cortes pasados, pero el tiempo fluye estrictamente hacia adelante.

### 2.1 Regla de cortes separados y observabilidad de etiquetas
Para simular exactamente cómo se entrena y despliega el modelo en el tiempo, se configuran cortes ordenados $t_{\text{train},1} < \dots < t_{\text{train},m} < t_{\text{val}} < t_{\text{test}}$ cumpliendo:

1. **Etiquetas de entrenamiento ya conocidas al validar:**
   $$t_{\text{train},m} + H \le t_{\text{val}}$$
   De modo que cuando el sistema evalúa hiperparámetros y umbral en $t_{\text{val}}$, todas las etiquetas de entrenamiento ya terminaron su ventana de $H = 60$ días.
2. **Etiquetas de validación ya conocidas antes del corte de prueba:**
   $$t_{\text{val}} + H \le t_{\text{test}}$$
3. **Etiqueta de prueba completamente observada en los datos disponibles:**
   $$t_{\text{test}} + H \le T_{\max}$$

```text
Entrenamiento (t_train + 60d <= t_val)  -->  Validación (elige modelo/umbral; t_val + 60d <= t_test)  -->  Prueba final (t_test + 60d <= T_max)
```

> **Parametrización de cortes:** ninguna fecha concreta queda quemada en código. El módulo acepta fechas explícitas desde YAML o calcula cortes relativos hacia atrás a partir de $T_{\max}$ de la base cargada (ej. $t_{\text{test}} = T_{\max} - H$, $t_{\text{val}} = t_{\text{test}} - H$, y $m$ cortes previos espaciados por `paso_cortes_dias`, p. ej. 30 o 60 días), reportando cuántos clientes y proporción de abandono resultan en cada partición. Si una base nueva tuviera historial corto que impide la separación completa, el runner reporta la cobertura real disponible o falla con mensaje claro si es imposible observar 60 días.

### 2.2 Ajuste estricto de transformaciones sin fuga
* Imputación (`SimpleImputer`), escalado (`StandardScaler`), codificación categórica (si se habilita) y cualquier ponderación o remuestreo se ajustan (`fit`) **únicamente** con las filas de entrenamiento (`t_train`).
* Los conjuntos de validación (`t_val`) y prueba (`t_test`) solo reciben `.transform()` sin recalcular medias, medianas, desviaciones ni pesos.

---

## 3. Línea base, clasificadores a comparar y métricas

### 3.1 Línea base (baseline) determinista
* **Regla de recencia:**
  $$\hat{y}_{\text{baseline}}(i, t_c) = \begin{cases} 1 & \text{si } \text{recencia\_dias}(i, t_c) > 45 \\ 0 & \text{en caso contrario} \end{cases}$$
* **Protocolo de comparación:** se evalúa exactamente sobre las **mismas filas elegibles del corte de prueba $t_{\text{test}}$** que los clasificadores entrenados. Como score continuo referencial del baseline (útil solo para inspección de ordenamiento) se registra `recencia_dias`, mientras que la métrica directa de comparación en `PR2.pdf` es el **F1 de la clase abandono (`1`)** del baseline frente al del modelo elegido.

### 3.2 Modelos a comparar (mínimo 3)
Todos implementados como `sklearn.pipeline.Pipeline` parametrizables desde configuración:
1. **`LogisticRegression`** (`class_weight="balanced"`, `max_iter=1000`, `SimpleImputer` + `StandardScaler`): modelo lineal de referencia con coeficientes directamente interpretables.
2. **`DecisionTreeClassifier`** (`class_weight="balanced"`, `max_depth` y `min_samples_leaf` ajustados en `t_val`): captura reglas no lineales simples.
3. **`RandomForestClassifier`** (`class_weight="balanced"`, `n_estimators`, `max_depth`, `min_samples_leaf` ajustados en `t_val`): ensamble no lineal robusto a interacciones y ruido. *(El selector `clasificador` admite además `gradient_boosting` si se desea ampliar la comparación en `#19`.)*

### 3.3 Tratamiento del desbalance de clases
* La exactitud (`accuracy`) por sí sola es engañosa ante clases desbalanceadas (un modelo trivial que prediga siempre la clase mayoritaria tiene alta exactitud y `recall = 0` para abandono).
* **Estrategia adoptada:**
  1. Ponderación inversa en entrenamiento mediante `class_weight="balanced"` (solo afecta a los pesos durante `fit` en entrenamiento, manteniendo intacta la distribución real en `val` y `test` y siendo 100 % compatible con `skl2onnx` sin nodos externos de sobremuestreo).
  2. Ajuste explícito del **umbral de decisión $\theta$** en validación según la función de costo de negocio (§4).

### 3.4 Métricas obligatorias y caso borde en ROC-AUC
Para la clase positiva (`abandono = 1`), sobre `t_val` y `t_test`, se reportan obligatoriamente:
* **Precision**, **Recall** y **F1-score** al umbral $\theta$.
* **Matriz de confusión** (`tn`, `fp`, `fn`, `tp`).
* **ROC-AUC:** calculado con las probabilidades continuas de la clase positiva (`predict_proba[:, idx_pos]`), nunca con predicciones binarias ya umbralizadas.
* **Caso borde de una sola clase al calcular ROC-AUC:** si en un corte reducido todas las etiquetas observadas son `0` o todas son `1` (`len(set(y_true)) < 2`), `roc_auc_score` es matemáticamente indefinido. El pipeline debe:
  1. Capturar esa condición explícitamente sin abortar con excepción no controlada.
  2. Registrar `roc_auc: null` y `advertencia_una_clase: true` en el reporte y en `metrics.json`.
  3. Bloquear la promoción automática de un modelo cuyo corte de evaluación final tuvo una sola clase (alertando que se requiere ajustar `fecha_corte` o ventana para tener ambas clases representadas).

### 3.5 Metas de rúbrica (`PR2.pdf` §9.3 y §9.4)
| Nivel en rúbrica | Criterio mínimo de desempeño en corte de prueba |
| --- | --- |
| **Suficiente** | $\text{ROC-AUC} \ge 0.65$ y $\text{F1}_{\text{modelo}} > \text{F1}_{\text{baseline}}$ |
| **Excelente** | $\text{ROC-AUC} \ge 0.75$ y $\text{F1}_{\text{modelo}} \ge \text{F1}_{\text{baseline}} + 0.10$ |

> *Integridad analítica:* en `#19` y en la calificación en vivo se reportan los valores reales medidos sobre los datos cargados, incluso si resultaran inferiores a la meta; nunca se ajustan ni filtran datos de prueba para inflar métricas.

---

## 4. Selección de umbral por criterio de costo

Dejar el umbral fijo en `0.5` penaliza la rúbrica (`3.4`, Bueno/Suficiente). En cambio, el umbral $\theta$ se elige comparando los costos esperados sobre el corte de validación $t_{\text{val}}$ (o se recibe como parámetro en vivo durante la defensa).

### 4.1 Supuestos y parámetros de costo configurables
Como la tabla `farmacia.producto` no tiene costo histórico por fecha y la campaña real depende de la estrategia comercial, los parámetros de costo se declaran explícitamente en la configuración del pipeline:

| Parámetro configurable | Significado | Escenario ilustrativo por defecto |
| --- | --- | --- |
| `costo_contacto` ($C_{\text{contacto}}$) | Costo de contactar e incentivar (ej. cupón/SMS/descuento) a un cliente predicho en riesgo (`TP + FP`). | `Q15.00` por cliente contactado |
| `perdida_abandono` ($P_{\text{abandono}}$) | Margen esperado que se deja de percibir si un cliente se pierde (o ticket neto promedio de cliente activo en 60 d). | `Q120.00` por cliente perdido |
| `tasa_rescate` ($r \in (0, 1]$) | Fracción estimada de clientes que realmente responden y se retienen al ser contactados. | `0.35` (supuesto conservador; pérdida evitable neta $L_{\text{FN}} = r \cdot P_{\text{abandono}} = \text{Q}42.00$, o `r = 1.0` si se compara directamente frente al margen bruto perdido en escenario optimista) |

> **Escenarios obligatorios en `#19`:** además del escenario base configurable, el análisis evalúa sensibilidad en al menos dos escenarios (ej. campaña económica de bajo costo vs. incentivo alto / retención de alto margen) para mostrar al gerente cómo cambia el umbral óptimo $\theta^*$.

### 4.2 Ecuación de costo y columnas de la tabla comparativa
Para cada umbral candidato $\theta \in \{0.10, 0.15, \dots, 0.90\}$:
* **Clientes contactados:** $\text{TP}(\theta) + \text{FP}(\theta)$, con costo $(\text{TP} + \text{FP}) \cdot C_{\text{contacto}}$.
* **Abandonos no detectados (pérdida evitable):** $\text{FN}(\theta) \cdot L_{\text{FN}}$ (donde $L_{\text{FN}} = r \cdot P_{\text{abandono}}$).
* **Costo total bajo $\theta$:**
  $$\text{costo\_total}(\theta) = (\text{TP}(\theta) + \text{FP}(\theta)) \cdot C_{\text{contacto}} + \text{FN}(\theta) \cdot L_{\text{FN}}$$
* **Costo de referencia "no actuar"** ($\theta = 1.0$, nadie es contactado, $\text{TP} = \text{FP} = 0$, $\text{FN} = \text{TP} + \text{FN}$):
  $$\text{costo\_no\_actuar} = (\text{TP} + \text{FN}) \cdot L_{\text{FN}}$$
* **Ahorro neto frente a no actuar:**
  $$\text{ahorro\_vs\_no\_actuar}(\theta) = \text{costo\_no\_actuar} - \text{costo\_total}(\theta)$$

El umbral elegido en validación es:
$$\theta^* = \arg\min_{\theta} \text{costo\_total}(\theta)$$
(opcionalmente sujeto a una restricción configurable de `recall_minimo` o presupuesto máximo de contactos), y ese $\theta^*$ se evalúa una sola vez sobre $t_{\text{test}}$.

**Columnas obligatorias de la tabla comparativa:**
`umbral`, `precision`, `recall`, `f1`, `tp`, `fp`, `fn`, `tn`, `costo_total`, `ahorro_vs_no_actuar`.

Ejemplo ilustrativo (datos sintéticos únicamente para validar formato): [abandono-tabla-costos-ejemplo.csv](fixtures/abandono-tabla-costos-ejemplo.csv).

---

## 5. Plan de interpretabilidad (global e individual)

1. **Nivel global (reporte de Fase 2 en `#19`):**
   * Para `LogisticRegression`: magnitud y signo de los coeficientes sobre variables estandarizadas (`coef_[0]`), ordenados por $|\text{coef}|$.
   * Para `DecisionTreeClassifier` y `RandomForestClassifier`: **importancia por permutación** (`sklearn.inspection.permutation_importance`) calculada sobre el conjunto de validación/prueba (`scoring="roc_auc"` o `"f1"`), evitando sesgos de impureza en árboles.
2. **Nivel individual (`riesgo_abandono(cliente_id)` en Marketing `#10`/`#20`):**
   * `metrics.json` exporta, junto con el modelo, el resumen de interpretación por variable: peso/importancia global, dirección esperada respecto al riesgo y estadísticas de referencia del entrenamiento (`media` y `desv_estandar`).
   * Al evaluar a un cliente concreto en TypeScript, se calcula el aporte observable respecto a la población de referencia (desvío estandarizado ponderado por dirección e importancia) y se traducen los 2–3 factores principales a **lenguaje de negocio sin jerga**, por ejemplo:
     * *"Lleva 52 días sin comprar (la media de clientes activos es 21 días)"*
     * *"Su gasto en los últimos 90 días bajó 65 % respecto al tramo previo"*
   * Luego `clientes_en_riesgo` y `plan_de_retencion` cruzan los clientes en riesgo con su segmento de K-means para asignar la campaña de retención correspondiente.

---

## 6. Parametrización e interfaz prevista con el pipeline de Bruce (`#16`, `#21`, `#22`)

Alineado con la interfaz común de `fase2/` documentada en `#17` (`python -m fase2.pronostico --config ...`), el módulo de abandono vivirá en **`fase2/abandono/`** y aceptará ejecución independiente sin editar código:

```bash
python -m fase2.abandono --config config/fase2.yaml
```

### 6.1 Parámetros de entrada configurables (YAML / variables de entorno)
* **Conexión / fuente:** `DATABASE_URL` (desde entorno, nunca secretos en Git) o ruta a tablas limpias exportadas por `fase2/limpieza/` de Bruce.
* **Ventanas y horizonte:** `horizonte_dias` (default `60`), `ventana_features_dias` (default `90`), `cortes_entrenamiento`, `corte_validacion`, `corte_prueba`, `corte_produccion` (o `modo_cortes: auto`).
* **Modelo y decisión:** `clasificador` (`logistic_regression` | `decision_tree` | `random_forest`), `umbral` (`auto` para selección por costo en `val`, o flotante explícito para elección en vivo), `costos` (`costo_contacto`, `perdida_abandono`, `tasa_rescate`).
* **Identificadores y salidas:** `run_id`, `version_modelo`, `es_fixture: false`, `output_models_dir` (ej. `models/abandono/` o subcarpeta dentro de la carpeta versionada de Bruce) y `output_reports_dir` (ej. `reports/fase2/`).

### 6.2 Archivos de salida obligatorios por corrida
1. `models/abandono/model.onnx` — Pipeline entrenado y exportado con `skl2onnx` según [contracts/abandono-onnx.md](../../contracts/abandono-onnx.md).
2. `models/abandono/metrics.json` — Metadatos, métricas, matriz de confusión, tabla de costos, orden/tipos de variables y parámetros efectivos.
3. `reports/fase2/abandono_reporte.html` (o notebook ejecutado `.ipynb`/`.html`) — Curvas, comparación de los 3 modelos vs. baseline `>45d`, tabla de umbral/costo e interpretación global y de casos ejemplo.
4. `output/fase2/clientes_riesgo_corte.csv` — Listado por `cliente_id` en el corte operativo más reciente (para trazabilidad con el reporte de retención por segmento).
