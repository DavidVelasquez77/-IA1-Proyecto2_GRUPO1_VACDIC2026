# Módulo 10 · Verificación y defensa

## Ejecutar

Desde la raíz del repositorio, instala las dependencias de Fase 2 y configura
`FASE2_DATABASE_URL` en tu entorno privado con el rol de lectura
`robotin_gerente`. La conexión debe apuntar a la Farmacia de prueba autorizada.
El YAML de ejemplo contiene fechas y parámetros de cobertura, sin credenciales.

```powershell
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --validar
$id = 'mod10-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id $id --solo limpieza,pronostico
Invoke-Item "salidas/fase2/$id/pronostico/reporte-quiebres-pronostico.html"
```

La corrida parcial no publica el paquete de modelos. Para las cinco etapas,
omite `--solo limpieza,pronostico`. Para cambiar de base, actualiza la variable
de conexión y ajusta las fechas de cobertura y corte en una copia del YAML.
El corte debe ser domingo. Usa un identificador nuevo por corrida.

## Qué revisar

* `limpieza/reporte_calidad.md` y `reporte_calidad.json` muestran reglas,
  descartes y cuarentena. `limpieza/datos/` contiene las vistas analíticas
  limpiadas que consume el pronóstico. La lectura de PostgreSQL es de solo
  lectura y no modifica la base.
* `pronostico/quiebres.csv` identifica cada alerta, periodo, cambio en unidades
  e importe neto, hipótesis y fuentes concretas. `sin_causa_confirmada` indica
  evidencia insuficiente. Una coincidencia temporal no demuestra causalidad.
* `pronostico/metricas_pronostico.csv` compara MAE y RMSE sobre la intersección
  temporal indicada. `importancia_variables.csv` muestra los coeficientes
  estandarizados de Ridge o la importancia del bosque por horizonte. Son medidas
  descriptivas del ajuste y pueden repartirse entre variables correlacionadas.
* `pronostico/pronostico_compras.csv` contiene las cuatro semanas y
  `compras_estado.csv` explica los faltantes. Una cantidad vacía indica que
  faltan datos para calcularla. Se habilita inventario temporal solo tras
  verificar su disponibilidad al corte y se requiere historial de errores.
* `pronostico/decisiones_precio_promocion.csv` relaciona las propuestas
  condicionadas con evidencia histórica y el pronóstico del modelo elegido.
  No estima elasticidad ni margen. Explica también cuándo dejaría de funcionar
  el modelo, por ejemplo ante cambios de surtido o patrones no observados.

## Señales disponibles al corte

El descuento observado de semanas anteriores se calcula con ventas hasta el
origen. Las fechas de vigencia de promociones y eventos no prueban cuándo se
conocieron. Si existe evidencia verificable, se puede configurar
`origen.cobertura.senales_disponibilidad_csv` con la ruta de un CSV con
`fuente,id,disponible_desde`. Las fuentes admitidas son `promocion` (id de
promoción), `evento` (id de evento) y `epidemiologia` (id del reporte).
La fecha debe corresponder a la disponibilidad de esa versión del registro.
Se utilizan solo registros conocidos al cierre del origen de cada predicción.
La huella del archivo queda en `calidad_datos.json`. Sin esa evidencia las
señales quedan reservadas para el análisis retrospectivo. No se deben inventar
fechas de publicación para completar el archivo.

## Pruebas

### Notebook ejecutable

Desde la raíz, instala las dependencias en un entorno virtual y registra su
kernel. Los comandos siguientes usan el Python activo del entorno.

```powershell
python -m pip install -r requirements-notebooks.txt
python -m ipykernel install --sys-prefix --name robotin-fase2 --display-name "Robotín Fase 2"
python scripts/ejecutar_notebook_modulo10.py
python -m jupyterlab fase2/notebooks/modulo10_reproducible.ipynb
```

El notebook usa una Farmacia completamente sintética de 60 semanas, con ventas,
promociones, eventos, inventario y epidemiología conocidos. Ejecuta las
funciones de uniones, quiebres, comparación temporal, pronóstico, compras y
decisiones. El ejemplo rápido compara ingenuo, Ridge y bosque. El pipeline
completo incluye también SARIMA. El ejecutor guarda una copia ejecutada en
`salidas/notebooks/modulo10_ejecutado.ipynb`. Para consultar una corrida real
ya generada, define `ROBOTIN_MOD10_RUN_DIR` con su carpeta antes de abrir
Jupyter. El notebook solo lee los artefactos de esa corrida.

### Escenario con ventas de Farmacia e inventario simulado

Para ilustrar compras cuando falta una foto verificada, se puede ejecutar un
escenario independiente. Requiere la conexión privada de solo lectura
`FASE2_DATABASE_URL` y una carpeta de salida nueva.

```powershell
$salida = Join-Path $env:LOCALAPPDATA ('Robotin/mod10-simulado-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
python -m fase2.pronostico --config fase2/config.integrado.example.yaml --salida $salida --escenario-sintetico
Invoke-Item (Join-Path $salida 'reporte-quiebres-pronostico.html')
```

Este escenario conserva las ventas consultadas y sustituye el inventario en
memoria por fotos hipotéticas calculadas con las cuatro semanas anteriores.
Puede usar varianza agrupada de sucursales del mismo producto cuando faltan
errores propios. Si tampoco hay varianza suficiente, usa un buffer hipotético
de media semana del pronóstico, identificado en `compras_estado.csv`.
Los CSV de inventario, procedencia y compras quedan en la
salida local. El reporte identifica la simulación. Las cantidades no son
órdenes reales. El escenario nunca modifica PostgreSQL ni se publica como
paquete del pipeline. Las métricas de una simulación no acreditan la meta en
la base del tutor.

```powershell
python -m pytest tests/test_fase2_modulo10.py tests/test_fase2_pronostico.py tests/test_fase2_sarima.py -q
```

Los resultados de la base de práctica no anticipan la mejora en la base del
tutor. La meta de 15 % se comprueba con la comparación temporal común y se
informa aunque no se alcance.
