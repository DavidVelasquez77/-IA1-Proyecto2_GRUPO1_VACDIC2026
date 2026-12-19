# Servidor MCP de Citas (PC3 · Bruce)

Implementa [contracts/citas.md](../../contracts/citas.md): 7 tools, 3 recursos o plantillas y 2 prompts con el SDK oficial de MCP para Python, PostgreSQL 16 con RLS y Google Calendar. Usa Streamable HTTP en `http://<pc3>:8005/mcp`.

| Módulo | Responsabilidad |
| --- | --- |
| `auth.py` | JWT HS256 (`iss=robotin`, `exp`, claims por rol) y `Origin`. Responde 401 o 403 sin detalles internos. |
| `servicio.py` | Reglas de agenda, validaciones en el orden del contrato y manejo de fallos de Calendar. |
| `repositorio.py` | `psycopg` con el usuario `robotin_citas`. Fija los claims con `set_config` y usa el lock por sucursal y día. |
| `calendario.py` / `calendario_google.py` | Calendario simulado (pruebas y CI) y adaptador real con cuenta de servicio. |
| `server.py` | Registro MCP. Los errores vuelven con `isError: true` y el cuerpo de la sección 9 del contrato. |
| [db/citas.sql](../../db/citas.sql) | `btree_gist`, rol de aplicación, exclusión de traslapes, RLS y tabla de reconciliación. |

## 1. Levantar en PC3 con Docker

Requisitos: Docker, la carpeta `citas/` del paquete `base_datos_robotin_Calificación` y el secreto JWT compartido por el grupo.

```bash
cp servers/citas/.env.example servers/citas/.env      # completar valores locales; .env no se versiona
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env up -d --build
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env logs citas-mcp
```

* En el primer arranque del volumen se aplican `01_esquema.sql` y `02_datos_ejemplo.sql` del paquete, después `db/citas.sql` y la clave de `robotin_citas`. Si existe `03_verificar.sql`, también se ejecuta.
* PostgreSQL queda en `127.0.0.1:5434`. Para recargar desde cero: `docker compose ... down -v` (borra el volumen de Citas).
* Si el paquete trae otro dominio de `agenda.cita.estado` o columnas distintas, ajustar `db/citas.sql` y el contrato en el mismo PR.

## 2. Calendarios de prueba

1. En el proyecto de Google Cloud del grupo, habilitar *Google Calendar API* y crear una cuenta de servicio. Descargar su JSON **fuera del repositorio**.
2. Crear al menos dos calendarios de prueba (uno por sucursal) y compartir cada uno con el correo de la cuenta de servicio con permiso *Hacer cambios en eventos*.
3. Guardar el ID de cada calendario en `agenda.horario_atencion.calendario_google` de la base local. Por ejemplo, con `psql` como administrador: `UPDATE agenda.horario_atencion SET calendario_google = '<id>' WHERE sucursal_id = 1;`. Los IDs reales nunca se versionan.
4. En `servers/citas/.env`: `CITAS_CALENDAR_MODE=google` y `CITAS_GOOGLE_CREDENTIALS_HOST=<ruta del JSON>`. Reiniciar `citas-mcp`.
5. El contenedor corre con el usuario sin privilegios uid `10001`. El JSON montado debe poder leerlo ese usuario, por ejemplo con `chmod 640` y grupo `10001`, o con `chmod 644` si la carpeta del host ya está protegida. Si no, el modo `google` falla al arrancar.

Sin esa configuración el servidor arranca con el calendario simulado (`CITAS_CALENDAR_MODE=simulado`), sin bloques ocupados.

## 3. Reconciliación con Google

Cuando Calendar responde con timeout o falla un `COMMIT` después de tocar Calendar, el servidor guarda el caso en `agenda.reconciliacion_calendar` (sección 8 del contrato). El comando los revisa con `events.get` y deja coherentes la base y Calendar:

```bash
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env exec citas-mcp python -m servers.citas.reconciliar --listar
docker compose -f servers/citas/compose.yaml --env-file servers/citas/.env exec citas-mcp python -m servers.citas.reconciliar
```

* Usa el rol `robotin_citas_reconciliador`: ve todas las citas, pero solo cambia `estado` y marca los casos resueltos.
* Si Calendar sigue caído, el caso queda abierto y el comando termina con código `1`. Se puede programar cada pocos minutos.

## 4. Prueba con MCP Inspector

```bash
export ROBOTIN_JWT_SECRET='<secreto local>'
TOKEN=$(python -m servers.citas.token_prueba cliente --cliente-id 15)
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8005/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --header "Origin: http://pc4-david.tailnet.example:8501" \
  --method tools/list
npx @modelcontextprotocol/inspector --cli http://127.0.0.1:8005/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --header "Origin: http://pc4-david.tailnet.example:8501" \
  --method tools/call --tool-name consultar_disponibilidad \
  --tool-arg servicio=toma_presion --tool-arg sucursal=1 --tool-arg fecha=2026-12-22
```

* `Origin` debe ser uno de `ALLOWED_ORIGINS`; si no, la respuesta es 403. Sin token o con un token vencido, 401. El token dura 5 minutos.
* Para la interfaz gráfica: `npx @modelcontextprotocol/inspector`, transporte *Streamable HTTP*, URL `http://127.0.0.1:8005/mcp` y los dos encabezados anteriores.
* Recorrido sugerido para la evidencia: `listar_servicios` → `consultar_disponibilidad` → `agendar_cita` → `mis_citas` → `cancelar_cita` con el cliente 15. Repetir con un token de farmacéutico de otra sucursal (`FORBIDDEN_SCOPE`) y de gerente (`FORBIDDEN_ROLE` al escribir). En las capturas, ocultar el token, los IDs de calendario y los correos.

## 5. Pruebas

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
