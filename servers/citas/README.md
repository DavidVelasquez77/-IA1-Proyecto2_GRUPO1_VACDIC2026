# Servidor MCP de Citas (PC3 · Bruce)

Implementa [contracts/citas.md](../../contracts/citas.md): 7 tools, 3 recursos o plantillas y 2 prompts con el SDK oficial de MCP para Python, PostgreSQL 16 con RLS y Google Calendar. Usa Streamable HTTP en `http://<pc3>:8005/mcp`.

| Módulo | Responsabilidad |
| --- | --- |
| `auth.py` | JWT HS256 (`iss=robotin`, `exp`, claims por rol) y `Origin`. Responde 401 o 403 sin detalles internos. |
| `servicio.py` | Reglas de agenda, validaciones en el orden del contrato y manejo de fallos de Calendar. |
| `repositorio.py` | `psycopg` con el usuario `robotin_citas`. Fija los claims con `set_config` y usa el lock por sucursal y día. |
| `calendario.py` / `calendario_google.py` | Calendario simulado (pruebas y CI) y adaptador real con cuenta de servicio. |
| `calendario_oauth.py` / `oauth_autorizar.py` | Adaptador con OAuth de la cuenta de prueba (invita y notifica cancelaciones) y comando de autorización (#31). |
| `correos.py` | Origen del correo del cliente para invitaciones; valida el formato y nunca lo expone. |
| `server.py` | Registro MCP. Los errores vuelven con `isError: true` y el cuerpo de la sección 9 del contrato. |
| [db/citas.sql](../../db/citas.sql) | `btree_gist`, rol de aplicación, exclusión de traslapes, RLS y tabla de reconciliación. |

## 1. Levantar en PC3 con Docker

Requisitos: Docker y el secreto JWT compartido por el grupo. Los scripts oficiales de Citas están en `db/citas/paquete/` y se cargan por defecto.

```bash
cp servers/citas/.env.example servers/citas/.env      # completar valores locales; .env no se versiona
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env up -d --build
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env logs citas-mcp
```

* En el primer arranque del volumen se aplican `01_esquema.sql` y `02_datos_ejemplo.sql` del paquete, después `db/citas.sql` y la clave de `robotin_citas`. Si existe `03_verificar.sql`, también se ejecuta.
* PostgreSQL queda en `127.0.0.1:5434`. Para recargar desde cero: `docker compose ... down -v` (borra el volumen de Citas).
* **Segunda instancia (QA).** Con `-p citas-qa` y otro archivo de entorno que cambie `CITAS_DB_PORT` y `CITAS_MCP_PORT` se levanta una Citas limpia al lado de la de PC3. `scripts/qa_citas.py` recorre reserva, cancelación, alcance y traslapes contra ella. Comandos y resultados en [`docs/qa/citas-y-pipeline-limpio.md`](../../docs/qa/citas-y-pipeline-limpio.md) (#26).
* El paquete fija `estado IN ('activa', 'cancelada')`, guarda la asistencia en `asistio` y solo admite `creada_por` = `cliente` o `farmaceutico`. El MCP traduce: `confirmada` = activa sin asistencia, `atendida` = activa con `asistio=true`, `no_asistio` = activa con `asistio=false`.
* Los horarios del paquete traen `REEMPLAZAR_calendario_<id>@group.calendar.google.com`; en modo `google` u `oauth` hay que poner los IDs reales (sección 2).

## 2. Calendarios de prueba

1. En el proyecto de Google Cloud del grupo, habilitar *Google Calendar API* y crear una cuenta de servicio. Descargar su JSON **fuera del repositorio**.
2. Crear al menos dos calendarios de prueba (uno por sucursal) y compartir cada uno con el correo de la cuenta de servicio con permiso *Hacer cambios en eventos*.
3. Guardar el ID de cada calendario en `agenda.horario_atencion.calendario_google` de la base local. Por ejemplo, con `psql` como administrador: `UPDATE agenda.horario_atencion SET calendario_google = '<id>' WHERE sucursal_id = 1;`. Los IDs reales nunca se versionan.
4. En `servers/citas/.env`: `CITAS_CALENDAR_MODE=google` y `CITAS_GOOGLE_CREDENTIALS_HOST=<ruta del JSON>`. Reiniciar `citas-mcp`.
5. El contenedor corre con el usuario sin privilegios uid `10001`. El JSON montado debe poder leerlo ese usuario, por ejemplo con `chmod 640` y grupo `10001`, o con `chmod 644` si la carpeta del host ya está protegida. Si no, el modo `google` falla al arrancar.

Sin esa configuración el servidor arranca con el calendario simulado (`CITAS_CALENDAR_MODE=simulado`), sin bloques ocupados.

Para comprobar en PC3 que hay al menos dos calendarios distintos accesibles con permiso de escritura, ejecuta desde la raíz con el Compose activo.

```bash
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env exec citas-mcp python -m servers.citas.verificar_calendarios
```

El comando consulta PostgreSQL en modo de solo lectura y verifica con Google el permiso efectivo y `freeBusy`. Devuelve `ok: true` si hay al menos dos calendarios distintos verificados. No crea eventos ni imprime IDs o credenciales. Un resultado `false` requiere revisar la configuración de las sucursales, el modo de Calendar o los permisos de la cuenta.

## 3. Invitaciones y recordatorios con OAuth (#31)

Una cuenta de servicio no puede agregar asistentes sin delegación de dominio. Por eso las invitaciones usan el modo `oauth`, con una **cuenta de prueba del grupo** que autoriza la app una sola vez.

1. En el proyecto de Google Cloud del grupo, configurar la *pantalla de consentimiento* en modo *Testing* y agregar la cuenta de prueba como usuario de prueba. Crear un *ID de cliente OAuth* de tipo **App de escritorio** y descargar su JSON **fuera del repositorio**.
2. Compartir los calendarios de cada sucursal con la cuenta de prueba (*Hacer cambios en eventos*) y guardar sus IDs como en la sección 2.
3. Autorizar desde PC3, con el navegador en la cuenta de prueba:

   ```bash
   python -m servers.citas.oauth_autorizar --cliente /ruta/fuera/client_secret.json --salida /ruta/fuera/citas-oauth.json
   ```

   Solo pide `calendar.events` y `calendar.freebusy`. El token se guarda con permisos `600` y nunca se imprime. Para el contenedor (uid `10001`) aplicar lo mismo que en la sección 2, punto 5.
4. Crear el archivo de correos fuera del repositorio con el formato de [`correos.example.json`](correos.example.json). Solo debe incluir correos de prueba del grupo.
5. En `servers/citas/.env`: `CITAS_CALENDAR_MODE=oauth`, `CITAS_OAUTH_TOKEN_HOST=<token>`, `CITAS_INVITACIONES=si`, `CITAS_CORREOS_HOST=<correos>` y `CITAS_RECORDATORIO_MIN` (minutos antes de la cita, por defecto 60). Reiniciar `citas-mcp`.

Comportamiento:

* La invitación se envía **después** de guardar la cita. Robotín ya pidió confirmación antes de `agendar_cita`, y una invitación fallida no deshace la cita.
* El recordatorio (correo y emergente con `CITAS_RECORDATORIO_MIN` de anticipación) se guarda en el evento de la cuenta organizadora y es lo que se ve en el calendario de la sucursal. Google no impone esos recordatorios al invitado: el cliente recibe los recordatorios por defecto de su propio calendario y puede cambiarlos. La evidencia debe mostrar el recordatorio en la cuenta organizadora y anotar qué recibió el buzón de prueba.
* Si el cliente no tiene un correo válido, la cita se reserva con `invitacion.estado: "sin_correo"` y `aviso: "SIN_INVITACION"`.
* Si Google falla o no responde, se registra un caso `invitacion` para la reconciliación. Antes de reintentar se comprueba si el correo ya es asistente, así no se duplica la invitación.
* Al cancelar, el evento se elimina con `sendUpdates=all`: el invitado recibe la cancelación y no queda ninguna invitación activa ligada a la cita.
* El correo no aparece en las respuestas, los registros ni los casos de reconciliación.
* Cada cita tiene un solo invitado: la invitación reemplaza la lista de asistentes del evento por el correo del cliente. Si alguien agrega otro asistente a mano en Calendar, una nueva invitación o la reconciliación lo quitarán.

### Evidencia con la cuenta de prueba

Resultado de la prueba del 20 de diciembre: [evidencias/oauth-prueba-real.md](evidencias/oauth-prueba-real.md).


1. Con un token de cliente (`token_prueba cliente --cliente-id 15`), llamar `agendar_cita` desde Inspector. La respuesta debe traer `invitacion.estado: "enviada"`.
2. En el buzón de prueba, capturar la invitación recibida. En el calendario de la sucursal, capturar el evento único con su asistente y el recordatorio configurado.
3. Para probar que no hay duplicados, repetir la invitación del mismo evento: con un caso `invitacion` abierto (por ejemplo, desconectando la red al reservar) ejecutar la reconciliación dos veces y comprobar que el buzón recibe una sola invitación.
4. Llamar `cancelar_cita` y capturar el aviso de cancelación en el buzón y el evento eliminado.
5. Ocultar en todas las capturas el correo, los IDs de calendario y los tokens.

## 4. Reconciliación con Google

Cuando Calendar responde con timeout o falla un `COMMIT` después de tocar Calendar, el servidor guarda el caso en `agenda.reconciliacion_calendar` (sección 8 del contrato). El comando los revisa con `events.get` y deja coherentes la base y Calendar:

```bash
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env exec citas-mcp python -m servers.citas.reconciliar --listar
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env exec citas-mcp python -m servers.citas.reconciliar
```

* Usa el rol `robotin_citas_reconciliador`: ve todas las citas, pero solo cambia `estado` y marca los casos resueltos.
* Los casos `invitacion` invitan al cliente solo si la cita sigue confirmada y el correo aún no figura como asistente.
* Si Calendar sigue caído, el caso queda abierto y el comando termina con código `1`. Se puede programar cada pocos minutos.

## 5. Prueba con MCP Inspector

```bash
export ROBOTIN_JWT_SECRET='<secreto local>'
TOKEN=$(python -m servers.citas.token_prueba cliente --cliente-id 15)
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8005/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --header "Origin: http://pc4-david.tailnet.example:8501" \
  --method tools/list
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8005/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --header "Origin: http://pc4-david.tailnet.example:8501" \
  --method tools/call --tool-name consultar_disponibilidad \
  --tool-arg servicio=presion --tool-arg sucursal=1 --tool-arg fecha=2026-12-28
```

El paquete oficial actual de `db/citas/paquete/02_datos_ejemplo.sql` usa los IDs `presion`, `glucosa`, `asesoria` y `vacunacion`; vacunación solo aplica a sucursales 1 y 3. Para PC4, llama a `listar_servicios` antes de consultar disponibilidad y verifica si se devuelve `2026-12-28T10:00:00-06:00`; si no, registra el horario ocupado y usa uno que el MCP haya devuelto. La herramienta recibe la fecha `2026-12-28`; la hora se compara con sus `espacios` de respuesta. Mantén la prueba en lectura porque el modo OAuth envía invitaciones al confirmar.

* `Origin` debe ser uno de `ALLOWED_ORIGINS`; si no, la respuesta es 403. Sin token o con un token vencido, 401. El token dura 5 minutos.
* Para la interfaz gráfica: `npx @modelcontextprotocol/inspector`, transporte *Streamable HTTP*, URL `http://127.0.0.1:8005/mcp` y los dos encabezados anteriores.
* La evidencia ya fusionada en [`evidencias/inspector-cli-salida.txt`](evidencias/inspector-cli-salida.txt) (tokens omitidos, calendario simulado) contiene listas de tools, recursos y prompts por rol, llamadas válidas y casos negativos; [`evidencias/12-citas-cancelada.jpg`](evidencias/12-citas-cancelada.jpg), [`evidencias/13-citas-invitacion.jpg`](evidencias/13-citas-invitacion.jpg) y [`evidencias/oauth-prueba-real.md`](evidencias/oauth-prueba-real.md) conservan evidencia de Calendar. La salida de Inspector usa el catálogo anterior (`toma_presion`, `consulta_nutricion`), así que se conserva como histórica y no se atribuye al paquete actual. No hace falta volver a pedir evidencia general; queda pendiente actualizar la llamada de lectura remota con los IDs oficiales actuales.
* Recorrido sugerido para la evidencia: `listar_servicios` → `consultar_disponibilidad` → `agendar_cita` → `mis_citas` → `cancelar_cita` con el cliente 15. Repetir con un token de farmacéutico de otra sucursal (`FORBIDDEN_SCOPE`) y de gerente (`FORBIDDEN_ROLE` al escribir). En las capturas, ocultar el token, los IDs de calendario y los correos.

## 6. Pruebas

```bash
python -m unittest discover -s tests -p "test_citas_*.py"          # sin base: corre lo puro y omite lo demás
docker run -d --name citas-test-pg -e POSTGRES_PASSWORD=solo-pruebas -p 127.0.0.1:55434:5432 postgres:16
CITAS_TEST_ADMIN_URL=postgresql://postgres:solo-pruebas@127.0.0.1:55434/postgres \
  python -m unittest discover -s tests -p "test_citas_*.py"
```

Cada clase crea una base aislada `citas_test_<hex>` con el esquema sustituto de [tests/fixtures/citas_db/](../../tests/fixtures/citas_db/) y `db/citas.sql`, y la elimina al terminar. CI ejecuta lo mismo con un servicio `postgres:16` ([.github/workflows/citas.yml](../../.github/workflows/citas.yml)) y el calendario simulado.

| Archivo | Cubre |
| --- | --- |
| `test_citas_db.py` | Permisos mínimos de `robotin_citas`, RLS por rol, exclusión con concurrencia e idempotencia de `citas.sql`. |
| `test_citas_lectura.py` | Catálogo, disponibilidad (citas y `freebusy`), validaciones, agenda por rol, 401/403 por HTTP, recursos y prompts. |
| `test_citas_escritura.py` | Reserva, vecinas y traslapes, `cliente_id` ajeno, concurrencia, plazos, asistencia, reversos por fallos de Calendar, `COMMIT` fallido, comando de reconciliación y escrituras por MCP con JWT. |
| `test_citas_google.py` | Adaptador real con respuestas HTTP simuladas: `freebusy`, alta idempotente (409), 404/410, timeouts y errores sin detalles. |
| `test_citas_tiempo.py` | Fechas e intervalos `[inicio, fin)`, configuración y claims por rol. |
