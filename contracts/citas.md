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
| Evento de la cita | Google Calendar | Refleja la cita confirmada. Guarda `cita_id` en `extendedProperties.private`; nunca guarda el correo ni el nombre del cliente en el título. Con invitaciones (#31), el correo del cliente es el único asistente del evento. |
| Correo del cliente para invitaciones | Archivo local fuera del repositorio (`CITAS_CORREOS_FILE`) | No viaja en el JWT ni en los argumentos. `farmacia.cliente.correo` no se expone en las vistas de análisis ni en el MCP Base de datos. Ver §11. |

### Esquema `agenda` usado por el contrato

| Tabla | Columnas | Uso |
| --- | --- | --- |
| `agenda.servicio` | `servicio_id` (text, PK), `nombre`, `duracion_min` (int), `plazo_cancelacion_horas` (int) | Catálogo y política de cancelación. |
| `agenda.horario_atencion` | `servicio_id` (FK), `sucursal_id`, `sucursal_nombre`, `dia_semana`, `hora_inicio`, `hora_fin`, `calendario_google` | Horarios de atención y calendario de cada sucursal. |
| `agenda.cita` | `cita_id` (bigserial), `cliente_id`, `sucursal_id`, `servicio_id` (FK), `inicio` y `fin` (`timestamptz`), `estado`, `asistio` (boolean, nulo hasta registrar), `google_event_id` (UNIQUE), `creada_en`, `creada_por` | Reservas. |

**Estados.** El paquete oficial (`db/citas/paquete/01_esquema.sql`) guarda `estado IN ('activa', 'cancelada')` y la asistencia en `asistio`. El MCP expone el estado de este contrato a partir de ambas columnas:

| Estado MCP | `estado` en BD | `asistio` |
| --- | --- | --- |
| `confirmada` | `activa` | nulo |
| `atendida` | `activa` | `true` |
| `no_asistio` | `activa` | `false` |
| `cancelada` | `cancelada` | nulo |

Solo `cancelada` libera el intervalo. `creada_por` guarda el rol que reservó (`cliente` o `farmaceutico`), como exige el paquete.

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
* **Invitación (#31, solo con `CITAS_INVITACIONES=si`):** después de guardar la cita se invita al cliente con su correo registrado y se fija el recordatorio. La respuesta agrega `invitacion` con `estado`:
  * `"enviada"` con `recordatorio_min`.
  * `"sin_correo"`, `"no_enviada"` o `"pendiente"` con `mensaje`, y `reconciliacion_pendiente` en los dos últimos. En estos casos también va `aviso: "SIN_INVITACION"`, salvo que ya exista otro aviso.
  * Una invitación fallida **no** deshace la cita. El correo nunca se devuelve.
  * El evento tiene un solo asistente: invitar reemplaza `attendees` por el correo del cliente.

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
| RLS en `agenda.cita` | `cliente_id = robotin.cliente_id` | `sucursal_id = robotin.sucursal_id` | `SELECT` en cualquier sucursal; sin `INSERT` ni `UPDATE` |

En cada transacción el servidor fija la sesión local desde los claims verificados con `set_config('robotin.rol', ..., true)`, `set_config('robotin.cliente_id', ..., true)` y `set_config('robotin.sucursal_id', ..., true)`. Las políticas RLS de `db/citas.sql` (#11) leen esos valores. Así, aunque el servidor tuviera un fallo, la consulta bajo `robotin_citas` no devuelve filas ajenas.

---

## 7. Secuencias de reserva, cancelación y asistencia

### 7.1 Reserva

```mermaid
sequenceDiagram
    autonumber
    actor U as Cliente o farmacéutico
    participant R as Robotín
    participant C as MCP Citas
    participant P as PostgreSQL Citas
    participant G as Google Calendar

    U->>R: Solicita una cita
    R->>C: consultar_disponibilidad(servicio, sucursal, fecha)
    C->>P: Horario del día ISO y citas activas de la sucursal
    C->>G: freebusy(calendarios de la sucursal, día)
    C-->>R: Espacios donde cabe duracion_min
    R-->>U: Propone espacios y pide confirmación
    U->>R: Confirma
    R->>C: agendar_cita(servicio, sucursal, inicio, cliente_id?)
    C->>C: Valida JWT, rol, alcance y argumentos
    C->>P: BEGIN, set_config(claims), lock por sucursal y día
    C->>P: Recalcula horario y citas activas
    C->>G: freebusy del intervalo [inicio, fin)
    C->>P: INSERT cita (confirmada). La exclusión rechaza traslapes
    C->>G: events.insert(id determinista, cita_id en propiedades privadas)
    alt Calendar confirma
        C->>P: UPDATE google_event_id y COMMIT
        C-->>R: estado confirmada, cita_id
    else Calendar rechaza
        C->>P: ROLLBACK
        C-->>R: CALENDAR_UNAVAILABLE, sin cita
    end
```

1. **Antes de la transacción:** se valida JWT, rol, alcance (sucursal del farmacéutico), formato de argumentos, que `inicio` no esté en el pasado y que el servicio y la sucursal existan.
2. **Apertura:** `BEGIN` con la identidad `robotin_citas`, claims en la sesión local y `pg_advisory_xact_lock` sobre `(sucursal_id, fecha)` para serializar reservas del mismo día y sucursal.
3. **Recalcular dentro de la escritura:** el intervalo debe caber en un bloque de horario y no chocar con citas activas. `freebusy` se consulta de nuevo para el intervalo exacto.
4. **Detectar conflictos:** la restricción de exclusión `EXCLUDE USING gist (sucursal_id WITH =, tstzrange(inicio, fin, '[)') WITH &&) WHERE (estado <> 'cancelada')` es la garantía final. Si dos solicitudes concurrentes llegan al `INSERT`, una falla con `exclusion_violation` y se responde `HORARIO_NO_DISPONIBLE`. Un bloque ocupado en `freebusy` produce el mismo código.
5. **Crear el evento:** el ID del evento es determinista (`robotincita` + `cita_id` en base32hex) y `extendedProperties.private.cita_id` guarda el vínculo. Así un reintento puede comprobar con `events.get` si el evento ya existe antes de crearlo otra vez.
6. **Confirmar:** se guarda `google_event_id`, se hace `COMMIT` y solo entonces se responde `confirmada`.

**Tiempos límite.** La transacción y el lock quedan abiertos mientras se llama a Google, así que cada llamada usa `CITAS_CALENDAR_TIMEOUT_S` (8 s por defecto) y la sesión fija `lock_timeout` y `statement_timeout`. Un timeout se trata como respuesta incierta (sección 8) y nunca deja el lock tomado más allá de la transacción.

### 7.2 Cancelación

```mermaid
sequenceDiagram
    autonumber
    participant R as Robotín
    participant C as MCP Citas
    participant P as PostgreSQL Citas
    participant G as Google Calendar

    R->>C: cancelar_cita(cita_id) tras confirmar
    C->>P: BEGIN, set_config(claims)
    C->>P: SELECT ... FOR UPDATE (RLS limita a propias o a la sucursal)
    C->>C: Valida estado confirmada y plazo del servicio
    C->>G: events.delete(google_event_id)
    alt Calendar elimina o el evento ya no existe (404/410)
        C->>P: UPDATE estado = cancelada y COMMIT
        C-->>R: estado cancelada
    else Calendar falla
        C->>P: ROLLBACK (la cita sigue confirmada)
        C->>P: Si fue timeout, registra caso de reconciliación
        C-->>R: CALENDAR_UNAVAILABLE
    end
```

* La fila se bloquea con `FOR UPDATE` para evitar dos cancelaciones simultáneas.
* El plazo se calcula con `plazo_cancelacion_horas` del servicio de **esa** cita: se permite cancelar si `ahora <= inicio - plazo`.
* La cancelación libera el intervalo porque la exclusión solo aplica a filas con `estado <> 'cancelada'`.

### 7.3 Asistencia

1. Valida rol farmacéutico, que la cita pertenece a su sucursal, que el estado es `confirmada`, `atendida` o `no_asistio` y que `inicio <= ahora`.
2. En una transacción actualiza `asistio` y `estado` (`atendida` o `no_asistio`) y hace `COMMIT`. PostgreSQL es la fuente de verdad del dato.
3. Después actualiza el evento con `events.patch` (`extendedProperties.private.asistencia`). Si Calendar falla, el dato local queda guardado, la respuesta indica `calendar_sincronizado: false` y se registra el caso para reconciliación.

## 8. Fallos y reconciliación con Google

| Situación | Qué hace Citas | Qué recibe Robotín |
| --- | --- | --- |
| `freebusy` falla en disponibilidad | No ofrece espacios. | `CALENDAR_UNAVAILABLE` |
| Calendar rechaza el alta (4xx/5xx definitivo) | `ROLLBACK`. No queda fila activa. | `CALENDAR_UNAVAILABLE`, sin `cita_id` |
| Timeout o respuesta incierta del alta | Consulta `events.get` con el ID determinista. Si existe, continúa y confirma; si no existe, `ROLLBACK`. Si no se puede comprobar, `ROLLBACK` y registra el ID para eliminar el evento si aparece después. | Éxito solo si se verificó. Si no, `CALENDAR_UNAVAILABLE` |
| Calendar creó el evento, pero falla el `COMMIT` | Intenta `events.delete` y registra el caso para reconciliación. | `DB_UNAVAILABLE`, sin cita confirmada |
| Calendar falla al cancelar | `ROLLBACK`: la cita sigue `confirmada`. Si la respuesta fue un timeout, el evento pudo haberse eliminado: se registra el caso para comprobarlo con `events.get`. | `CALENDAR_UNAVAILABLE`. El usuario puede reintentar |
| Calendar eliminó el evento, pero falla el `COMMIT` de la cancelación | Registra el caso. La reconciliación termina la cancelación local. | `DB_UNAVAILABLE` con `reconciliacion_pendiente: true` |
| Calendar falla al registrar asistencia | El dato local queda guardado. | Éxito con `calendar_sincronizado: false` |

Los casos se guardan en una tabla propia `agenda.reconciliacion_calendar` (`cita_id`, `google_event_id`, `calendario_google`, `operacion`, `detalle`, `creada_en`, `resuelta_en`) que se crea en `db/citas.sql` (#11). El comando `python -m servers.citas.reconciliar` compara cada caso con `events.get` y deja BD y Calendar coherentes: elimina eventos huérfanos de altas revertidas, termina cancelaciones cuyo evento ya no existe copia la asistencia pendiente y reintenta las invitaciones (`operacion = 'invitacion'`) solo si la cita sigue confirmada y el correo aún no es asistente. Corre con el rol `robotin_citas_reconciliador`, que ve todas las citas pero solo puede cambiar `estado` y resolver casos. Un timeout del alta sin evento visible también se registra, por si Google termina creándolo después. Si el `COMMIT` del alta falla, el servidor comprueba primero si la cita quedó guardada antes de eliminar el evento. Los mensajes de error nunca incluyen IDs de calendario, tokens ni correos.

## 9. Catálogo de errores

Los argumentos se validan en este orden: formato y tipos, existencia de servicio y sucursal, permisos de alcance y reglas de agenda. Se informa el **primer** error encontrado.

Todas las respuestas de error usan la misma forma para que Robotín muestre un mensaje claro:

```json
{
  "estado": "error",
  "error_code": "HORARIO_NO_DISPONIBLE",
  "mensaje": "El horario solicitado ya no está disponible en esa sucursal.",
  "campo": "inicio",
  "data_returned": false
}
```

| `error_code` | Cuándo | Modifica datos |
| --- | --- | --- |
| HTTP `401` | Token ausente, vencido, alterado o sin claims requeridos | No |
| `FORBIDDEN_ROLE` | El rol no tiene la capacidad (gerente que escribe, cliente que lee agenda) | No |
| `FORBIDDEN_SCOPE` | Farmacéutico que usa otra sucursal | No |
| `VALIDATION_ERROR` | Tipos o formatos inválidos, fecha pasada o fuera de rango, `cliente_id` faltante para farmacéutico | No |
| `SERVICIO_NO_ENCONTRADO` | `servicio` no existe | No |
| `SUCURSAL_NO_ENCONTRADA` | `sucursal` no existe o no atiende ese servicio | No |
| `FUERA_DE_HORARIO` | El intervalo no cabe en un bloque de `horario_atencion` | No |
| `HORARIO_NO_DISPONIBLE` | Traslape con una cita activa de la sucursal o con un bloque ocupado de Calendar | No |
| `CITA_NO_ENCONTRADA` | La cita no existe o no pertenece al alcance del usuario | No |
| `ESTADO_INVALIDO` | Cancelar una cita no confirmada o registrar asistencia de una cancelada o futura | No |
| `PLAZO_CANCELACION_VENCIDO` | Se superó `inicio - plazo_cancelacion_horas` | No |
| `CALENDAR_UNAVAILABLE` | Google no respondió o rechazó la operación | No (se revierte) |
| `DB_UNAVAILABLE` | PostgreSQL Citas no respondió o falló el `COMMIT` | No confirmado |

### Campos opcionales de una respuesta

| Campo | Dónde aparece | Significado |
| --- | --- | --- |
| `aviso` | Respuestas exitosas | Advertencia que no impide la operación. Valores: `CLIENTE_ID_IGNORADO` (se usó el `cliente_id` del JWT) y `SIN_INVITACION` (la cita quedó reservada, pero no se envió invitación; #31). |
| `calendar_sincronizado` | Escrituras exitosas | `false` solo en asistencia cuando el evento no se pudo actualizar. |
| `reconciliacion_pendiente` | Errores `DB_UNAVAILABLE` y `CALENDAR_UNAVAILABLE` | `true` cuando quedó un caso registrado en `agenda.reconciliacion_calendar`. |

> La restricción de exclusión requiere la extensión `btree_gist` para combinar la igualdad de `sucursal_id` con el traslape de `tstzrange`. Se habilita en `db/citas.sql` (#11).

---

## 10. Ejemplos verificables para Robotín

Los fixtures de [`tests/fixtures/citas/`](../tests/fixtures/citas/) usan datos ficticios y la misma forma que los de Medicina y Soporte: `jwt_claims` representa un token **ya verificado** (no se incluye ningún token), `operation.arguments` es lo que envía Robotín y `sample.result` o `expected` es la respuesta del servidor. Algunos fijan `ahora` para que el plazo sea comprobable. [`tests/test_citas_contract.py`](../tests/test_citas_contract.py) valida que sean coherentes con este contrato y con `roles.yaml`.

Datos ficticios usados: sucursal `1` (*Sucursal Demo Centro*) y `2` (*Sucursal Demo Norte*); servicios `toma_presion` (15 min, plazo 2 h) y `consulta_nutricion` (30 min, plazo 24 h); clientes `15` y `27`; fecha `2026-12-22` (martes, `dia_semana = 2`).

| Caso | Fixture | Resultado esperado |
| --- | --- | --- |
| Reserva válida (cita base 09:00–09:15, sucursal 1) | `agendar.valido` | `confirmada`, `cita_id` 70001 |
| Cita vecina 09:15–09:45 en la misma sucursal | `agendar.vecina-admitida` | `confirmada`: `[inicio, fin)` admite citas consecutivas |
| Reserva traslapada 09:10–09:25 | `agendar.traslape` | `HORARIO_NO_DISPONIBLE` |
| Cliente 15 envía `cliente_id = 27` | `agendar.cliente-id-ajeno` | `confirmada` a nombre de 15 con `aviso: CLIENTE_ID_IGNORADO` |
| Farmacéutico de sucursal 2 reserva o lee la agenda en la 1 | `agendar.farmaceutico-otra-sucursal`, `agenda-sucursal.farmaceutico-otra-sucursal` | `FORBIDDEN_SCOPE` |
| Gerente intenta escribir | `agendar.gerente-denegado`, `registrar-asistencia.gerente-denegado` | `FORBIDDEN_ROLE` |
| Gerente lee la agenda | `agenda-sucursal.gerente` | Citas del día sin nombre ni correo |
| Fecha inválida y hora fuera de atención | `disponibilidad.parametros-invalidos`, `agendar.fuera-de-horario` | `VALIDATION_ERROR`, `FUERA_DE_HORARIO` |
| Cliente 27 cancela la cita del 15 | `cancelar.cita-ajena` | `CITA_NO_ENCONTRADA` |
| Cancelación dentro y fuera del plazo | `cancelar.valido`, `cancelar.fuera-de-plazo` | `cancelada` / `PLAZO_CANCELACION_VENCIDO` |
| Calendar falla al reservar o al cancelar | `agendar.calendar-falla`, `cancelar.calendar-falla` | `CALENDAR_UNAVAILABLE`, sin cita confirmada / cita sigue confirmada |
| Lecturas válidas | `listar-servicios.valido`, `disponibilidad.valida`, `mis-citas.valido` | `resultado_valido` |
| Asistencia | `registrar-asistencia.valido` | `atendida` |

### Llamada simulada para Robotín

Robotín envía solo los argumentos; la identidad viaja en el JWT del encabezado:

```json
{
  "jsonrpc": "2.0",
  "id": 7,
  "method": "tools/call",
  "params": {
    "name": "agendar_cita",
    "arguments": { "servicio": "toma_presion", "sucursal": "1", "inicio": "2026-12-22T09:00:00-06:00" }
  }
}
```

Respuesta del servidor (`structuredContent` del resultado MCP):

```json
{
  "estado": "confirmada",
  "cita_id": 70001,
  "cliente_id": 15,
  "servicio_id": "toma_presion",
  "sucursal_id": 1,
  "inicio": "2026-12-22T09:00:00-06:00",
  "fin": "2026-12-22T09:15:00-06:00",
  "calendar_sincronizado": true
}
```

En `expected`, los campos `outcome`, `datos_modificados`, `cita_confirmada`, `fila_activa`, `estado_cita` y `reconciliacion_registrada` **no son parte de la respuesta**: describen lo que la prueba debe comprobar en BD o en el simulador de Calendar. `disponibilidad.valida` muestra el día con solo la cita base; la cita vecina 70002 se reserva después.

Un error se devuelve como resultado MCP con `isError: true` y el cuerpo de la sección 9, para que Robotín lo muestre sin reintentar como si hubiera sido autorizado.

## 11. Pendientes con otros integrantes

| Tema | Con quién |
| --- | --- |
| Verificar nombres y tipos de argumentos con el simulador de #12 (`sucursal: str`, `cita_id: int`, `cliente_id: int \| None`) | David |
| Origen del correo del cliente para #31. **Acordado con Diego:** se mantiene `CITAS_CORREOS_FILE` fuera del repositorio. Si después se lee de Farmacia, será con un rol y una vista exclusivos de Citas, nunca por el MCP Base de datos ni por las vistas de Marketing. Falta la confirmación de David para Robotín | David |
| Confirmar el dominio de `agenda.cita.estado` y los servicios reales cuando el auxiliar publique el paquete actualizado | Bruce, al cargar `citas/` en #11 |
