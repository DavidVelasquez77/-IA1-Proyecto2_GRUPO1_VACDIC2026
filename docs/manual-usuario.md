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
