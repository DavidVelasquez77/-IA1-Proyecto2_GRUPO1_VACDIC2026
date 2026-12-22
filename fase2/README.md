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

El runner invoca `<comando> --config <run>/config.efectiva.yaml --run-dir <run> --salida <run>/<etapa>` y exporta `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`. Una etapa real de `abandono` o `reglas` debe escribir esos `run_id` y `fecha_corte` en su `metrics.json`; si no coinciden, el paquete no se publica. Compras usa el pronóstico, por eso `pronostico` va antes. #33 agrega SARIMA a la comparación temporal del pronóstico. La limpieza real (#22) reemplaza la etapa simulada `limpieza` de la misma forma.

## Quiebres, pronóstico y compras (#23)

El módulo ejecutable `fase2.pronostico` lee Farmacia con una transacción de solo lectura, valida los granos y conserva el contrato `pronostico_compras.csv` del #17. Requiere las dependencias fijadas en `requirements-fase2.txt`. `fase2/config.example.yaml` y `fase2/config.pronostico.example.yaml` son conservadoras: `ventas_completas` e `inventario_disponibilidad_verificada` quedan en `false`. La configuración explícita `fase2/pronostico/config.example.yaml` habilita ambos como supuestos exclusivos de la copia sintética de demostración. Para otra base, empiece con ambos en `false` y habilítelos solo con evidencia verificable. La URL solo se entrega mediante `FASE2_DATABASE_URL` y el corte se cambia en YAML, sin modificar código.

Desde la raíz, con una copia local de Farmacia:

```powershell
$env:FASE2_DATABASE_URL = 'postgresql://<usuario>:<clave>@127.0.0.1:<puerto>/farmacia'
python -m fase2.pronostico --config fase2/pronostico/config.example.yaml --salida "$env:LOCALAPPDATA\Robotin\fase2-pronostico"
```

La salida contiene `panel_semanal.csv`, `join_audit.csv`, `quiebres.csv`, `predicciones_backtest.csv`, `metricas_pronostico.csv`, `metricas_pronostico_serie.csv`, `pronostico_actual_detalle.csv`, `pronostico_compras.csv`, `compras_estado.csv`, `decisiones_precio_promocion.csv`, `calidad_datos.json`, gráficas y `reporte-quiebres-pronostico.html`. `predicciones_backtest.csv` conserva el estado y el motivo de cada intento, incluso cuando SARIMA no entrenó. Mantenga estos artefactos locales cuando la base pueda contener datos del curso.

Para probar el contrato con el runner, copie `fase2/config.pronostico.example.yaml`, ajuste cobertura/corte a la fuente y ejecute:

```powershell
python -m fase2.pipeline --config config.pronostico.local.yaml --solo pronostico
```

El runner pasa `--config`, `--run-dir` y `--salida`; la etapa acepta los tres y escribe `pronostico_compras.csv`, métricas globales y por serie, predicciones del backtest y reporte en su carpeta. El ejemplo de runner configura solo la etapa de pronóstico para no esperar a #22 ni ejecutar etapas ajenas.

### SARIMA semanal (#33)

El candidato usa `statsmodels.tsa.statespace.SARIMAX` por producto y sucursal. Ajusta una vez por serie y corte y pronostica los cuatro pasos de ese origen; no reentrena por horizonte. `orden: [p,d,q]` y `orden_estacional: [P,D,Q,s]` están fijados en ambos YAML de pronóstico. Los candidatos semanales `s=4,13,26,52` se evalúan por serie y corte con tres bloques internos de cuatro semanas anteriores al corte. El seasonal-naive debe mejorar al menos 10% la MAE de la media de las últimas cuatro semanas y ganar en al menos dos bloques; si no, esa serie no recibe un periodo estacional ni un ajuste SARIMA. Un candidato también necesita dos ciclos consecutivos elegibles antes de cada bloque. En los paneles locales de demostración disponibles, ninguna temporada mejoró la MAE agregada: `s=4` quedó entre −26.6% y −29.1%, `s=13` entre −30.9% y −32.4% y `s=26` entre −6.1% y −25.3%. Hubo elecciones aisladas (dos series para `s=26` en octubre y una para `s=13` en noviembre), sin un periodo consistente para el conjunto; `s=52` no fue evaluable con 78 semanas. Un hueco desconocido no se rellena con cero; la falta de historia, una cola discontinua, un periodo sin evidencia, fallo o falta de convergencia queda registrada por serie, corte y horizonte.

Las predicciones SARIMA negativas se recortan a cero y se marcan. Una salida no finita o un ajuste fallido no se cuenta como SARIMA; si `respaldo_ingenuo` está habilitado, el pronóstico actual identifica `ingenuo_respaldo_sarima`. `auto` incluye SARIMA solo cuando la intersección temporal de los cuatro modelos tiene al menos `seleccion_min_n_comun` predicciones y al menos `seleccion_min_proporcion_comun` de la intersección baseline/Ridge/bosque. En caso contrario selecciona entre esos tres modelos en su propia intersección. La intersección de los cuatro permanece visible aunque esté vacía. Si `sarima` se selecciona manualmente, el reporte compara solo sobre la intersección de los cuatro modelos y deja claro si la muestra no alcanza para una conclusión.

Para repetir la evidencia sintética determinista (sin conectarse a Farmacia ni guardar artefactos), ejecuta `python scripts/benchmark_sarima_synthetic.py`. Imprime métricas por horizonte, cobertura propia y común, tiempo de ajuste y el motivo por el que una serie anual `s=52` de 78 semanas no se ajusta. La serie de 72 semanas usa una temporada artificial de 12 semanas para probar la comparación; no valida estacionalidad anual. Para evaluar los candidatos sobre un panel local ya generado, ejecuta `python scripts/diagnose_sarima_seasonality.py --panel <ruta-panel_semanal.csv> --cutoff AAAA-MM-DD`; el script excluye todo lo posterior a cada corte y solo reporta el filtro de evidencia, no una afirmación causal.

Para incorporarlo en #22, Bruce mantiene `comando: [python, -m, fase2.pronostico]`, agrega `sarima` y sus parámetros a `etapas.pronostico.parametros` y declara `metricas_pronostico_serie.csv`, `candidatos_estacionalidad.csv` y el reporte HTML entre las salidas obligatorias. El comando y las columnas de `pronostico_compras.csv` no cambian; `fase2/config.pronostico.example.yaml` muestra la etapa aislada.

La configuración DEMO declara, como supuestos sintéticos, el intervalo completo de ventas y la disponibilidad temporal de las fotos. Un cero solo se infiere cuando ambos controles están habilitados, hay foto positiva en esa semana y la sucursal no estuvo cerrada toda la semana. Las demás ausencias quedan desconocidas. Si no se puede verificar la procedencia de las fotos, dé `inventario_disponibilidad_verificada: false`: no participan en la inferencia o censura de ceros, las variables del modelo ni las compras. Sin inventario verificado no hay existencias al corte para emitir una cantidad sugerida.

Promociones, eventos y reportes epidemiológicos no se incluyen como predictores porque el esquema no registra cuándo se publicaron. Se conservan como evidencia retrospectiva de los quiebres. El inventario usa la última foto fechada al corte como un mismo punto de partida para los cuatro horizontes. `nivel_servicio: 0.95`, `plazo_reposicion_semanas: 2` y el mínimo de dos errores para estimar sigma son supuestos de esta demo, no política aprobada. Sin pronóstico completo, foto disponible o dos errores históricos a un paso, `cantidad_sugerida_total_4_semanas` queda vacía y el motivo se registra en `compras_estado.csv`. El esquema no identifica moneda; confirmar con Diego antes de mostrar importes como quetzales.

### Lectura con el rol `robotin_gerente`

La extracción real usa únicamente las vistas autorizadas en `db/roles.sql`: `vw_ventas_resumen`, `vw_detalle_ventas`, `vw_catalogo_farmaceutico`, `vw_sucursales_publicas`, `vw_inventario_historico`, `vw_promociones`, `vw_abastecimiento`, `vw_eventos_sucursal` y `vw_reporte_epidemiologico`. `vw_ventas_resumen` conserva un encabezado por `venta_id`; `vw_detalle_ventas` aporta líneas y el lector no selecciona `total_venta`, por lo que el encabezado no se suma una vez por cada detalle. La dimensión de laboratorios se deriva del catálogo y se valida como única por `laboratorio_id`. `costo` y `fecha_apertura` no participan en cálculos del pronóstico y no se seleccionan.

Verificación local del 21-12-2026: la copia aislada ya contenía el esquema base; se aplicó `db/roles.sql` con contraseñas desechables que no salieron de la ejecución y se corrió el módulo usando `FASE2_DATABASE_URL` para `robotin_gerente`. Ridge quedó elegido, con MAE 1.332825 frente a 1.511295 de la referencia ingenua: mejora de 11.81 %, por debajo de la meta de 15 %. El CSV de compras conservó 8 columnas y 304 filas; 260 filas contienen total sugerido y las demás dejan el dato vacío. Los artefactos quedaron fuera del repositorio en `%LOCALAPPDATA%\Robotin\issue23-output-robotin-gerente-2026-12-21`. Esta corrida valida la Fase 2 con una copia sintética; no demuestra acceso remoto a la Farmacia de PC2 ni reemplaza la prueba con la base nueva del tutor.

### Repetir solo pronóstico en una base real (Bruce · PC2)

Usa una conexión privada con el rol de solo lectura `robotin_gerente`; `robotin_auth` se reserva para iniciar sesión en Robotín y no sirve para el pipeline. No uses `FASE2_DATABASE_URL` de una cuenta administrativa. La configuración de la copia sintética tiene supuestos de cobertura y disponibilidad en `true`, así que crea una copia local conservadora fuera del repositorio y ejecuta directamente el módulo de pronóstico, sin limpiar datos ni correr otras etapas:

```powershell
$python = 'python' # activa antes el entorno de Bruce instalado desde requirements-fase2.txt
$runTag = Get-Date -Format 'yyyyMMdd-HHmmss'
$localRoot = Join-Path $env:LOCALAPPDATA 'Robotin'
New-Item -ItemType Directory -Force -Path $localRoot | Out-Null
$config = Join-Path $localRoot "pronostico-pc2-$runTag.yaml"
$salida = Join-Path $localRoot "pronostico-pc2-salida-$runTag"
Copy-Item -LiteralPath 'fase2/pronostico/config.example.yaml' -Destination $config
$yaml = Get-Content -LiteralPath $config -Raw
$yaml = $yaml.Replace('ventas_completas: true', 'ventas_completas: false')
$yaml = $yaml.Replace('inventario_disponibilidad_verificada: true', 'inventario_disponibilidad_verificada: false')
Set-Content -LiteralPath $config -Value $yaml -NoNewline -Encoding utf8
if (-not $env:FASE2_DATABASE_URL) { throw 'Configura FASE2_DATABASE_URL en el entorno privado como robotin_gerente' }
& $python -m fase2.pronostico --config $config --salida $salida
```

La salida local conserva el CSV y reporte fuera del repo. Si las fotos no tienen procedencia verificable, la configuración conservadora deja vacías las cantidades de compra; no habilites los supuestos sintéticos para forzar cantidades. La ejecución de PC2 sigue pendiente; la mejora de 11,81 % registrada arriba corresponde únicamente a la copia sintética.

## Códigos de salida

`0` corrida completa · `2` configuración inválida · `3` fuente inaccesible · `4` una etapa falló · `5` falta una salida obligatoria o el paquete no valida. Con `--solo etapa1,etapa2` se ejecuta un subconjunto, pero nunca se publica paquete.

## Pruebas

```bash
python -m unittest tests.test_pipeline_runner tests.test_pipeline_contract -v
```
