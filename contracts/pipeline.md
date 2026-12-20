# Contrato del pipeline de Fase 2

Contrato del issue **#16 (`RBT-M3-01`)**. Lo implementan **#21 (`RBT-M4-01`)**, con el runner y las etapas simuladas, y **#22 (`RBT-M4-07`)**, con la limpieza y la integración real. Lo consumen David (#23, #33), Gahel (#18, #32) y Diego (#19, #20).

## 1. Fuentes

* **PostgreSQL alimenta el análisis.** Los módulos de pronóstico, compras, reglas y abandono leen las tablas completas de `farmacia`.
* **Los CSV de práctica demuestran la limpieza.** El reporte de calidad antes y después se genera con ellos.
* El reporte de cada corrida conserva el origen de los datos sin secretos: tipo de fuente, host, base, archivos y huellas SHA-256.

El detalle de columnas, tipos y llaves está en [fase2/docs/diccionario-datos.md](../fase2/docs/diccionario-datos.md).

## 2. Comando

```bash
python -m fase2.pipeline --config ruta/a/config.yaml [--run-id run-20261223-001] [--solo limpieza,abandono]
```

| Opción | Uso |
| --- | --- |
| `--config` | Obligatoria. Archivo YAML con la forma de [config.ejemplo.yaml](../fase2/docs/config.ejemplo.yaml). |
| `--run-id` | Opcional. Si se omite, el runner genera `run-AAAAMMDD-NNN` con el siguiente número libre en `salida.directorio`. |
| `--solo` | Opcional. Ejecuta un subconjunto de etapas para desarrollo. **Una corrida parcial nunca publica paquete.** |

Al arrancar, el runner valida antes de ejecutar cualquier etapa:

1. Que la configuración tenga todos los campos obligatorios y tipos correctos.
2. Que existan las rutas de entrada y que el directorio de salida se pueda escribir.
3. Si alguna etapa usa PostgreSQL, que la variable indicada en `origen.postgres.url_env` exista y que la conexión permita leer las tablas declaradas. **La cadena de conexión nunca se escribe en el repositorio, en los logs ni en `run.json`.**

### Códigos de salida

| Código | Significado |
| --- | --- |
| `0` | Corrida completa y paquete publicado. |
| `2` | Configuración inválida (campo faltante, tipo incorrecto, ruta inexistente). |
| `3` | Fuente de datos inaccesible (PostgreSQL o carpeta de CSV). |
| `4` | Una etapa terminó con error. `run.json` indica cuál. |
| `5` | Una etapa terminó, pero falta una salida obligatoria o no pasa la validación del paquete. |

## 3. Configuración

La configuración cambia la instancia, la carpeta de práctica, el directorio de salida, la fecha de corte, los modelos y los mínimos **sin editar código**. Los parámetros de cada módulo viajan en `etapas.<nombre>.parametros` y el runner los entrega sin interpretarlos; cada dueño documenta los suyos.

`fecha_corte` es el domingo de la última semana completa, como define [diseno-quiebres-y-pronostico.md](../docs/fase-2/diseno-quiebres-y-pronostico.md). Campos obligatorios: `version`, `origen.postgres.url_env`, `origen.practica.directorio`, `salida.directorio`, `fecha_corte`, `zona_horaria` y `etapas`. Cada etapa declara `modo`, `depende_de` y `salidas_obligatorias`; una etapa real agrega `comando` y, si lee la base, `usa_postgres: true`; una simulada agrega `fixture_dir`. `timeout_s` es opcional. `origen.postgres.tablas` (opcional) lista las tablas que se comprueban y cuentan al arrancar; sin ella se verifica que el esquema tenga tablas legibles. Los nombres `paquete`, `logs` y `empaquetar` están reservados. `es_fixture` del manifiesto es `true` si **cualquier** etapa fue simulada, y una etapa real debe escribir el mismo valor en su `metrics.json`. Ejemplo completo con datos ficticios: [fase2/docs/config.ejemplo.yaml](../fase2/docs/config.ejemplo.yaml).

## 4. Carpeta por corrida

Cada corrida escribe en una carpeta nueva. Nunca reutiliza ni sobrescribe la carpeta de otra corrida.

```text
<salida.directorio>/<run_id>/
├── run.json                 # Estado, etapas, origen sin secretos, fecha de corte y archivos producidos
├── config.efectiva.yaml     # Configuración usada, sin secretos
├── logs/<etapa>.log
├── limpieza/
│   ├── datos/<tabla>.csv    # Tablas limpias con los encabezados del diccionario
│   ├── cuarentena/<tabla>.csv
│   ├── reporte_calidad.json
│   └── reporte_calidad.md
├── pronostico/              # David (#23, #33): rutas finales las publica su dueño
├── compras/                 # Gahel (#32): un CSV por proveedor
├── reglas/                  # Gahel (#18): reglas.json y metrics.json
├── abandono/                # Diego (#19): model.onnx y metrics.json
└── paquete/                 # Solo existe si la corrida terminó y validó
    └── models/
        ├── manifest.json
        ├── abandono/{model.onnx, metrics.json}
        └── reglas/{reglas.json, metrics.json}
```

`paquete/models/` tiene la estructura exacta que Marketing lee desde `MARKETING_MODELS_DIR` ([marketing.md §4.2](marketing.md)). Diego copia esa carpeta en #20 y conserva la versión activa mientras valida la nueva.

### `run.json`

| Campo | Tipo | Descripción |
| --- | --- | --- |
| `run_id` | texto | Identificador común de la corrida. |
| `estado` | texto | `en_curso`, `completada` o `fallida`. |
| `etapa_fallida` | texto o nulo | Primera etapa que falló. |
| `fecha_corte`, `zona_horaria` | texto | Tomados de la configuración. |
| `inicio`, `fin`, `duracion_s` | texto / número | Tiempos de la corrida. |
| `origen` | objeto | `postgres` (`host`, `base`, `leido_en` y `tablas` con filas leídas; sin usuario ni contraseña) y `practica` (archivos con SHA-256 y filas). |
| `etapas[]` | lista | `nombre`, `modo` (`real` o `simulada`), `estado`, `codigo_salida`, `duracion_s` y `archivos` producidos. |
| `paquete` | texto o nulo | Ruta relativa a `paquete/models` si la corrida se publicó. |

Ejemplo: [fase2/docs/muestras/run.ejemplo.json](../fase2/docs/muestras/run.ejemplo.json).

### `manifest.json`

Lo escribe el runner al publicar el paquete. Marketing comprueba que `run_id` y `fecha_corte` coincidan con los de ambos `metrics.json`.

| Campo | Descripción |
| --- | --- |
| `schema_version` | Versión del formato del manifiesto (`1.0`). |
| `run_id`, `fecha_corte`, `es_fixture` | Iguales en el manifiesto y en ambos `metrics.json`. `es_fixture` es `false` en una corrida real. |
| `generado_en` | Fecha y hora de publicación con zona. |
| `artefactos.abandono` | `modelo`, `metrics`, `modelo_version` y SHA-256 de cada archivo. |
| `artefactos.reglas` | `reglas`, `metrics`, `reglas_version` y SHA-256 de cada archivo. |

Ejemplo: [fase2/docs/muestras/manifest.ejemplo.json](../fase2/docs/muestras/manifest.ejemplo.json).

**Compatibilidad con el cargador de Marketing (#10, `servers/marketing/src/artifacts.ts`).** El cargador lee `run_id` y `fecha_corte` en la raíz del manifiesto. Además, acepta rutas opcionales en `abandono.{model_path, metrics_path}` y `reglas.{rules_path, metrics_path}`. Si no las encuentra, usa `abandono/model.onnx`, `abandono/metrics.json`, `reglas/reglas.json` y `reglas/metrics.json`. El runner publica siempre esas mismas rutas fijas, así que no escribe las claves opcionales; `artefactos.*` es informativo, con versiones y huellas. La versión del modelo se lee de `metrics.json`: el runner acepta `modelo_version` o `version_modelo`, y Marketing usa `version_modelo`. Lo verifica `tests/test_pipeline_integracion.py`.

## 5. Etapas e interfaz común

| Orden | Etapa | Dueño | Depende de | Salidas obligatorias |
| ---: | --- | --- | --- | --- |
| 1 | `limpieza` | Bruce (#22) | — | `datos/<tabla>.csv` de las cinco tablas, `reporte_calidad.json` |
| 2 | `pronostico` | David (#23, SARIMA en #33) | `limpieza` | CSV de compras con el contrato de [diseno-quiebres-y-pronostico.md](../docs/fase-2/diseno-quiebres-y-pronostico.md) |
| 3 | `compras` | Gahel (#32) | `pronostico` | Al menos un CSV por proveedor (`*.csv`) y reporte de filas sin correspondencia |
| 4 | `reglas` | Gahel (#18) | `limpieza` | `reglas.json`, `metrics.json` |
| 5 | `abandono` | Diego (#19) | `limpieza` | `model.onnx`, `metrics.json` |
| 6 | `empaquetar` | Bruce (#22) | todas | `paquete/models/manifest.json` |

**Compras toma el pronóstico.** La etapa `compras` lee la salida de `pronostico`; por eso el runner ejecuta `pronostico` antes. SARIMA forma parte de la comparación de David dentro de su etapa.

Cada etapa real es un comando que el runner invoca así:

```bash
<comando de la etapa> --config <run_dir>/config.efectiva.yaml --run-dir <run_dir> --salida <run_dir>/<etapa>
```

El runner exporta `ROBOTIN_RUN_ID`, `ROBOTIN_FECHA_CORTE` y `ROBOTIN_ZONA_HORARIA`. La etapa lee sus parámetros en `etapas.<nombre>.parametros` y las salidas de etapas anteriores dentro de `<run_dir>`. Termina con `0` si todo salió bien y con otro código si falló.

`salidas_obligatorias` admite patrones (`*.csv`): el patrón exige al menos un archivo que coincida.

**Etapas simuladas.** Con `modo: simulada`, el runner copia a `<run_dir>/<etapa>` los archivos de `fixture_dir`. Para cambiar el mock por el módulo real basta con cambiar `modo` y `comando` de esa etapa en la configuración, **sin editar las demás**. Así cada dueño prueba su módulo localmente con el mismo contrato.

**Fallo visible.** Si una etapa termina con error o falta una de sus `salidas_obligatorias`, el runner detiene las etapas que dependen de ella, marca `run.json` como `fallida` con `etapa_fallida`, sale con código `4` o `5` y **no crea `paquete/`**. Una carpeta fallida nunca se publica como paquete válido.

## 6. Muestras para los compañeros

Con datos ficticios y tipos correctos en [fase2/docs/muestras/](../fase2/docs/muestras/):

| Archivo | Para qué sirve |
| --- | --- |
| `limpia/*.csv` | Las cinco tablas limpias, con los encabezados del diccionario. Gahel, Diego y David pueden probar sus módulos con ellas. |
| `reporte_calidad.ejemplo.json` | Forma del reporte antes y después por tabla y por regla. |
| `run.ejemplo.json` | Forma de `run.json` de una corrida completa con etapas simuladas. |
| `manifest.ejemplo.json` | Forma del manifiesto que consume Marketing. |
| `casos-limpieza.csv` | Una entrada y su resultado esperado por regla de calidad. |

[`tests/test_pipeline_contract.py`](../tests/test_pipeline_contract.py) comprueba que las muestras son coherentes con el diccionario y con este contrato.

## 7. Pendientes con otros integrantes

| Tema | Con quién |
| --- | --- |
| Rutas finales y comando de `pronostico` (propuesta `python -m fase2.pronostico --config`) | David |
| Comandos de `reglas` y `compras`; formato del CSV por proveedor | Gahel |
| Comando de `abandono` y confirmación de que `metrics.json` lleva `run_id` y `fecha_corte` del runner | Diego |
| Si los CSV limpios del auxiliar complementan PostgreSQL o solo se usan en limpieza | Auxiliar, vía David |
