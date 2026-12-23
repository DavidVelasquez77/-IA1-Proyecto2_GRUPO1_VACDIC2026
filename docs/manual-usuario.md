# Manual de usuario de Robotín

Proyecto 2 · Grupo 1

Este manual explica cómo usar Robotín según el rol de la cuenta y cómo repetir los flujos de operación: agenda, reindexación del catálogo, activación de modelos y ejecución del pipeline contra otra base. Todos los ejemplos usan las cuentas y los datos ficticios del paquete del curso. Ninguna captura muestra contraseñas, tokens, correos reales ni IDs de calendario.

| Sección | Aporte |
| --- | --- |
| Abrir Robotín, inicio de sesión, chat, recursos y prompts | David (PC4 · Robotín) |
| Citas y pipeline | Bruce (PC3 · Citas, calidad de datos y pipeline) |
| Medicina, Soporte y reglas de asociación | Gahel (PC1) |
| Base de datos, roles y Marketing | Diego (PC2) |

## Índice

1. [Abrir Robotín](#1-abrir-robotín)
2. [Iniciar sesión](#2-iniciar-sesión)
3. [Qué puede hacer cada rol](#3-qué-puede-hacer-cada-rol)
4. [Usar el chat, los recursos y los prompts](#4-usar-el-chat-los-recursos-y-los-prompts)
5. [Citas](#5-citas)
6. [Medicina](#6-medicina)
7. [Soporte y reindexación del catálogo](#7-soporte-y-reindexación-del-catálogo)
8. [Marketing](#8-marketing)
9. [Base de datos](#9-base-de-datos)
10. [Ejecutar el pipeline con una base nueva](#10-ejecutar-el-pipeline-con-una-base-nueva)
11. [Cerrar sesión](#11-cerrar-sesión)
12. [Evidencias y QA](#12-evidencias-y-qa)
13. [Verificación de este manual](#13-verificación-de-este-manual)

## 1. Abrir Robotín

El equipo responsable debe tener Farmacia, Citas y las cinco tarjetas disponibles en la red privada. En PC4 se configura el archivo de entorno privado siguiendo la [guía de red](arquitectura-distribuida.md). Las contraseñas de las cuentas de prueba se comparten por un canal privado.

Con Docker Desktop iniciado, desde la raíz del repositorio en PowerShell se puede levantar Robotín con la configuración real ya preparada.

```powershell
$envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d --build --no-deps robotin
```

Abra [http://localhost:8501](http://localhost:8501). Si no abre, revise que Docker esté activo y consulte la guía de red. Para detener Robotín conserve los volúmenes de memoria y auditoría.

```powershell
docker compose --env-file $envFile -f robotin/compose.pc4.yml stop robotin
```

## 2. Iniciar sesión

Escriba el usuario y contraseña de prueba y pulse **Iniciar sesión**. Las cuentas ficticias de referencia son cliente15, farm.zona1 y gerente. Use la contraseña vigente del paquete de Farmacia. El panel lateral muestra el estado de cada tarjeta. Puede pulsar **Actualizar estado** después de que un compañero vuelva a levantar su servicio.

![Pantalla de inicio de sesión](evidencias/robotin-ui/01-login.png)

* Al entrar, Robotín muestra el rol de la cuenta: **cliente**, **farmacéutico** o **gerente**. El rol define qué tarjetas y acciones aparecen.
* La sesión renueva su acceso de forma automática. Si vence o se cierra, Robotín vuelve a pedir el inicio de sesión.
* Robotín nunca pide ni muestra tokens. Si una acción no está permitida para su rol, la respuesta lo indica y no se ejecuta nada.

## 3. Qué puede hacer cada rol

| Tarjeta | Cliente | Farmacéutico | Gerente |
| --- | --- | --- | --- |
| Citas | Ver servicios y horarios, agendar, consultar y cancelar **sus** citas | Lo mismo para clientes de **su sucursal**, ver la agenda y registrar asistencia | Solo lectura: servicios, política y agenda |
| Medicina | No disponible | Síntomas, recomendaciones, interacciones, existencias y alternativas | Igual que farmacéutico |
| Soporte | Productos, precios y políticas | Igual que cliente | Además, reindexar el catálogo |
| Marketing | Productos relacionados | Productos relacionados | Segmentos, riesgo de abandono, clientes en riesgo y campañas |
| Base de datos | Catálogo público | Consultas de su operación | Consultas de negocio de solo lectura |

La interfaz muestra las tarjetas y capacidades disponibles para la sesión. El cliente no puede consultar ventas ni citas de otra persona. Los ejemplos médicos son ejercicios académicos y requieren revisión profesional para cualquier uso real.

Antes de cualquier cambio (agendar, cancelar, registrar asistencia o reindexar), Robotín muestra la acción con sus datos en **Confirmación requerida** y espera a que pulse **Confirmar acción**. Si pulsa **Cancelar**, no se ejecuta nada.

| Rol | Qué escribir en el chat | Resultado esperado |
| --- | --- | --- |
| Cliente (cliente15) | «¿Qué horarios hay para toma de presión en la sucursal Zona 1 el lunes 28 de diciembre?» | Horarios libres de 10 minutos. |
| Farmacéutico (farm.zona1) | «Muéstrame la agenda de la sucursal 1 para el 28 de diciembre.» | Citas del día con número de cliente, servicio, hora y estado. |
| Gerente | «Agenda una toma de presión para mañana.» | Robotín responde que el gerente tiene acceso de solo lectura a Citas. |

![Panel de cliente](evidencias/robotin-ui/02-panel-cliente.png)

![Panel de farmacéutico](evidencias/robotin-ui/02-panel-farmaceutico.png)

![Panel de gerente](evidencias/robotin-ui/02-panel-gerente.png)

## 4. Usar el chat, los recursos y los prompts

Escriba una pregunta en **Chat** y envíela. Robotín elige la herramienta autorizada. Por ejemplo, como cliente puede pedir que liste los servicios de citas. Abra **Trazas de herramientas** para consultar la tarjeta, la operación, el resultado y el tiempo.

En **Recursos y plantillas MCP** seleccione un recurso permitido. Para una plantilla complete los campos y pulse **Consultar plantilla**. En **Prompts MCP** seleccione un prompt, complete los argumentos requeridos y pulse **Cargar prompt como contexto**. El contenido se usa en el siguiente turno del chat.

![Panel de recursos](evidencias/robotin-ui/03-recursos-prompts.png)

![Formulario de prompts](evidencias/robotin-ui/04-prompts.png)

Si el modelo excede el tiempo de espera configurado, Robotín informa el fallo y permite volver a intentar. El límite se ajusta con ROBOTIN_TURN_TIMEOUT_SECONDS. Si una tarjeta está caída, revise su estado en la barra lateral. Las demás tarjetas pueden seguir disponibles. Ante un error de una escritura con resultado incierto, compruebe el estado en el servidor antes de repetirla.

## 5. Citas

Citas reserva servicios de la farmacia en una sucursal y los refleja en el calendario de esa sucursal. Con el paquete oficial hay cuatro servicios:

| Servicio | Duración | Cancelación | Sucursales |
| --- | --- | --- | --- |
| Vacunación | 20 min | hasta 2 h antes | Zona 1 y Quetzaltenango |
| Toma de presión | 10 min | hasta 1 h antes | Zona 1, Zona 10, Quetzaltenango y Escuintla |
| Prueba de glucosa | 15 min | hasta 1 h antes | las cuatro |
| Asesoría farmacéutica | 30 min | hasta 4 h antes | las cuatro |

Se atiende de lunes a viernes de 8:00 a 17:00 y los sábados de 9:00 a 13:00, en hora de Guatemala. Se puede reservar hasta 60 días adelante.

### 5.1 Consultar servicios y horarios

1. Pregunte qué servicios hay: Robotín muestra cada servicio con su duración, su plazo de cancelación y las sucursales que lo atienden.
2. Pida los horarios de un servicio en una sucursal y fecha. Robotín solo ofrece espacios donde cabe el servicio completo, ya descontadas las citas existentes y los bloques ocupados del calendario.
3. Si ese día no se atiende, la respuesta dice que no hay horario; si ya no quedan espacios, que no hay cupo.

### 5.2 Agendar una cita

1. Indique servicio, sucursal, fecha y hora. Ejemplo: «Agéndame toma de presión en la sucursal Zona 1 el 28 de diciembre a las 10:00».
2. Revise los datos en **Confirmación requerida** y pulse **Confirmar acción**.
3. Si la cita queda reservada, la respuesta trae su **número de cita** (`cita_id`), la sucursal y la hora de inicio y fin. Ese número identifica la cita al consultarla o cancelarla.
4. El farmacéutico agenda para un cliente de su sucursal y debe indicar el número de cliente. El cliente siempre agenda a su propio nombre, aunque mencione otro número.
5. Dos citas no pueden cruzarse en la misma sucursal: si el horario ya está tomado, Robotín lo indica y no reserva. Otra sucursal a la misma hora, o una cita que empieza justo cuando termina otra, sí se admite.

**Invitación y recordatorio.** Cuando el servidor tiene las invitaciones activas, después de reservar se envía una invitación de calendario al correo registrado del cliente, con un recordatorio antes de la cita. Si el cliente no tiene un correo válido o el envío falla, la cita igual queda reservada y Robotín lo avisa.

![Invitación recibida por el cliente](../servers/citas/evidencias/13-citas-invitacion.jpg)

### 5.3 Consultar y cancelar

1. El cliente pregunta «¿Qué citas tengo?» y ve sus citas futuras confirmadas.
2. Para cancelar, indique el número de cita y confirme. La cita pasa a **cancelada**, el horario se libera y el evento se elimina del calendario. Si había invitación, el cliente recibe el aviso de cancelación.
3. Pasado el plazo del servicio ya no se puede cancelar. Una cita ya cancelada tampoco se puede cancelar de nuevo.

![Aviso de cancelación](../servers/citas/evidencias/12-citas-cancelada.jpg)

### 5.4 Registrar asistencia (farmacéutico)

Cuando la cita ya comenzó, el farmacéutico de esa sucursal indica si el cliente asistió. La cita pasa a **atendida** o **no asistió**.

### 5.5 Mensajes que puede ver

| Situación | Mensaje |
| --- | --- |
| El horario ya está ocupado | «El horario solicitado ya no está disponible en esa sucursal.» |
| La sucursal no atiende a esa hora | «La sucursal no atiende ese servicio en el horario solicitado.» |
| Venció el plazo para cancelar | «El servicio permite cancelar hasta N horas antes del inicio.» |
| La cita ya estaba cancelada | «Solo se pueden cancelar citas confirmadas.» |
| La cita no es suya o no existe | «No existe una cita con ese identificador en su alcance.» |
| Farmacéutico de otra sucursal | «Solo puede operar citas de su sucursal.» |
| Gerente intenta un cambio | «El rol gerente tiene acceso de solo lectura a Citas.» |
| El calendario no responde | «No se pudo consultar el calendario. Intente de nuevo.» |
| Reserva sin invitación | «La cita quedó reservada, pero el cliente no tiene un correo válido registrado; no se envió invitación.» |

La operación técnica de Citas (despliegue, OAuth, calendarios y MCP Inspector) está en [`servers/citas/README.md`](../servers/citas/README.md).

## 6. Medicina

Medicina atiende al farmacéutico y al gerente. Combina reglas clínicas en Prolog con las existencias reales de Farmacia; el cliente no tiene acceso. Las respuestas son orientativas y académicas: no reemplazan la evaluación de un profesional.

| Herramienta | Qué escribir en el chat (farmacéutico) | Qué devuelve |
| --- | --- | --- |
| `diagnosticar` | «Paciente de 30 años, 70 kg, con fiebre, congestión nasal y dolor de garganta. ¿Qué podría tener?» | Diagnósticos compatibles, criterios cumplidos y signos de alarma que requieren derivación. |
| `recomendar_medicamento` | «¿Qué le recomiendas para ese diagnóstico? Es alérgico a la penicilina.» | Opciones seguras y las descartadas por alergia, edad, embarazo o interacción. |
| `verificar_interacciones` | «¿Puede tomar ibuprofeno junto con su tratamiento actual?» | Interacciones conocidas y su gravedad. |
| `revisar_existencias` | «¿Hay Antigripal en la sucursal Zona 1?» | Existencias vigentes por sucursal. |
| `sugerir_alternativa` | «No hay existencias, ¿qué alternativa hay?» | Otro producto equivalente con existencias. |

![Medicina en MCP Inspector](evidencias/inspector/medicina.png)

La guía técnica, la cobertura farmacológica y las fuentes clínicas están en [`servers/medicina/README.md`](../servers/medicina/README.md).

## 7. Soporte y reindexación del catálogo

Soporte responde con el catálogo y las políticas publicadas de la farmacia, y cita el archivo y la fila o sección de donde sale cada dato. Si no encuentra información suficiente, lo dice en lugar de inventar.

| Rol | Qué escribir en el chat | Qué devuelve |
| --- | --- | --- |
| Cualquiera | «¿Cuánto cuesta el Antigripal?» | Precio del catálogo con su fuente. |
| Cualquiera | «¿Cuál es la política de devoluciones?» | La política citando el archivo Markdown y la sección. |
| Cualquiera | «¿Tienen algo para la tos?» | Productos del catálogo que coinciden, con su fila. |
| Gerente | «Reindexa el catálogo.» | Pide confirmación y reconstruye el índice desde la carpeta autorizada. |

**Reindexar desde el chat (gerente).**

1. Escriba «Reindexa el catálogo». Si el catálogo nuevo está en otra subcarpeta autorizada, indíquela: «Reindexa el catálogo de la carpeta alternativo».
2. Revise la ruta en **Confirmación requerida** y pulse **Confirmar acción**.
3. Vuelva a preguntar por un producto del catálogo nuevo para comprobar el cambio.

Cliente y farmacéutico reciben un rechazo si lo intentan. La reindexación construye el índice nuevo aparte y solo reemplaza el vigente si termina sin errores; si algo falla, el anterior queda intacto.

**Reindexar desde la terminal (operador de PC1).** Con la imagen de Soporte construida:

```bash
docker run --rm robotin-soporte \
  soporte-reindexar -docs-dir /app/testdata -allowed-root /app/testdata -index-dir /tmp/idx -embedder local-hash -ruta alternativo
```

![Soporte en MCP Inspector](evidencias/inspector/soporte.png)

El despliegue con Ollama, las rutas permitidas y las pruebas de preguntas trampa están en [`servers/soporte/README.md`](../servers/soporte/README.md).

## 8. Marketing

Marketing usa el modelo de abandono y las reglas de asociación que publica el pipeline (sección 10). Cliente y farmacéutico solo pueden pedir productos relacionados; el resto es exclusivo del gerente.

| Rol | Qué escribir en el chat | Qué debe mostrar la respuesta |
| --- | --- | --- |
| Gerente | «¿Cuál es el riesgo de abandono del cliente 23?» | Probabilidad 0.99 sobre un umbral de 0.55, en riesgo, con factores explicados sin jerga (por ejemplo, «lleva 265 días sin comprar»). |
| Gerente | «¿Qué clientes están en mayor riesgo?» | Los clientes ordenados por probabilidad, con la versión del modelo. |
| Gerente | «Propón una campaña para el segmento de clientes en riesgo.» | Propuesta con productos y margen según las reglas. |
| Cliente o farmacéutico | «¿Qué productos se compran junto con Antigripal?» | Hasta 5 productos relacionados (por ejemplo, pañuelos desechables y jarabe para la tos), sin productos con receta para el cliente. |
| Cliente | «¿Qué clientes están en riesgo?» | Robotín responde que su rol no tiene acceso a esa consulta. |

Cada respuesta indica qué versión del modelo se usó. Con el paquete real activo debe mostrar `version_modelo: "abandono-v1.0.0-20261129"` (o `reglas_version: "reglas-v1.0.0"`), `run_id: "pc2-final-002"`, `fecha_corte: "2026-11-29"` y `es_fixture: false`.

**Cambiar el paquete de modelos (operador de PC2).** Se hace sin tocar código y sin reiniciar las demás tarjetas:

```bash
cd servers/marketing && npm run build
npm run validate-package -- ../../fase2/docs/evidencias/corrida-pc2/paquete/models   # valida antes de activar
cd ../.. && bash servers/marketing/scripts/activar-paquete.sh --paquete fase2/docs/evidencias/corrida-pc2/paquete/models --restart
curl -s http://<host-pc2>:8003/healthz      # manifest_run_id, manifest_fecha_corte y sha256_verified: true
bash servers/marketing/scripts/activar-paquete.sh --rollback --restart   # vuelve a la versión anterior si hace falta
```

Después de activar, repita una consulta de la tabla: el `run_id` y la `fecha_corte` deben coincidir con los del pipeline.

![Marketing en MCP Inspector](evidencias/inspector/marketing.png)

La evidencia real de la activación, la paridad entre Python y Marketing y la reversión está en [`servers/marketing/evidencias/`](../servers/marketing/evidencias/); la guía técnica, en [`servers/marketing/README.md`](../servers/marketing/README.md).

## 9. Base de datos

Base de datos responde preguntas de negocio con una sola consulta `SELECT` de solo lectura, sobre las vistas que permite el rol de la cuenta. Nunca escribe en Farmacia.

| Rol | Ejemplo | Alcance |
| --- | --- | --- |
| Cliente | «¿Qué productos de venta libre hay y a qué precio?» | Catálogo público. |
| Farmacéutico | «¿Qué existencias tiene mi sucursal de Antigripal?» | Inventario y catálogo farmacéutico. |
| Gerente | «¿Cuáles fueron las ventas por sucursal en noviembre?» | Vistas de negocio, incluido el costo de los productos. |

Si una pregunta pide datos fuera de las vistas del rol, la consulta se rechaza. Las cuentas y contraseñas de la aplicación nunca son consultables.

![Base de datos en MCP Inspector](evidencias/inspector/base-datos.png)

La matriz de permisos y la carga de una segunda instancia están en [`docs/qa/matriz-permisos-y-qa.md`](qa/matriz-permisos-y-qa.md) y [`docs/qa/farmacia-segunda-instancia.md`](qa/farmacia-segunda-instancia.md).

## 10. Ejecutar el pipeline con una base nueva

El pipeline limpia los datos y genera los artefactos de análisis fuera del chat. Lo usa quien opera el sistema, no el cliente. Para cambiar de base solo se cambia la configuración; no hace falta tocar código.

**Entradas.**

* La base PostgreSQL de Farmacia, indicada en la variable `FASE2_DATABASE_URL` con el usuario de solo lectura `robotin_gerente`. Nunca se escribe en un archivo.
* La carpeta con los CSV de práctica del paquete (`origen.practica.directorio`), para el reporte de calidad.

**Pasos.** Desde la raíz del repositorio:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-fase2.txt -r requirements-abandono.txt
export PATH="$PWD/.venv/bin:$PATH"
export FASE2_DATABASE_URL='postgresql://robotin_gerente:<clave>@<host>:<puerto>/farmacia'
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --validar          # solo revisa configuración y fuentes
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id corrida-001
```

**Cambiar a otra base o a otro corte.** Apunte `FASE2_DATABASE_URL` a la otra base. Para otro corte o para otros CSV, copie la configuración y cambie `fecha_corte` y `origen.practica.directorio`.

**Dónde quedan los resultados.** Cada corrida crea `salidas/fase2/<run_id>/`:

| Ruta | Contenido |
| --- | --- |
| `run.json` | Estado, etapas con su duración, etapa fallida si la hubo, corte y entradas usadas, sin contraseñas. |
| `logs/<etapa>.log` | Salida de cada etapa. |
| `limpieza/reporte_calidad.md` | Qué se conservó, corrigió, descartó o quedó en cuarentena, con su motivo. |
| `compras/` | Una orden CSV por proveedor y `sin_correspondencia.csv` con las series que no se pudieron calcular y por qué. |
| `paquete/models/` | `manifest.json`, `abandono/` y `reglas/` para Marketing, con `run_id`, corte y SHA-256. Solo existe si todo terminó bien. |
| `paquete/reportes/` | Reportes de calidad y de pronóstico e `indice.json` con sus huellas SHA-256. |

**Verificar la corrida.** El `run_id` de `run.json`, el de `paquete/models/manifest.json` y el de `paquete/reportes/indice.json` deben coincidir, y `es_fixture` debe ser `false`. Ese identificador, con el corte, es el que se entrega a Diego para activar los modelos en Marketing (sección 8).

**Si algo falla.** El código de salida indica qué pasó: `2` configuración inválida, `3` base o carpeta inaccesible, `4` falló una etapa y `5` falta una salida o no cumple su contrato. `run.json` nombra la etapa que falló y en ese caso no se publica paquete.

**Tiempos de referencia.** En un ambiente limpio (clon y venv nuevos, Farmacia recién cargada) la corrida completa terminó en 31.4 s: limpieza 1.6 s, pronóstico 22.5 s, compras 0.3 s, reglas 0.5 s y abandono 6.3 s. Contra la Farmacia de PC2 (`pc2-final-002`) tardó unos 35 s. Compras no genera órdenes mientras la configuración no dé por verificado el inventario (`inventario_disponibilidad_verificada: false`): cada serie queda en `sin_correspondencia.csv` con su motivo.

La guía técnica completa está en [`fase2/README.md`](../fase2/README.md).

## 11. Cerrar sesión

Pulse **Cerrar sesión** en la barra lateral. El historial de texto permitido puede recuperarse al volver a entrar con la misma identidad. Los contenidos de herramientas y recursos quedan excluidos de la memoria persistente según la política documentada en [Robotín](../robotin/README.md).

## 12. Evidencias y QA

| Tema | Evidencia |
| --- | --- |
| Interfaz de Robotín por rol | [`evidencias/robotin-ui/`](evidencias/robotin-ui/) |
| MCP Inspector de las cinco tarjetas | [`evidencias/fase1-inspector.md`](evidencias/fase1-inspector.md) y [`evidencias/inspector/`](evidencias/inspector/) |
| Evaluación del agente y preguntas trampa | [`evidencias/fase1-evaluacion.md`](evidencias/fase1-evaluacion.md) |
| Citas desde cero, aislamiento y pipeline limpio (#26) | [`qa/citas-y-pipeline-limpio.md`](qa/citas-y-pipeline-limpio.md) |
| Carga, roles y modelos (#25) | [`qa/farmacia-segunda-instancia.md`](qa/farmacia-segunda-instancia.md), [`qa/matriz-permisos-y-qa.md`](qa/matriz-permisos-y-qa.md) y [`qa/inspector-comandos.md`](qa/inspector-comandos.md) |
| Cambio de versión de modelos y tiempos | [`qa/cambio-versiones-y-tiempos.md`](qa/cambio-versiones-y-tiempos.md) |
| Invitaciones reales de Citas con OAuth | [`../servers/citas/evidencias/oauth-prueba-real.md`](../servers/citas/evidencias/oauth-prueba-real.md) |
| Corrida del pipeline entregada a Marketing | [`../fase2/docs/evidencias/corrida-pc2/`](../fase2/docs/evidencias/corrida-pc2/) |
| Activación real en Marketing | [`../servers/marketing/evidencias/`](../servers/marketing/evidencias/) |

Para la parte técnica (despliegue por PC, puertos y contratos) consulte el [manual técnico](manual-tecnico.md).

## 13. Verificación de este manual

Los flujos de Citas, MCP Inspector y pipeline se repitieron desde un entorno de prueba limpio el 23 de diciembre de 2026, siguiendo este manual y las guías que enlaza (#26):

* **Citas:** instancia nueva sin citas previas. Se repitieron la consulta de servicios y horarios, la reserva, los traslapes, la cancelación propia, el intento sobre una cita ajena y los rechazos por rol: 26 de 26 casos dieron lo que describe la sección 5.
* **Pipeline:** clon y venv nuevos y otra base, cambiando solo `FASE2_DATABASE_URL`. Código `0` en 31.4 s y artefactos iguales a los entregados a Marketing, salvo el `run_id`.

Correcciones hechas al seguirlo:

* Los ejemplos de Citas usaban nombres de prueba («Sucursal Demo Centro», toma de presión de 15 minutos). Se cambiaron por los del paquete oficial: sucursales Zona 1, Zona 10, Quetzaltenango y Escuintla, y toma de presión de 10 minutos con cancelación hasta 1 hora antes.
* Se agregó el mensaje que aparece al cancelar una cita ya cancelada y la regla de traslape (otra sucursal o una cita contigua sí se admiten).
* La sección del pipeline solo remitía a la guía técnica. Ahora incluye la instalación, la validación previa, el cambio de base, las salidas, los códigos de salida y los tiempos medidos.
* Marketing mostraba la versión de prueba del modelo (`abandono-v1.0.0-fixture`). Ahora muestra la versión real activa (`pc2-final-002`) y los pasos para cambiar o revertir el paquete.
