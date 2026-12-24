# Módulo de reglas de asociación (`fase2/reglas/`, Issue #18)

Implementación reproducible en Python (`mlxtend` + `pandas`) del contrato [contracts/reglas-asociacion.md](../../contracts/reglas-asociacion.md) para construir canastas de compra por `venta_id` a granularidad `producto_id`, minar reglas con **FP-Growth** (`lift > 1.0`) y exportar `reglas.json` y `metrics.json` compatibles con `servers/marketing` y `fase2.pipeline`.

## Modos de ejecución soportados

### 1. Reproducción independiente sobre los datos oficiales de ejemplo (`02_datos_ejemplo.sql`)

```bash
python -m fase2.reglas --config fase2/reglas/config.example.yaml
```

Genera en [docs/fase-2/resultados/reglas/](../../docs/fase-2/resultados/reglas/):
- `reglas.json` y `metrics.json` (con `reglas_version`, `run_id`, `fecha_corte`, parámetros, auditoría de canastas y evaluación `acierto@5` vs baseline de más vendidos).
- `reglas_reporte.md` y `reglas_reporte.html` (incluyendo tablas de soporte/confianza/lift y 3 propuestas comerciales con margen `precio_venta - costo`).

### 2. Sobre carpeta de CSVs limpios o PostgreSQL `READ ONLY`

```bash
# Desde CSVs limpios (ej. salida de fase2.limpieza):
python -m fase2.reglas --config fase2/reglas/config.example.yaml --csv-dir path/a/limpieza/datos --salida salidas/reglas

# Invocado automáticamente por fase2.pipeline (--run-dir):
python -m fase2.reglas --config <run_dir>/config.efectiva.yaml --run-dir <run_dir> --salida <run_dir>/reglas
```

Para leer desde PostgreSQL de solo lectura en modo `postgres`, exporta `FASE2_DATABASE_URL` y omite `--sql-dump` / `--csv-dir`.

La variable de conexión tiene prioridad sobre el SQL de ejemplo. El pipeline aplica la limpieza de la corrida y conserva los costos autorizados para calcular márgenes. La evaluación reserva las últimas semanas **hasta** el corte, entrena reglas y línea base con el periodo anterior y reajusta las reglas publicadas con todo el historial hasta el corte. El reporte separa la evidencia observada de las posibles causas.

Los mínimos predeterminados de soporte (1 %) y confianza (20 %) son configurables. El reporte compara nueve combinaciones en una validación interna anterior a la prueba final. Sugiere una combinación por acierto global y conserva la configuración vigente en caso de empate. La sugerencia queda registrada sin modificar automáticamente los parámetros de la corrida. Un soporte bajo puede producir asociaciones inestables.

El [notebook del módulo 12](../notebooks/modulo12_reproducible.ipynb) ejecuta la demostración con el SQL de ejemplo. Para la base del tutor, consulta la [guía de ejecución](../../docs/fase-2/guia-ejecucion-tutor.md).

La [verificación de la corrida integrada](../../docs/fase-2/verificacion-modulo12.md) documenta las métricas observadas y las limitaciones.
