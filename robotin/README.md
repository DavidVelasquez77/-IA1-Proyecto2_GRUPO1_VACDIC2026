# Robotín local para issues #12 y #34

## Usar Claude como modelo

Claude es una opción de pago para el agente. La clave se guarda en el archivo privado de entorno de PC4. Abra `%LOCALAPPDATA%\Robotin\issue12.env` y complete `ANTHROPIC_API_KEY` con su clave de la API de Anthropic. Mantenga `ROBOTIN_LLM_PROVIDER=claude` y ajuste `ANTHROPIC_MODEL` si desea otro modelo disponible. La configuración inicial usa `claude-sonnet-5-6`.

Sin clave, Robotín utiliza Ollama y lo indica en la barra lateral. Con la clave, las preguntas y resultados de herramientas incluidos en el contexto se envían a la API de Anthropic. Las llamadas pueden generar costos.

Después de guardar el archivo, desde la raíz del repositorio recree Robotín para cargar el entorno.

```powershell
$envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d --build --no-deps robotin
```

No comparta la clave por el chat ni la agregue a Git. Consulte la [integración de LangChain](https://reference.langchain.com/python/langchain-anthropic/chat_models/ChatAnthropic) y los [modelos disponibles](https://platform.claude.com/docs/en/models/overview).

Esta carpeta contiene el primer cliente ejecutable de Robotín y cinco servidores MCP de demostración. Todo resultado de esos servidores es ficticio. Los simuladores no hacen consultas SQL, no llaman servicios externos y no representan recomendaciones médicas.

## Memoria local de conversación (#34)

Robotín conserva como máximo 50 turnos por cuenta durante 30 días. Ambos límites se pueden cambiar con `ROBOTIN_MEMORY_MAX_TURNS` y `ROBOTIN_MEMORY_RETENTION_DAYS`, con mínimo de un turno y un día. `ROBOTIN_MEMORY_DB_PATH` define la ruta base y `ROBOTIN_MEMORY_DATASET_ID` añade un sufijo estable al nombre del archivo SQLite. La interfaz obtiene el propietario desde la sesión autenticada (`sub` del JWT validado) y el servidor comprueba la propiedad de cada conversación al leer y escribir. El identificador de conversación por sí solo no concede acceso. El `sub` se conserva como dueño de la conversación y cada turno registra el rol y el alcance autenticado (`cliente_id` o `sucursal_id`) para impedir restaurar contenido bajo otro alcance.

Se guardan solamente turnos de texto completados sin llamadas a herramientas ni contexto de recursos o prompts MCP. Si el contexto de una tarjeta llega al agente, los turnos posteriores que conservan ese historial en el contexto del agente también se omiten hasta iniciar otra sesión. El historial excluye mensajes internos, resultados y argumentos de herramientas, solicitudes de escritura pendientes y contenido que parezca incluir credenciales, identificadores directos o datos clínicos. Se redactan patrones comunes de correo, teléfono y JWT. La restauración reconstruye pares de mensajes de usuario y asistente de turnos guardados bajo el mismo rol de la sesión vigente. Al cerrar sesión se limpia el estado de la interfaz, mientras el historial queda disponible para el siguiente inicio de sesión hasta vencer la retención. Una falla de SQLite muestra un aviso y deja continuar el chat en memoria de sesión.

El archivo SQLite contiene texto de conversación y debe protegerse como dato local del usuario. En Windows, el ejemplo local usa como ruta base `C:\Users\TU_USUARIO\AppData\Local\Robotin\memory.sqlite3` y `ROBOTIN_MEMORY_DATASET_ID=farmacia-demostracion-pc4`, que produce `memory.farmacia-demostracion-pc4.sqlite3`. En Compose, la ruta base es `/var/lib/robotin/memory.sqlite3` y el volumen nombrado `robotin_memory` conserva el archivo con el sufijo del conjunto. El volumen de memoria está separado del volumen existente de auditoría. No elimine volúmenes para detener el demo.

## Arquitectura del demo

| Equipo lógico | Responsable | Proceso | Puerto del host |
| --- | --- | --- | ---: |
| PC1 | Gahel | Medicina MCP, Soporte MCP | 8001, 8002 |
| PC2 | Diego | Marketing MCP, Base de datos MCP, PostgreSQL Farmacia | 8003, 8004, 5433 en el mapa general |
| PC3 | Bruce | Citas MCP, PostgreSQL Citas | 8005, 5434 en el mapa general |
| PC4 | David | Cliente Robotín | 8501 |

Cada servidor usa Streamable HTTP en `/mcp`. Los simuladores de este issue escuchan en loopback para el demo local. `contracts/servers.yaml` y `contracts/roles.yaml` son la fuente común de endpoints y capacidades. El cliente descubre herramientas, recursos, plantillas y prompts, y filtra todo según el rol. Los mocks validan JWT y `Origin`; Robotín también bloquea la invocación directa de una capacidad no autorizada. Los servidores reales de Base de datos y Citas ya están en el repositorio con sus controles por rol; sus endpoints remotos aún requieren una prueba desde PC4. La disponibilidad de los otros servidores se registra en la guía del #13.

En la red del grupo, instalen Tailscale en cada PC, autentiquen los equipos en la misma tailnet y permitan los puertos de los procesos en el firewall del host. En `MEDICINA_MCP_URL`, `SOPORTE_MCP_URL`, `MARKETING_MCP_URL`, `BASE_DATOS_MCP_URL` y `CITAS_MCP_URL` pongan las IP `100.x.y.z` o nombres MagicDNS de PC1, PC2 y PC3, siempre con el puerto acordado y `/mcp`. PC4 usa esas URLs al lanzar Robotín. La dirección de Postgres de Farmacia se configura separadamente en `ROBOTIN_AUTH_DSN`.

El login de Robotín consulta directamente el PostgreSQL de Farmacia con el usuario de solo lectura `robotin_auth`. Ese acceso solo recupera la cuenta y su hash bcrypt para verificar la contraseña. Después, Robotín emite JWT HS256 con `iss=robotin`, expiración de cinco minutos, `sub` igual a `usuario_id` en texto y los claims de alcance indicados por el contrato compartido. Las peticiones MCP llevan `Authorization: Bearer ...` y `Origin`. Las consultas de negocio usan la tarjeta MCP Base de datos y su lista de vistas permitidas, no el usuario de login de Farmacia.

```text
Persona -> Robotín / login -> PostgreSQL Farmacia (robotin_auth, SELECT acotado)
                       <- contraseña válida / bcrypt
                 Robotín emite JWT de 5 min y conserva sesión local
Persona -> chat -> LangGraph -> herramientas MCP permitidas para el rol
                            -> tarjeta MCP (JWT + Origin) -> respuesta -> agente
                            -> escritura: solicitud -> pantalla de confirmación
                               -> cancelar: fin, sin llamada MCP
                               -> confirmar explícitamente -> llamada MCP -> resultado

Fallo de red MCP -> timeout/error registrado sin secretos -> aviso seguro en UI
                    sin reintento automático para evitar duplicar escrituras
```

El token de servicio para Medicina y Marketing es externo a este cliente y no se debe confundir con el JWT de usuario. Su formato, emisor, claims, obtención, rotación y validación deben acordarse con los responsables de esas tarjetas. Este demo únicamente implementa el JWT de usuario descrito en los contratos actuales.

## Descubrimiento MCP y trazas

Al iniciar sesión, Robotín descubre las herramientas, los recursos, las plantillas y los prompts que ofrecen las tarjetas del rol. `contracts/roles.yaml` define los permisos. Antes de entregar una herramienta al agente, el cliente comprueba que esté publicada por la tarjeta, permitida para el rol y registrada en `robotin/tool_catalog.json`. Ese catálogo define los esquemas de argumentos que valida el gateway. Al incorporar una herramienta autorizada, se actualizan sus permisos y su esquema local.

El panel **Trazas de herramientas** agrupa las llamadas del chat por turno. Muestra también las consultas de recursos y plantillas, las cargas de prompts y el resultado de las escrituras confirmadas desde la interfaz. Cada evento identifica la tarjeta, la capacidad, los argumentos, el resultado y el tiempo, con los campos sensibles redactados.

La bitácora JSONL registra la pregunta y la respuesta con el mismo identificador de turno, el rol, la fecha, la hora y la longitud del mensaje. Por privacidad, omite el texto de ambos mensajes.

## Preparación local en PC4

Requisitos para esta configuración: Windows con Docker Desktop Compose 2.24.4 o posterior y Python 3.12 o 3.14. El stack de PC4 tiene proyecto, red y puertos propios. Se conecta por el puerto publicado a la copia aislada de Farmacia que se inicia con el overlay de este issue; no monta ni altera el volumen del proyecto base.

1. Cree el entorno virtual e instale las dependencias fijadas:

   ```powershell
   py -3.12 -m venv "$env:LOCALAPPDATA\robotin-issue12-venv"
   & "$env:LOCALAPPDATA\robotin-issue12-venv\Scripts\Activate.ps1"
   python -m pip install -r requirements-robotin.lock.txt
   ```

2. Haga una copia de `robotin/.env.example` como `$env:LOCALAPPDATA\Robotin\issue12.env` y complete credenciales solo en esa copia. Genere el secreto JWT sin imprimirlo en la terminal:

   ```powershell
   New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\Robotin" | Out-Null
   Copy-Item robotin/.env.example "$env:LOCALAPPDATA\Robotin\issue12.env"
   $secret = [Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
   $env:ROBOTIN_JWT_SECRET = $secret
   ```

   Para editar el archivo local, use un editor que no sincronice ni suba secretos. No agregue el `.env` al repositorio. Groq es el proveedor primario y Ollama es el respaldo cuando la llamada a Groq falla. Si no hay `GROQ_API_KEY`, la app usa Ollama directamente. Instale Ollama y descargue el modelo indicado. Para elegirlo de forma directa establezca `ROBOTIN_LLM_PROVIDER=ollama` y `OLLAMA_BASE_URL`.

3. Inicie una copia aislada de PostgreSQL Farmacia usando los SQL y datos de ejemplo del paquete `base_datos_robotin_Calificación`. Reemplace la ruta por la ubicación local de ese paquete:

   ```powershell
   $package = 'C:\ruta\local\base_datos_robotin_Calificación'
   docker compose -p robotin-issue12 -f "$package\farmacia\docker-compose.yml" -f robotin/dev/farmacia-compose.test.yml up -d
   ```

   Si el compose del paquete utiliza otro nombre de servicio, consulte `docker compose ... config --services` y sustituya `farmacia` en el overlay. La imagen ejecuta automáticamente los tres SQL que montan esquema y datos ficticios en un volumen nuevo. Configure un password local para el rol administrador del contenedor mediante `PHARMACY_POSTGRES_PASSWORD` antes de iniciar. El password `postgres` del compose del curso es solo un valor de muestra y no debe usarse fuera de esta base aislada.

   Cree un login de solo lectura para la app. El script prepara `farmacia.vw_auth_usuarios` y retira el acceso directo previo a `usuario_app`. Si ya tenía una copia aislada del demo, vuelva a ejecutar el script para actualizar sus permisos. El password es local y se introduce de forma oculta con `Get-Credential`:

   ```powershell
   $credential = Get-Credential -UserName robotin_auth -Message 'Password local de robotin_auth'
   $authPassword = $credential.GetNetworkCredential().Password
   Get-Content robotin/dev/robotin_auth.sql | docker exec -i robotin-issue12-farmacia psql -U postgres -d farmacia -v "auth_password=$authPassword"
   Remove-Variable authPassword, credential
   ```

   Si la imagen de desarrollo requiere otro usuario administrador, sustitúyalo por el definido en su compose. La aplicación solo recibe el DSN de `robotin_auth`, no el password administrador.

4. Complete en el `.env` local `ROBOTIN_AUTH_DSN` con host `127.0.0.1`, puerto `55433`, base `farmacia`, usuario `robotin_auth` y password local. Ponga las URLs MCP locales en `http://127.0.0.1:8001/mcp` hasta `8005/mcp`. Para que las variables lleguen a las terminales, cárguelas desde el archivo local:

   ```powershell
   $env:ROBOTIN_ENV_FILE = "$env:LOCALAPPDATA\Robotin\issue12.env"
   Get-Content $env:ROBOTIN_ENV_FILE | Where-Object { $_ -match '^\s*[^#=]+=.*$' } | ForEach-Object {
     $name, $value = $_ -split '=', 2
     [Environment]::SetEnvironmentVariable($name, $value, 'Process')
   }
   ```

5. En cinco terminales, active el mismo virtualenv, configure `ROBOTIN_ENV_FILE` y ejecute un proceso por tarjeta:

   ```powershell
   python -m robotin.mocks.server --card medicina
   python -m robotin.mocks.server --card soporte
   python -m robotin.mocks.server --card marketing
   python -m robotin.mocks.server --card base_datos
   python -m robotin.mocks.server --card citas
   ```

6. Inicie la interfaz. Abra `http://localhost:8501`:

   ```powershell
   python -m streamlit run robotin/app.py --server.address 127.0.0.1 --server.port 8501
   ```

   Para contenedorizar Robotín con MCP ejecutados en el host, ejecute `docker build -f robotin/Dockerfile -t robotin-issue12 .` y `docker run --rm -p 127.0.0.1:8501:8501 --env-file "$env:LOCALAPPDATA\Robotin\issue12.env" -e ROBOTIN_AUDIT_LOG=/tmp/robotin-issue12-audit.jsonl robotin-issue12`. En ese modo, configure las cinco URLs como `http://host.docker.internal:<puerto>/mcp` y el DSN con el host gateway. El paso 4 usa `127.0.0.1` porque Robotín corre directamente en Windows. No ejecute a la vez un segundo cliente en el mismo puerto.

### Stack de PC4 con Docker Compose

El Compose de PC4 crea el proyecto independiente `robotin-issue12-pc4` y levanta la interfaz y las cinco tarjetas simuladas en la misma red. Construye una vez la imagen y la reutiliza en los simuladores. Por defecto Robotín usa DNS interno de Compose (`medicina`, `soporte`, `marketing`, `base_datos` y `citas`). Cada URL se puede sobrescribir por separado con su variable `*_MCP_URL` del archivo local de entorno para dirigir esa tarjeta a un servidor real por Tailscale. Los puertos acordados también quedan publicados en `127.0.0.1` para diagnóstico local. La interfaz se publica solo en `127.0.0.1:8501`. `.dockerignore` excluye archivos de entorno locales, secretos, cachés y trazas, y permite incluir `robotin/.env.example` como muestra.

El volumen nombrado `robotin_memory` conserva el archivo SQLite de memoria entre reinicios del cliente. Los límites de retención y turnos se pueden sobrescribir con `ROBOTIN_MEMORY_RETENTION_DAYS` y `ROBOTIN_MEMORY_MAX_TURNS` en el archivo local de entorno. El volumen `robotin_audit` existente continúa separado. Farmacia sigue usando su propio proyecto, contenedor y volumen.

Compose requiere `ROBOTIN_MEMORY_DATASET_ID`. Use `farmacia-demostracion-pc4` para la base aislada del demo y mantenga el mismo valor al reiniciar PC4. Al cargar la base del tutor, cambie `ROBOTIN_AUTH_DSN` para apuntar a esa base y asigne un ID estable distinto, por ejemplo `farmacia-tutor-curso-2026`. Mantenga ese ID para los reinicios de la misma base. Es una etiqueta local, no una credencial, y no se deriva del DSN ni de una contraseña.

Primero complete la copia local del archivo de entorno y siga el paso 3 para iniciar Farmacia con el overlay aislado. La aplicación del stack se conecta a `host.docker.internal:55433`. Mantenga activo el contenedor de Farmacia mientras hace la demo. Después, desde la raíz del repositorio:

```powershell
$envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
docker compose --env-file $envFile -f robotin/compose.pc4.yml config -q
docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d --build
docker compose --env-file $envFile -f robotin/compose.pc4.yml ps
```

El archivo indicado por `--env-file` debe contener las credenciales locales completas; Compose las inyecta al iniciar y el archivo no se copia a la imagen. Para una tarjeta real, sustituya solo su URL, por ejemplo `BASE_DATOS_MCP_URL=http://<magicdns-pc2>:8004/mcp` o `CITAS_MCP_URL=http://<magicdns-pc3>:8005/mcp`. Mantenga las demás URLs en los nombres de servicio para continuar con simuladores. Configure `ROBOTIN_ORIGIN` con el origen real de la UI y agréguelo a la allowlist de cada servidor real. Configure también `ROBOTIN_AUTH_DSN` para la copia autorizada de Farmacia y el usuario `robotin_auth`; este acceso es solo para login. Las consultas de negocio usan Base de datos por MCP.

La URL seleccionada es la única que usa Robotín. Si un servidor real configurado no responde, su tarjeta aparece caída; Robotín no la sustituye por su simulador. Los cinco simuladores pueden seguir levantados para probar las tarjetas que aún no se cambiaron. Use `config -q` para validar la composición sin mostrar sus valores. No use `down -v`: `down` detiene PC4 y conserva los volúmenes de auditoría y memoria. Farmacia sigue bajo su proyecto Compose independiente y conserva su base.

Abra `http://localhost:8501` e inicie sesión con una de las cuentas ficticias. El panel consulta las capacidades autorizadas de las cinco tarjetas. Pruebe un prompt desde “Prompts MCP” y un turno del chat. Para comprobar memoria entre reinicios, haga una pregunta de texto simple sin solicitar una herramienta, cierre PC4 con `docker compose --env-file $envFile -f robotin/compose.pc4.yml down` y vuelva a iniciarlo con el comando `up -d --build` de arriba. Al autenticar la misma cuenta, la conversación permitida vuelve a mostrarse desde `robotin_memory`. El comando `down` conserva los volúmenes de auditoría y memoria. Farmacia y su volumen quedan bajo el proyecto Compose independiente del paso 3.

| Usuario ficticio | Rol |
| --- | --- |
| `gerente` | gerente |
| `farm.zona1`, `farm.zona10` | farmaceutico |
| `cliente15`, `cliente27` | cliente |

Las contraseñas ficticias vigentes están en la tabla de cuentas del README incluido con `base_datos_robotin_Calificación`. Se consultan allí cuando se hace la demostración y se escriben directamente en el campo protegido de Streamlit. No se copian a este repositorio ni a variables que pueda leer el agente. Para crear `robotin_auth`, el paso anterior usa `Get-Credential` para pedir el secreto localmente y no escribe el valor en el archivo SQL.

## Pruebas y alcance

Desde la raíz del repositorio:

```powershell
python scripts/validate_contracts.py
python -m unittest discover -s tests -p "test_robotin*.py" -v
```

El primer comando comprueba la forma del catálogo de endpoints y la matriz de roles compartida. La suite incluye casos del cliente, JWT, controles de capacidad, confirmaciones, trazas, AppTest y clientes MCP Streamable HTTP contra los cinco simuladores del repositorio. Las pruebas de memoria usan SQLite temporal, reloj controlado, dos identidades y sesiones nuevas de AppTest con una instancia nueva del almacén. Usan un modelo determinista y claves JWT ficticias. No requieren Groq, Ollama ni Calendar. `contracts.yml` ejecuta solo las pruebas de contratos con PyYAML. `robotin.yml` instala las dependencias fijadas y ejecuta la suite completa.

Pendiente del #13: cerrar con el equipo los claims, emisor y renovación de los tokens de servicio Medicina y Marketing; Robotín no emite esos tokens entre servidores. Medicina (#5 y #9), Soporte (#6), Marketing (#10), Base de datos (#8) y Citas (#11, con el complemento #31) ya están fusionados en `origin/main`. Desde PC4 se verificaron por Tailscale Base de datos y Marketing en PC2, y Medicina y Soporte en PC1. La consulta de inventario de Medicina encontró 78 unidades de Acetaminofén en Zona 10 a través de `vw_inventario_vigente`. Citas en PC3 respondió disponibilidad para el cliente ficticio 15; la reserva y cancelación por Calendar OAuth siguen sin ejecutarse porque enviarían invitaciones reales. La prueba de Medicina en Docker local con inventario fixture y las 89 pruebas de Citas con PostgreSQL temporal y calendario simulado son evidencia de ejecución local, no de integración por Tailscale. La [guía distribuida](../docs/arquitectura-distribuida.md#lista-reproducible-para-completar-la-integración-desde-pc4) registra la evidencia por PC, las variables por tarjeta y los pasos que permanecen pendientes. Las llamadas recientes usaron JWT de prueba, no inicio de sesión desde la interfaz. El cliente local advierte que la llave compartida actual es menor a 32 bytes; se recomienda reemplazarla por una aleatoria de al menos 32 bytes en todos los servicios antes de la demostración. El paquete `langchain[mcp]` está en beta según la documentación de LangChain, por lo que su API debe revisarse al conectar los servidores reales.
