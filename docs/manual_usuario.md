# Manual de usuario de Robotín

Proyecto 2 · Laboratorio de IA 1 · Grupo 1

Este manual explica cómo usar Robotín según el rol de la cuenta. Todos los ejemplos usan datos ficticios. Las capturas están en [`docs/capturas/`](capturas/) y en cada paso se indica cuál corresponde. Las secciones marcadas como **pendiente** se completan con el aporte de su responsable.

## Índice

1. [Inicio de sesión y rol](#1-inicio-de-sesión-y-rol)
2. [Qué puede hacer cada rol](#2-qué-puede-hacer-cada-rol)
3. [Citas](#3-citas)
4. [Soporte y reindexación del catálogo](#4-soporte-y-reindexación-del-catálogo)
5. [Marketing](#5-marketing)
6. [Pipeline de análisis](#6-pipeline-de-análisis)
7. [Evidencias y capturas](#7-evidencias-y-capturas)

## 1. Inicio de sesión y rol

1. Abra Robotín en el navegador, en la dirección que publica PC4 (por ejemplo `http://<pc4>:8501`).
2. Escriba su usuario y su contraseña. Las cuentas de demostración y sus contraseñas están en el README del paquete de datos del curso; no se copian a este repositorio.
3. Al entrar, Robotín muestra el rol de la cuenta: **cliente**, **farmacéutico** o **gerente**. El rol define qué tarjetas y acciones aparecen.
4. La sesión renueva su acceso de forma automática. Si la sesión vence o se cierra, Robotín vuelve a pedir el inicio de sesión.

> Captura: `capturas/01-login.png` y `capturas/02-rol-visible.png` (pendiente: David).

Robotín nunca pide ni muestra tokens. Si una acción no está permitida para su rol, la respuesta lo indica y no se ejecuta nada.

## 2. Qué puede hacer cada rol

| Tarjeta | Cliente | Farmacéutico | Gerente |
| --- | --- | --- | --- |
| Citas | Ver servicios y horarios, agendar, consultar y cancelar **sus** citas | Lo mismo para clientes de **su sucursal**, ver la agenda y registrar asistencia | Solo lectura: servicios, política y agenda |
| Medicina | No disponible | Consultas de medicamentos y existencias | Igual que farmacéutico |
| Soporte | Preguntas frecuentes y documentos | Igual que cliente | Además, reindexar el catálogo |
| Marketing | Productos relacionados | Productos relacionados | Segmentos, abandono, reglas y reportes |
| Base de datos | Catálogo público | Consultas de su operación | Consultas de negocio de solo lectura |

Antes de cualquier cambio (agendar, cancelar, registrar asistencia o reindexar), Robotín muestra la acción con sus datos y espera su confirmación. Si responde que no, no se ejecuta nada.

### Ejemplos por rol

| Rol | Qué escribir en el chat | Resultado esperado |
| --- | --- | --- |
| Cliente (cliente 15) | «¿Qué horarios hay para toma de presión en Sucursal Demo Centro el 22 de diciembre?» | Lista de horarios libres de 15 minutos. |
| Farmacéutico (sucursal 1) | «Muéstrame la agenda de la sucursal 1 para el 22 de diciembre.» | Citas del día con cliente, servicio, hora y estado. |
| Gerente | «Agenda una cita de toma de presión para mañana.» | Robotín responde que el gerente tiene acceso de solo lectura a Citas. |

> Capturas por rol: `capturas/03-cliente.png`, `capturas/04-farmaceutico.png` y `capturas/05-gerente-denegado.png` (pendiente: David).

## 3. Citas

Citas reserva servicios de la farmacia (por ejemplo, *Toma de presión arterial*, 15 minutos, o *Consulta de nutrición*, 30 minutos) en una sucursal y los refleja en el calendario de esa sucursal.

### 3.1 Consultar servicios y horarios

1. Pregunte qué servicios hay: Robotín muestra cada servicio con su duración, su plazo de cancelación y las sucursales que lo atienden.
2. Pida los horarios de un servicio en una sucursal y fecha. Robotín solo ofrece espacios donde cabe el servicio completo, ya descontadas las citas existentes y los bloques ocupados del calendario.
3. Si ese día no se atiende, la respuesta dice que no hay horario; si ya no quedan espacios, que no hay cupo.

### 3.2 Agendar una cita

1. Indique servicio, sucursal, fecha y hora. Ejemplo: «Agéndame toma de presión en Sucursal Demo Centro el 22 de diciembre a las 9:00».
2. Robotín muestra la confirmación con esos datos. Responda **sí** para continuar.
3. Si la cita queda reservada, la respuesta trae su **número de cita** (`cita_id`), la sucursal y la hora de inicio y fin. Guarde ese número: identifica la cita al consultarla o cancelarla.
4. El farmacéutico agenda para un cliente de su sucursal y debe indicar el número de cliente. El cliente siempre agenda a su propio nombre, aunque mencione otro número.

**Invitación y recordatorio.** Cuando el servidor tiene las invitaciones activas, después de reservar se envía una invitación de calendario al correo registrado del cliente, con un recordatorio antes de la cita. Si el cliente no tiene un correo válido o el envío falla, la cita igual queda reservada y Robotín lo avisa.

> Captura: `capturas/10-citas-confirmacion.png` y `capturas/11-citas-reservada.png`.

### 3.3 Consultar y cancelar

1. El cliente pregunta «¿Qué citas tengo?» y ve sus citas futuras confirmadas.
2. Para cancelar, indique el número de cita. Robotín pide confirmación y, si responde sí, la cita pasa a **cancelada**, el horario se libera y el evento se elimina del calendario. Si había invitación, el cliente recibe el aviso de cancelación.
3. Cada servicio tiene un plazo de cancelación (por ejemplo, 2 horas antes para toma de presión). Después de ese plazo ya no se puede cancelar.

### 3.4 Registrar asistencia (farmacéutico)

Después de la cita, el farmacéutico indica si el cliente asistió. La cita pasa a **atendida** o **no asistió**.

### 3.5 Mensajes que puede ver

| Situación | Mensaje |
| --- | --- |
| El horario ya está ocupado | «El horario solicitado ya no está disponible en esa sucursal.» |
| La sucursal no atiende a esa hora | «La sucursal no atiende ese servicio en el horario solicitado.» |
| Venció el plazo para cancelar | «El servicio permite cancelar hasta N horas antes del inicio.» |
| La cita no es suya o no existe | «No existe una cita con ese identificador en su alcance.» |
| Farmacéutico de otra sucursal | «Solo puede operar citas de su sucursal.» |
| Gerente intenta un cambio | «El rol gerente tiene acceso de solo lectura a Citas.» |
| El calendario no responde | «No se pudo consultar el calendario. Intente de nuevo.» |
| Reserva sin invitación | «La cita quedó reservada, pero el cliente no tiene un correo válido registrado; no se envió invitación.» |

## 4. Soporte y reindexación del catálogo

**Pendiente: Gahel.** Flujo de una pregunta de Soporte con su fuente, comando de reindexación y qué cambia al sustituir el catálogo.

## 5. Marketing

Marketing atiende al gerente con segmentación, riesgo de abandono, clientes en riesgo y propuestas de campaña. Cliente y farmacéutico solo pueden pedir productos relacionados. La guía técnica está en [`servers/marketing/README.md`](../servers/marketing/README.md).

### 5.1 Ver la versión del modelo en una respuesta

| Rol | Qué escribir en el chat | Qué debe mostrar la respuesta |
| --- | --- | --- |
| Gerente | «¿Cuál es el riesgo de abandono del cliente 15?» | Probabilidad, factores explicados sin jerga y los datos del modelo: `version_modelo`, `run_id`, `fecha_corte` y `es_fixture`. |
| Cliente o farmacéutico | «¿Qué productos se compran junto con Antigripal?» | Hasta 5 productos relacionados, con la versión de las reglas. Los productos con receta se filtran según el rol. |
| Cliente | «¿Qué clientes están en riesgo?» | Robotín responde que su rol no tiene acceso a esa consulta. |

Con los artefactos de prueba actuales, la respuesta muestra `version_modelo: "abandono-v1.0.0-fixture"`, `run_id: "fixture-dev-001"`, `fecha_corte: "2026-09-30"` y `es_fixture: true`. La evidencia real, sin tokens, está en [`servers/marketing/evidencias/inspector-roles-verificacion.json`](../servers/marketing/evidencias/inspector-roles-verificacion.json).

### 5.2 Sustituir el paquete de modelos

1. El pipeline (sección 6) publica `paquete/models/` con `manifest.json`, `abandono/` y `reglas/`.
2. Se apunta `MARKETING_MODELS_DIR_HOST` a esa carpeta y se activa `MARKETING_REQUIRE_RUN_MATCH=true` en `servers/marketing/.env`.
3. Se recrea solo el servicio de Marketing (`docker compose ... up -d --force-recreate marketing-mcp`) y se verifica `/healthz`.
4. Se repite la consulta de 5.1: `run_id` y `fecha_corte` deben coincidir con los del pipeline y `es_fixture` debe ser `false`.

> Captura: `capturas/20-marketing-version-modelo.png` (pendiente: Diego, cuando se active el modelo real en #20).

## 6. Pipeline de análisis

El pipeline prepara los datos y los artefactos de análisis fuera del chat. Lo usa quien opera el sistema, no el cliente. La guía completa está en [`fase2/README.md`](../fase2/README.md).

**Entradas.**
- La base PostgreSQL de Farmacia, cuya dirección se indica en la variable `FASE2_DATABASE_URL` y nunca en archivos.
- La carpeta de CSV de práctica, que se usa para el reporte de calidad.

**Comando.** Desde la raíz del proyecto, con el entorno de `requirements-fase2.txt` activo:

```bash
export FASE2_DATABASE_URL='postgresql://<usuario>:<clave>@<host>:<puerto>/farmacia'
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --validar   # solo revisa la configuración
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id corrida-001
```

**Cambiar a otra base o a otro corte.** Copie la configuración, apunte `FASE2_DATABASE_URL` a la otra base y cambie `fecha_corte` y `origen.practica.directorio`. No hace falta tocar código.

**Dónde quedan los resultados.** Cada corrida crea `salidas/fase2/<run_id>/` con:

| Ruta | Contenido |
| --- | --- |
| `run.json` | Estado, etapa fallida si la hubo, duración, corte y entradas usadas, sin contraseñas. |
| `logs/<etapa>.log` | Salida de cada etapa. |
| `limpieza/reporte_calidad.md` | Qué se conservó, corrigió, descartó o quedó en cuarentena, con su motivo. |
| `paquete/models/manifest.json` | Artefactos para Marketing, con el `run_id` y el corte. Solo existe si todo terminó bien. |
| `paquete/reportes/` | Reportes de calidad y de pronóstico e `indice.json` con las huellas SHA-256. |

**Verificar la corrida.** El `run_id` de `run.json`, el de `paquete/models/manifest.json` y el de `paquete/reportes/indice.json` deben coincidir. Ese identificador, junto con el corte, es el que se entrega a Diego para cargar los modelos en Marketing.

**Si algo falla.** El código de salida indica qué pasó: `2` configuración inválida, `3` base o carpeta inaccesible, `4` falló una etapa y `5` falta una salida o no cumple su contrato. `run.json` nombra la etapa que falló y en ese caso no se publica paquete.

> Tiempos medidos con una copia local de Farmacia: unos 20 s en total, 19 s de ellos en el pronóstico. Se actualizan con la corrida limpia de #26.

## 7. Evidencias y capturas

Las imágenes viven en [`docs/capturas/`](capturas/) con nombres estables: un número de orden y el flujo al que pertenecen. Ninguna captura muestra contraseñas, tokens, correos reales ni IDs de calendario.

| Captura | Flujo | Responsable |
| --- | --- | --- |
| `01-login.png`, `02-rol-visible.png` | Inicio de sesión | David |
| `03-cliente.png`, `04-farmaceutico.png`, `05-gerente-denegado.png` | Uso por rol | David |
| `10-citas-confirmacion.png`, `11-citas-reservada.png` | Agendar cita | Bruce |
| `12-citas-cancelada.png`, `13-citas-invitacion.png` | Cancelar e invitación | Bruce |
| `20-marketing-version-modelo.png` | Marketing con versión del modelo | Diego |
