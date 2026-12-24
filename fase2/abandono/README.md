# Módulo `fase2/abandono/` — Clasificación de abandono y exportación ONNX (`#19`)

Los nuevos entrenamientos incorporan el segmento K-means de RFM al clasificador.
Los centros y la escala se ajustan solo con entrenamiento y se guardan en
`metrics.json`. Marketing los reutiliza para calcular el tensor. Los modelos
históricos de 11 variables siguen siendo compatibles.

Para ejecutar el [notebook reproducible](../notebooks/modulo11_reproducible.ipynb)
con datos sintéticos y sin credenciales, instala `requirements-notebooks.txt`.
El generador permite repetir la ejecución desde la raíz del repositorio.

```bash
python scripts/crear_notebook_modulo11.py --ejecutar
```

El notebook escribe modelos y reportes de demostración en una carpeta temporal.
Para evaluar la base del tutor, usa el CLI con `FASE2_DATABASE_URL` autorizado.

Implementa el diseño metodológico de [#15](../../docs/fase-2/diseno-clasificacion-abandono.md), las definiciones de variables y etiqueta de [abandono-variables-y-etiqueta.md](../../docs/fase-2/abandono-variables-y-etiqueta.md) y el contrato ONNX de [contracts/abandono-onnx.md](../../contracts/abandono-onnx.md).

## 1. Entorno y dependencias

```bash
python3 -m venv .venv-abandono
source .venv-abandono/bin/activate
pip install -r requirements-abandono.txt
```

## 2. Ejecución independiente (CLI para Bruce / `#22`)

Sin secretos en el repositorio: la conexión de solo lectura se toma de `FASE2_DATABASE_URL` (o la variable declarada en `origen.postgres.url_env`). El módulo lee primero las vistas autorizadas de solo lectura (`vw_ventas_resumen`, `vw_detalle_ventas`, `vw_catalogo_farmaceutico`, `vw_clientes_analisis`, `vw_sucursales_publicas`, sin PII) y usa tablas base si las vistas aún no están desplegadas.

```bash
export FASE2_DATABASE_URL="postgresql://robotin_gerente:<PASSWORD>@<HOST>:5433/farmacia"
python -m fase2.abandono --config fase2/abandono/config.example.yaml
```

### Firma compatible con `fase2.pipeline` (`#16` / `#22`)

```yaml
etapas:
  abandono:
    modo: real
    comando: [python, -m, fase2.abandono]
    usa_postgres: true
    depende_de: [limpieza]
    salidas_obligatorias: [model.onnx, metrics.json]
    parametros:
      horizonte_dias: 60
      ventana_features_dias: 90
      regla_base_dias: 45
      clasificador: auto
      umbral: auto
      cortes:
        modo: auto
        paso_dias: 30
      costos:
        moneda: "Q"
        costo_contacto: 15.0
        perdida_abandono: 120.0
        tasa_rescate: 0.35
```

Cuando `fase2.pipeline` invoca:

```bash
python -m fase2.abandono --config <run_dir>/config.efectiva.yaml --run-dir <run_dir> --salida <run_dir>/abandono
```

el módulo respeta `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`, calcula `es_fixture` de forma coherente con el runner (`true` si alguna etapa está en `simulada`, `false` si todas son reales) y escribe `model.onnx` y `metrics.json` (incluyendo `version_modelo` y `modelo_version`) en `--salida`.

### Overrides rápidos por CLI (sin editar código)

```bash
python -m fase2.abandono --config fase2/abandono/config.example.yaml \
  --clasificador logistic_regression \
  --umbral 0.45 \
  --horizonte-dias 60 \
  --salida /tmp/abandono_alt \
  --reports-dir /tmp/abandono_reporte
```

También acepta `--csv-dir ruta/a/csvs_limpios` para pruebas locales o CI sin PostgreSQL.

## 3. Verificación de paridad Python ↔ TypeScript (`onnxruntime-node`)

```bash
node fase2/abandono/verify_parity.mjs \
  --models-dir models/abandono \
  --out fase2/abandono/evidencias/paridad-py-ts.json
```

La evidencia generada compara `sklearn`, `onnxruntime` (Python) y `onnxruntime-node` (TypeScript, usando `servers/marketing/node_modules`) sobre un vector completo y un vector con `NaN` válido en `antiguedad_dias`, exigiendo $|\hat{p}_{\text{py}} - \hat{p}_{\text{ts}}| \le 10^{-5}$ y clasificación idéntica.

## 4. Pruebas automatizadas

```bash
python -m pytest -v tests/test_fase2_abandono.py
```

Las pruebas verifican:
* Que insertar o modificar compras futuras (`> fecha_corte`) cambia únicamente la etiqueta y **nunca** las 11 variables al corte (`diff == 0.0`).
* Exclusión de ventas anónimas (`cliente_id IS NULL`) y de columnas PII (`nombre`, `correo`, `fecha_nacimiento`, `municipio`).
* Rechazo de cortes incompletos (`t_c + H > T_max`) y de cortes con fuga (`t_train + H > t_val`).
* Caso borde de una sola clase en `ROC-AUC` (`null` + `advertencia_una_clase: true`).
* Exactitud de la tabla de costos y selección de umbral.
* Exportación ONNX real + paridad Python–TypeScript en inferencia y cálculo de variables (`computeClientChurnFeatures`).
* Lectura de solo lectura en PostgreSQL cuando `FASE2_DATABASE_URL` está definido.

## 5. Resultados y artefactos publicados (`#19`)

* Modelo y metadatos: [`models/abandono/model.onnx`](../../models/abandono/model.onnx) y [`models/abandono/metrics.json`](../../models/abandono/metrics.json)
* Notebook parametrizado ejecutado: [`abandono_entrenamiento.ipynb`](abandono_entrenamiento.ipynb)
* Reporte HTML autocontenido y CSVs: [`docs/fase-2/resultados/abandono/`](../../docs/fase-2/resultados/abandono/)
* Evidencia de paridad Python ↔ TypeScript: [`evidencias/paridad-py-ts.json`](evidencias/paridad-py-ts.json)

### Nota de honestidad sobre la métrica de prueba en `base_datos_p2`

* En la corrida sobre `base_datos_p2` (`2025-06-01` .. `2026-11-30`, 10 cortes de entrenamiento = 1,108 filas, validación `2026-08-02` = 120 filas, prueba `2026-10-01` = 120 filas):
  * En **validación**, `RandomForestClassifier` superó a la línea base (`val_f1 = 0.9067` vs `0.8732`), por lo que fue seleccionado sin mirar `test`.
  * En **prueba**, la regla fija `recencia_dias > 45` alcanzó `F1 = 0.9250` (`TP=37, FP=1, FN=5, TN=77`, `ROC-AUC=0.9666`), porque en la base sintética los clientes abandonan de forma acumulativa y permanente (mediana de recencia de los abandonos en prueba: `174 días`).
  * `RandomForestClassifier` (umbral `0.55` elegido por costo en validación) obtuvo `ROC-AUC = 0.9441`, `Precision = 0.8837`, `Recall = 0.9048` (detecta 1 abandono más que la línea base), `F1 = 0.8941`, `costo_total = Q813.00` (ahorro `Q951.00` vs no actuar; frente a `Q780.00` de la línea base).
  * Siguiendo la regla de integridad de `#15` y `PR2.pdf`, los resultados se publican sin alterar ni ajustar sobre `test`.

### Criterio del selector en la rama de mejora de métricas

Los números anteriores son evidencia histórica de `pc2-final-002` y de la corrida `revision-local-20261223-203802`; se conservan sin reescribir. El selector actualizado ajusta cada candidato con entrenamiento, selecciona sus hiperparámetros con ROC-AUC de validación y obtiene para cada clasificador un umbral con el mismo costo de retención, grilla y restricción de recall sobre validación. Con `clasificador: auto`, elige el menor costo de validación; los desempates usan ROC-AUC, F1 y cercanía del umbral a `0.50`. Después evalúa una sola vez cada elección sobre las mismas filas del corte de prueba. La comparación CSV mantiene sus columnas y muestra cada modelo con su umbral seleccionado por este criterio.
