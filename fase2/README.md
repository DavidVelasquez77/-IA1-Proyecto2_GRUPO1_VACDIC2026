# Pipeline de Fase 2

Runner local del issue **#21 (`RBT-M4-01`)**. Sigue el contrato de [contracts/pipeline.md](../contracts/pipeline.md).

## Ejecutar el ejemplo

Desde la raíz del repositorio:

```bash
python -m pip install -r requirements-fase2.txt
python -m fase2.pipeline --config fase2/config.example.yaml --validar   # solo valida
python -m fase2.pipeline --config fase2/config.example.yaml             # corre todas las etapas
```

El ejemplo usa etapas simuladas y no necesita PostgreSQL. Cada corrida crea `salidas/fase2/run-AAAAMMDD-NNN/` con `run.json`, `logs/`, una carpeta por etapa y, si todo terminó bien, `paquete/models/` listo para Marketing.

## Adaptarlo a tu computadora

Copia `fase2/config.example.yaml` a `config.yaml` (no se versiona si contiene datos locales) y cambia:

| Qué cambiar | Campo |
| --- | --- |
| Instancia de PostgreSQL | Exporta la URL en la variable de `origen.postgres.url_env` (por defecto `FASE2_DATABASE_URL`). La URL nunca va en el YAML. |
| Carpeta de CSV de práctica | `origen.practica.directorio` |
| Dónde se guardan las corridas | `salida.directorio` |
| Fecha de corte | `fecha_corte` (domingo de la última semana completa) |
| Modelos y mínimos | `etapas.<etapa>.parametros` |

```bash
export FASE2_DATABASE_URL='postgresql://usuario:clave@host:5433/farmacia'
python -m fase2.pipeline --config config.yaml
```

## Cambiar un mock por el módulo real

Cada dueño cambia **solo su etapa**:

```yaml
  abandono:
    modo: real
    comando: [python, -m, fase2.abandono]
    usa_postgres: true
    depende_de: [limpieza]
    salidas_obligatorias: [model.onnx, metrics.json]
```

El runner invoca `<comando> --config <run>/config.efectiva.yaml --run-dir <run> --salida <run>/<etapa>` y exporta `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`. Una etapa real de `abandono` o `reglas` debe escribir esos `run_id` y `fecha_corte` en su `metrics.json`; si no coinciden, el paquete no se publica. Compras usa el pronóstico, por eso `pronostico` va antes. SARIMA forma parte de la comparación de David dentro de `pronostico`. La limpieza real (#22) reemplaza la etapa simulada `limpieza` de la misma forma.

## Códigos de salida

`0` corrida completa · `2` configuración inválida · `3` fuente inaccesible · `4` una etapa falló · `5` falta una salida obligatoria o el paquete no valida. Con `--solo etapa1,etapa2` se ejecuta un subconjunto, pero nunca se publica paquete.

## Pruebas

```bash
python -m unittest tests.test_pipeline_runner tests.test_pipeline_contract -v
```
