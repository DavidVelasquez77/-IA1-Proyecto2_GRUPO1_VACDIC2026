# CI inicial de Robotín

Este documento conserva el diseño inicial. La ejecución actual está descrita en [Integración continua](ci.md).

El workflow [contracts.yml](../.github/workflows/contracts.yml) corre en cada pull request cuyo destino es `main`. Este primer job configura Python 3.12 e instala PyYAML para leer YAML real.

## Comprobaciones incluidas

1. `python scripts/validate_contracts.py` exige los cinco endpoints MCP acordados, transporte Streamable HTTP, ruta `/mcp` y puertos 8001–8005; compara cada asignación de tools, resources y prompts con la matriz de permisos de PR2; y exige que las cuatro acciones de escritura estén identificadas con confirmación requerida.
2. Valida fixtures ficticios de éxito para cada tarjeta, permiso denegado, tarjeta caída y escritura pendiente que no fue invocada.
3. `python -m unittest discover -s tests -v` comprueba la configuración válida y prueba dos rechazos: un endpoint omitido y el permiso indebido de `citas.agendar_cita` para el gerente.

La validación local y la ejecución en GitHub Actions se registran por separado. Consulta la pestaña de comprobaciones del PR para ver el resultado de la ejecución remota. La protección de `main` ya está configurada según el acuerdo del grupo; después de que aparezca este check en un PR, David coordina declararlo requerido y verifica ese estado en GitHub.

## Pruebas que se añadirán en issues de servidores

- Gahel: pruebas en Python/Prolog para reglas clínicas, rangos, contraindicaciones y referencias; pruebas Go/RAG para ausencia de coincidencia, citas de fuente, precios exactos y reindexación.
- Diego: pruebas TypeScript de segmentación, modelos ONNX y reglas JSON; pruebas Go/PostgreSQL de SELECT de solo lectura, tiempo/límite y permisos reales por vista/rol.
- Bruce: pruebas Python/PostgreSQL de horarios, propiedad, RLS, cancelación, asistencia, doble reserva y reversión cuando falla Calendar.
- David: pruebas del cliente Robotín para roles, token vencido/alterado, origen, confirmación/cancelación de escrituras, timeout por tarjeta y trazas sin secretos.
- Integración: las pruebas de MCP Inspector y las pruebas de los cinco servicios reales se incorporarán al issue #13 cuando los servidores estén listos. El issue #4 no simula la ejecución de GitHub ni afirma que ya exista un check obligatorio.

## Ejecución local

Desde la raíz del repositorio, preparar la dependencia una vez (comandos para el Python Launcher de Windows):

```powershell
py -3.14 -m pip install -r requirements-ci.txt
```

Ejecutar las mismas comprobaciones principales del workflow:

```powershell
py -3.14 scripts/validate_contracts.py
py -3.14 -m unittest discover -s tests -v
```
