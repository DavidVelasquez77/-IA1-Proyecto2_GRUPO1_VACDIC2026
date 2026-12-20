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

El runner invoca `<comando> --config <run>/config.efectiva.yaml --run-dir <run> --salida <run>/<etapa>` y exporta `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`. Una etapa real de `abandono` o `reglas` debe escribir esos `run_id` y `fecha_corte` en su `metrics.json`; si no coinciden, el paquete no se publica. Compras usa el pronóstico, por eso `pronostico` va antes. SARIMA queda para el issue #33 y no se entrena en #23. La limpieza real (#22) reemplaza la etapa simulada `limpieza` de la misma forma.

## Quiebres, pronóstico y compras (#23)

El módulo ejecutable `fase2.pronostico` lee Farmacia con una transacción de solo lectura, valida los granos y conserva el contrato `pronostico_compras.csv` del #17. Requiere las dependencias fijadas en `requirements-fase2.txt`. `fase2/config.example.yaml` y `fase2/config.pronostico.example.yaml` son conservadoras: `ventas_completas` e `inventario_disponibilidad_verificada` quedan en `false`. La configuración explícita `fase2/pronostico/config.example.yaml` habilita ambos como supuestos exclusivos de la copia sintética de demostración. Para otra base, empiece con ambos en `false` y habilítelos solo con evidencia verificable. La URL solo se entrega mediante `FASE2_DATABASE_URL` y el corte se cambia en YAML, sin modificar código.

Desde la raíz, con una copia local de Farmacia:

```powershell
$env:FASE2_DATABASE_URL = 'postgresql://<usuario>:<clave>@127.0.0.1:<puerto>/farmacia'
python -m fase2.pronostico --config fase2/pronostico/config.example.yaml --salida "$env:LOCALAPPDATA\Robotin\fase2-pronostico"
```

La salida contiene `panel_semanal.csv`, `join_audit.csv`, `quiebres.csv`, `predicciones_backtest.csv`, `metricas_pronostico.csv`, `pronostico_actual_detalle.csv`, `pronostico_compras.csv`, `compras_estado.csv`, `decisiones_precio_promocion.csv`, `calidad_datos.json`, gráficas y `reporte-quiebres-pronostico.html`. Mantenga estos artefactos locales cuando la base pueda contener datos del curso.

Para probar el contrato con el runner, copie `fase2/config.pronostico.example.yaml`, ajuste cobertura/corte a la fuente y ejecute:

```powershell
python -m fase2.pipeline --config config.pronostico.local.yaml --solo pronostico
```

El runner pasa `--config`, `--run-dir` y `--salida`; la etapa acepta los tres y escribe `pronostico_compras.csv`, métricas y reporte en su carpeta. El ejemplo de runner configura solo la etapa de pronóstico para no esperar a #22 ni ejecutar etapas ajenas.

La configuración DEMO declara, como supuestos sintéticos, el intervalo completo de ventas y la disponibilidad temporal de las fotos. Un cero solo se infiere cuando ambos controles están habilitados, hay foto positiva en esa semana y la sucursal no estuvo cerrada toda la semana. Las demás ausencias quedan desconocidas. Si no se puede verificar la procedencia de las fotos, dé `inventario_disponibilidad_verificada: false`: no participan en la inferencia o censura de ceros, las variables del modelo ni las compras. Sin inventario verificado no hay existencias al corte para emitir una cantidad sugerida.

Promociones, eventos y reportes epidemiológicos no se incluyen como predictores porque el esquema no registra cuándo se publicaron. Se conservan como evidencia retrospectiva de los quiebres. El inventario usa la última foto fechada al corte como un mismo punto de partida para los cuatro horizontes. `nivel_servicio: 0.95`, `plazo_reposicion_semanas: 2` y el mínimo de dos errores para estimar sigma son supuestos de esta demo, no política aprobada. Sin pronóstico completo, foto disponible o dos errores históricos a un paso, `cantidad_sugerida_total_4_semanas` queda vacía y el motivo se registra en `compras_estado.csv`. El esquema no identifica moneda; confirmar con Diego antes de mostrar importes como quetzales.

## Códigos de salida

`0` corrida completa · `2` configuración inválida · `3` fuente inaccesible · `4` una etapa falló · `5` falta una salida obligatoria o el paquete no valida. Con `--solo etapa1,etapa2` se ejecuta un subconjunto, pero nunca se publica paquete.

## Pruebas

```bash
python -m unittest tests.test_pipeline_runner tests.test_pipeline_contract -v
```
