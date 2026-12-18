# Contrato MCP: Citas (`servers/citas/`)

Contrato de diseño del issue **#3 (`RBT-M1-04`)** para el servidor MCP **Citas** en **PC3** (Python + SDK oficial de MCP + `psycopg` + Google Calendar API). Alineado con `PR2.pdf`, [jwt-y-capacidades.md](jwt-y-capacidades.md), [roles.yaml](roles.yaml), [servers.yaml](servers.yaml) y el paquete de datos `base_datos_robotin_Calificación` (carpeta `citas/`).

> La implementación corresponde a **#11 (`RBT-M2-06`)** y las invitaciones con OAuth a **#31 (`RBT-M2-09`)**. Este documento fija nombres, tipos, salidas, errores y reglas para que Robotín (#12) pueda simular la tarjeta sin esperar el servidor real.

---

## 1. Topología, transporte y seguridad

* **Ubicación:** `servers/citas/` en **PC3 · Bruce**.
* **Transporte:** Streamable HTTP en `/mcp`, puerto **`8005`** (`CITAS_MCP_URL` en [servers.yaml](servers.yaml)).
* **Base propia:** PostgreSQL 16 en Docker, base `citas`, esquema `agenda`. Puerto de host **`5434`** y puerto interno `5432`. El servidor se conecta con el usuario de aplicación `robotin_citas` (sin ser dueño de tablas ni administrador); `db/citas.sql` se entrega en #11.
* **Calendar:** un calendario de Google por sucursal, tomado de `agenda.horario_atencion.calendario_google`. Los IDs reales viven solo en el entorno de PC3; en CI se usa un adaptador simulado.
* **Capa 2 (JWT y `Origin`):** exige `Authorization: Bearer <JWT>` HS256 (`ROBOTIN_JWT_SECRET`), `iss = "robotin"`, `exp` vigente, `rol` válido y los claims requeridos por rol. Valida `Origin` contra `ALLOWED_ORIGINS`. Un token ausente, vencido, alterado o con claims inválidos responde **HTTP 401** sin detalles internos.
* **Defensa en tres capas:** Robotín filtra capacidades por rol (experiencia de uso), el servidor vuelve a autorizar cada llamada y PostgreSQL aplica **RLS** con los claims verificados. Ninguna capa confía en lo que decida el modelo de lenguaje.

## 2. Origen de la identidad: claims del JWT frente a argumentos

| Dato | Origen | Regla |
| --- | --- | --- |
| `rol` | JWT | Decide la tarjeta y las capacidades. Nunca se acepta como argumento. |
| `sub` | JWT | Se guarda en `agenda.cita.creada_por` para auditar quién creó la cita. |
| `cliente_id` (rol `cliente`) | JWT | Identidad del dueño de la cita. Si el argumento `cliente_id` llega con otro valor, **se ignora** y la respuesta lo avisa con `aviso: "CLIENTE_ID_IGNORADO"`. |
| `cliente_id` (rol `farmaceutico`) | Argumento | Dato operativo obligatorio en `agendar_cita`. Lo acepta solo un farmacéutico autorizado que atiende en su sucursal. |
| `sucursal_id` (rol `farmaceutico`) | JWT | Limita agenda, reserva, cancelación y asistencia a su sucursal. Un argumento `sucursal` distinto se rechaza con `FORBIDDEN_SCOPE`. |
| `servicio`, `sucursal`, `fecha`, `inicio`, `cita_id`, `asistio` | Argumentos | Se validan en el servidor antes de abrir una transacción. |

La identidad del cliente viene del token; **Citas no tiene FK hacia Farmacia**. `cliente_id` y `sucursal_id` son identificadores lógicos que coinciden con `farmacia.cliente` y `farmacia.sucursal`.

## 3. Datos locales frente a datos de Calendar

| Dato | Dueño | Motivo |
| --- | --- | --- |
| Servicio, duración (`duracion_min`) y plazo de cancelación (`plazo_cancelacion_horas`) | PostgreSQL `agenda.servicio` | Reglas de negocio. Cada servicio tiene su propio plazo y no se fija en el código. |
| Horario por servicio, sucursal y día ISO (`dia_semana` 1 = lunes … 7 = domingo) y calendario de la sucursal | PostgreSQL `agenda.horario_atencion` | Define cuándo se atiende y qué calendario se consulta. |
| Propiedad (`cliente_id`), sucursal, intervalo, estado, asistencia y vínculo `google_event_id` | PostgreSQL `agenda.cita` | **Fuente de verdad** de la cita. RLS y la restricción de exclusión viven aquí. |
| Agenda visible del personal y bloques ocupados ajenos a Robotín (reuniones, cierres, eventos manuales) | Google Calendar | Se consulta con `freebusy` y se resta de la disponibilidad. |
| Evento de la cita | Google Calendar | Refleja la cita confirmada. Guarda `cita_id` en `extendedProperties.private`; nunca guarda el correo ni el nombre del cliente en el título. |

### Esquema `agenda` usado por el contrato

| Tabla | Columnas | Uso |
| --- | --- | --- |
| `agenda.servicio` | `servicio_id` (text, PK), `nombre`, `duracion_min` (int), `plazo_cancelacion_horas` (int) | Catálogo y política de cancelación. |
| `agenda.horario_atencion` | `servicio_id` (FK), `sucursal_id`, `sucursal_nombre`, `dia_semana`, `hora_inicio`, `hora_fin`, `calendario_google` | Horarios de atención y calendario de cada sucursal. |
| `agenda.cita` | `cita_id` (bigserial), `cliente_id`, `sucursal_id`, `servicio_id` (FK), `inicio` y `fin` (`timestamptz`), `estado`, `asistio` (boolean, nulo hasta registrar), `google_event_id` (UNIQUE), `creada_en`, `creada_por` | Reservas. |

**Estados de `agenda.cita.estado`:** `confirmada` (activa), `cancelada`, `atendida` y `no_asistio`. Solo `cancelada` libera el intervalo. Si `01_esquema.sql` del paquete actualizado define otro dominio, #11 mapea los valores y actualiza esta tabla en el mismo PR.

## 4. Fechas, zona horaria e intervalos

* Los horarios del negocio se interpretan en **`America/Guatemala`** (UTC−06:00, sin horario de verano).
* `fecha`: texto `YYYY-MM-DD`. `inicio`: ISO 8601 con desfase, por ejemplo `2026-12-22T09:00:00-06:00`. Si llega sin desfase, se interpreta en `America/Guatemala`. Todas las respuestas devuelven fechas con desfase `-06:00`.
* Se persiste en `timestamptz`. Cada cita ocupa el intervalo **`[inicio, fin)`**, con `fin = inicio + duracion_min`. Por eso una cita que termina a las 09:30 y otra que empieza a las 09:30 **no se traslapan**.
* El día de la semana se calcula con la norma ISO sobre la fecha local de Guatemala.
* Los espacios ofrecidos avanzan en pasos de `CITAS_PASO_MIN` minutos (15 por defecto) desde `hora_inicio`. Un espacio se ofrece solo si `[inicio, inicio + duracion_min)` cabe completo dentro de un bloque de horario.
* Se rechazan `inicio` en el pasado y fechas más allá de `CITAS_DIAS_MAXIMOS` días (60 por defecto).

---

## 5. Catálogo de capacidades (7 tools, 3 resources o plantillas, 2 prompts)

Los nombres coinciden con `PR2.pdf` y [roles.yaml](roles.yaml). ✎ marca una escritura: Robotín pide confirmación explícita antes de invocarla y el servidor conserva sus propias validaciones.

| Tipo | Firma | Cliente | Farmacéutico | Gerente |
| --- | --- | :---: | :---: | :---: |
| Tool | `listar_servicios()` | ✅ | ✅ | ✅ |
| Tool | `consultar_disponibilidad(servicio: str, sucursal: str, fecha: str)` | ✅ | ✅ | ✅ |
| Tool ✎ | `agendar_cita(servicio: str, sucursal: str, inicio: str, cliente_id: int \| None = None)` | ✅ propia | ✅ su sucursal | ❌ |
| Tool | `mis_citas()` | ✅ propias | ❌ | ❌ |
| Tool ✎ | `cancelar_cita(cita_id: int)` | ✅ propia | ✅ su sucursal | ❌ |
| Tool | `agenda_sucursal(sucursal: str, fecha: str)` | ❌ | ✅ su sucursal | ✅ lectura |
| Tool ✎ | `registrar_asistencia(cita_id: int, asistio: bool)` | ❌ | ✅ su sucursal | ❌ |
| Resource | `citas://servicios` | ✅ | ✅ | ✅ |
| Resource | `citas://politica-cancelacion` | ✅ | ✅ | ✅ |
| Plantilla | `citas://agenda/{sucursal}/{fecha}` | ❌ | ✅ su sucursal | ✅ lectura |
| Prompt | `agendar_guiado(servicio: str)` | ✅ | ✅ | ❌ |
| Prompt | `resumen_agenda(sucursal: str, fecha: str)` | ❌ | ✅ su sucursal | ✅ |

Totales por rol, iguales a [jwt-y-capacidades.md](jwt-y-capacidades.md): cliente 5 tools, 2 resources y 1 prompt; farmacéutico 6 tools, 3 resources y 2 prompts; gerente 3 tools, 3 resources y 1 prompt.

**Resolución de argumentos.** `servicio` acepta `servicio_id` o el nombre exacto del servicio (sin distinguir mayúsculas). `sucursal` acepta el `sucursal_id` en texto (`"1"`) o `sucursal_nombre` exacto. Ambos se resuelven contra `agenda.servicio` y `agenda.horario_atencion`; si no existen se responde `SERVICIO_NO_ENCONTRADO` o `SUCURSAL_NO_ENCONTRADA`. Las salidas devuelven siempre `servicio_id`, `sucursal_id` y `sucursal`.

### 5.1 `listar_servicios()`

Devuelve cada servicio con su duración, plazo de cancelación y las sucursales que lo atienden. No expone IDs de calendario.

```json
{
  "estado": "resultado_valido",
  "servicios": [
    {
      "servicio_id": "toma_presion",
      "nombre": "Toma de presión arterial",
      "duracion_min": 15,
      "plazo_cancelacion_horas": 2,
      "sucursales": [{ "sucursal_id": 1, "sucursal": "Sucursal Demo Centro" }]
    }
  ]
}
```

### 5.2 `consultar_disponibilidad(servicio, sucursal, fecha)`

Lee los bloques de `agenda.horario_atencion` del día ISO, resta las citas activas de **toda la sucursal** (cualquier servicio) y los bloques ocupados que devuelve `freebusy` en los calendarios de la sucursal, y devuelve solo los espacios donde cabe `duracion_min`. Es una consulta de lectura: no reserva nada. La disponibilidad se recalcula en `agendar_cita`.

* `estado: "resultado_valido"` con `espacios` ordenados por `inicio`.
* `estado: "sin_resultados"` con `motivo`: `"sin_horario"` (el servicio no se atiende ese día) o `"sin_cupo"` (hay horario, pero no quedan espacios).
* Si Calendar no responde, se devuelve `CALENDAR_UNAVAILABLE`. **Nunca** se ofrecen espacios calculados sin restar Calendar.

### 5.3 `agendar_cita(servicio, sucursal, inicio, cliente_id?)` ✎

* **Cliente:** la cita pertenece al `cliente_id` del JWT. Un argumento distinto se ignora y se avisa con `aviso: "CLIENTE_ID_IGNORADO"`.
* **Farmacéutico:** `cliente_id` es obligatorio (entero positivo) y `sucursal` debe coincidir con su `sucursal_id`.
* **Gerente:** `FORBIDDEN_ROLE`.
* Respuesta exitosa: `estado: "confirmada"`, `cita_id`, `servicio_id`, `sucursal_id`, `inicio`, `fin`, `calendar_sincronizado: true`. Solo se informa éxito cuando la fila quedó guardada **y** vinculada a su evento.

### 5.4 `mis_citas()`

Solo para cliente. Devuelve sus citas futuras (`inicio >= ahora`) con estado `confirmada`, ordenadas por `inicio`, leídas bajo RLS. Si no hay citas: `estado: "sin_resultados"`, `citas: []`.

### 5.5 `cancelar_cita(cita_id)` ✎

* Cliente: solo sus citas. Farmacéutico: solo citas de su sucursal.
* La cita debe estar `confirmada` y la cancelación debe ocurrir antes de `inicio − plazo_cancelacion_horas` del servicio de esa cita.
* Respuesta exitosa: `estado: "cancelada"`, `cita_id`, `calendar_sincronizado: true`.
* Una cita ajena o inexistente responde `CITA_NO_ENCONTRADA`, sin revelar si existe.

### 5.6 `agenda_sucursal(sucursal, fecha)`

Farmacéutico: solo su sucursal. Gerente: cualquier sucursal, solo lectura. Devuelve las citas del día con `cita_id`, `servicio_id`, `inicio`, `fin`, `estado`, `asistio` y `cliente_id`. No devuelve nombre ni correo del cliente.

### 5.7 `registrar_asistencia(cita_id, asistio)` ✎

Farmacéutico de la sucursal de la cita. La cita debe estar `confirmada`, `atendida` o `no_asistio` y su `inicio` ya debe haber pasado. `asistio: true` → `estado = "atendida"`; `false` → `estado = "no_asistio"`. Repetir el mismo valor es idempotente. Después se actualiza el evento autorizado en Calendar.

### 5.8 Resources y prompts

* **`citas://servicios`:** el mismo catálogo de `listar_servicios` más los horarios por sucursal y día ISO (sin `calendario_google`). `mimeType: application/json`.
* **`citas://politica-cancelacion`:** texto publicado con la regla general (cancelar antes de `plazo_cancelacion_horas`, solo citas confirmadas, cliente cancela las propias y farmacéutico las de su sucursal) y la tabla de plazos por servicio leída de `agenda.servicio`.
* **`citas://agenda/{sucursal}/{fecha}`:** mismo contenido y mismo alcance que `agenda_sucursal`. Un cliente o un farmacéutico de otra sucursal recibe `FORBIDDEN_ROLE` o `FORBIDDEN_SCOPE`.
* **`agendar_guiado(servicio)`:** guía a Robotín para `listar_servicios` → pedir sucursal y fecha → `consultar_disponibilidad` → proponer hasta tres espacios → mostrar la confirmación → `agendar_cita`. Indica que nunca invente horarios ni pida el `cliente_id` a un cliente.
* **`resumen_agenda(sucursal, fecha)`:** guía para leer `citas://agenda/{sucursal}/{fecha}` y resumir citas por servicio, espacios libres, asistencias y cancelaciones, sin datos personales.

## 6. Matriz de roles y alcance de datos

| Operación | Cliente | Farmacéutico | Gerente |
| --- | --- | --- | --- |
| Ver servicios, política y disponibilidad | Todas las sucursales | Todas las sucursales | Todas las sucursales |
| Reservar | Solo para sí mismo (`cliente_id` del JWT) | Para un cliente, solo en su sucursal | Denegado (`FORBIDDEN_ROLE`) |
| Leer citas | Solo las propias (`mis_citas`) | Agenda de su sucursal | Agenda de cualquier sucursal, solo lectura |
| Cancelar | Solo las propias, dentro del plazo | Citas de su sucursal, dentro del plazo | Denegado |
| Registrar asistencia | Denegado | Citas de su sucursal | Denegado |
| RLS en `agenda.cita` | `cliente_id = robotin.cliente_id` | `sucursal_id = robotin.sucursal_id` | `SELECT` sin filas de escritura |

En cada transacción el servidor fija la sesión local desde los claims verificados con `set_config('robotin.rol', ..., true)`, `set_config('robotin.cliente_id', ..., true)` y `set_config('robotin.sucursal_id', ..., true)`. Las políticas RLS de `db/citas.sql` (#11) leen esos valores. Así, aunque el servidor tuviera un fallo, la consulta bajo `robotin_citas` no devuelve filas ajenas.
