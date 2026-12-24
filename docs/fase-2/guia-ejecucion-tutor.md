# Fase 2 · Ejecutar con la base del tutor

## Ejecución automática

Después de que el script del tutor se haya aplicado a las tablas existentes, abre **Git Bash** en la raíz del repositorio y ejecuta

```bash
bash scripts/reproducir_fase2.sh
```

El lanzador solicita la conexión de lectura si `FASE2_DATABASE_URL` no está definida, detecta el rango de ventas, elige el último domingo completo disponible y ejecuta las cinco etapas. Al terminar abre un panel local con reportes, gráficas, métricas, compras y enlaces a los archivos de la corrida en `salidas/fase2/`. La fecha detectada describe los registros observados y no certifica que el historial esté completo.

Si ya tienes la variable de conexión definida, la reutiliza. Para elegir una fecha o generar el panel sin abrir el navegador

```bash
bash scripts/reproducir_fase2.sh --fecha-corte 2026-11-29
bash scripts/reproducir_fase2.sh --sin-abrir
```

La fecha solicitada debe estar dentro del historial disponible. El contrato de pronóstico trabaja con domingos completos. Si se solicita el 24 de diciembre de 2026, el corte semanal efectivo es el domingo 20 de diciembre. El lanzador informa ambas fechas.

## Demostración aislada al 24 de diciembre

Con Docker Desktop activo y la imagen local `postgres:16`, ejecuta desde la raíz

```powershell
python scripts/probar_corte_diciembre.py
```

Usa el Python del entorno de Fase 2. El script crea un PostgreSQL temporal, carga el ejemplo y agrega ventas e inventario ficticios de diciembre. Ejecuta la Fase 2 con fecha solicitada `2026-12-24`, abre el panel y detiene su contenedor. El paquete queda marcado como prueba y no debe activarse en Marketing. Esta demostración no modifica la base del equipo.

Usa el Python del entorno del proyecto. Puedes activar `.venv` antes de ejecutar, o definir `ROBOTIN_PYTHON` con la ruta al intérprete que tiene instalados `requirements-abandono.txt`. El lanzador lee la base en modo de solo lectura y genera una corrida nueva en cada ejecución. La carga del SQL corresponde a una cuenta autorizada para escribir y se realiza una sola vez según las instrucciones del tutor.

## Preparación en PowerShell

Trabaja desde la raíz del repositorio. Se recomienda Python 3.12, como en CI.

```powershell
Set-Location -LiteralPath 'C:\Users\Vela\Desktop\IA1\[IA1]Proyecto2_GRUPO1_VACDIC2026'
py -3.12 -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-abandono.txt
```

Si ya tienes el entorno del proyecto, actívalo en lugar de crear otro. Para abrir los notebooks también puedes instalar `python -m pip install -r requirements-notebooks.txt` y ejecutar `python -m jupyter lab`.

## Cargar los datos

Pide al tutor el destino autorizado, la fecha de corte y si el script se ejecuta sobre una base ya creada. Si entrega un script que agrega productos, ejecútalo una sola vez sobre una copia de evaluación con una cuenta autorizada para escribir. Conserva una copia de respaldo y revisa el script antes de aplicarlo. Si el tutor ya lo cargó, omite este paso.

Con `psql` instalado, sustituye los valores de ejemplo por los del destino autorizado. La contraseña de escritura la solicita PostgreSQL cuando corresponda.

```powershell
$hostTutor = 'HOST_AUTORIZADO'
$puerto = 5433
$base = 'farmacia'
$usuarioCarga = 'USUARIO_CON_ESCRITURA'
$script = 'C:\ruta\script-tutor.sql'
psql -X -v ON_ERROR_STOP=1 -h $hostTutor -p $puerto -U $usuarioCarga -d $base -f $script
```

No ejecutes la carga con `robotin_gerente`, que es de solo lectura. Si el script crea un esquema nuevo, el administrador debe instalar las vistas y permisos de `db/roles.sql` sobre esa base según el paquete del tutor. Un producto nuevo sin ventas asociadas no genera por sí solo nuevos patrones de compra.

## Configurar y ejecutar

Solicita la contraseña de PostgreSQL del rol `robotin_gerente` y el host, puerto y nombre de la base. La contraseña del login de Robotín es distinta. Usa una conexión de solo lectura y no guardes la URL en Git.

```powershell
$hostTutor = 'HOST_AUTORIZADO'
$puerto = 5433
$base = 'farmacia'
$clave = Read-Host 'Clave PostgreSQL de robotin_gerente' -MaskInput
$claveUrl = [uri]::EscapeDataString($clave)
$env:FASE2_DATABASE_URL = "postgresql://robotin_gerente:${claveUrl}@${hostTutor}:${puerto}/${base}"
Remove-Variable clave, claveUrl
$env:PYTHONIOENCODING = 'utf-8'
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --validar
$id = 'tutor-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id $id
$run = Join-Path (Get-Location) "salidas\fase2\$id"
Get-Content (Join-Path $run 'run.json')
Invoke-Item (Join-Path $run 'pronostico\reporte-quiebres-pronostico.html')
Invoke-Item (Join-Path $run 'reglas\reporte\reglas_reporte.html')
Invoke-Item (Join-Path $run 'abandono\reporte\abandono_reporte.html')
```

El YAML integrado tiene el corte y la cobertura de la muestra. Si cambia el periodo, copia el YAML a un archivo local y ajusta `fecha_corte` y `origen.cobertura.inicio/fin` a las fechas verificadas. Pasa ese archivo a ambos comandos con `--config`. Mantén en `false` las garantías de ventas completas e inventario verificado hasta confirmarlas con el tutor. Puedes cambiar `etapas.pronostico.parametros.modelo_elegido`, `etapas.abandono.parametros.clasificador` y `etapas.abandono.parametros.umbral` en la copia local.

Las opciones son `ventas_completas` e `inventario_disponibilidad_verificada`. Si no se verifican, el pipeline evita inferir semanas de venta cero y deja vacías las cantidades de compra que dependen de existencias no confirmadas. Para calcularlas hacen falta inventario válido al corte y errores históricos suficientes para el stock de seguridad. Revisa `pronostico/compras_estado.csv` para ver cada motivo. Pide al tutor la cobertura de ventas y el significado y vigencia de las fotos de inventario antes de habilitar esas garantías.

En cada corrida, revisa `run.json`, `logs/`, los reportes de `limpieza/`, `pronostico/`, `reglas/` y `abandono/`, el CSV de compras y `paquete/models/`. El paquete se genera para esa corrida. Su activación en Marketing requiere el procedimiento de despliegue del equipo.

Al terminar, elimina la conexión de la sesión con `Remove-Item Env:FASE2_DATABASE_URL`. Si falla una etapa, revisa su archivo en `logs/` y los permisos de las vistas antes de repetir con un identificador nuevo.

## Lectura de reglas

En `reglas/metrics.json`, `evaluacion_top_5` compara reglas y más vendidos sobre las mismas consultas de las últimas semanas hasta el corte. `protocolo_evaluacion` indica las fechas y el diagnóstico interno de mínimos. El reporte muestra soporte, confianza, lift, cobertura, propuestas con margen disponible y una asociación destacada. Las reglas publicadas se reajustan con todo el historial hasta el corte. Una asociación no demuestra causalidad.
