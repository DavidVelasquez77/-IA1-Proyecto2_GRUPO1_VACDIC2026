# Arquitectura distribuida y red de Robotín

## Despliegue por computadora

| Equipo | Componentes | Puertos del host | Responsable |
| --- | --- | --- | --- |
| PC1 · Gahel | MCP Medicina, MCP Soporte | 8001, 8002 | Gahel · integrante 1 |
| PC2 · Diego | MCP Marketing, MCP Base de datos, PostgreSQL Farmacia | 8003, 8004, 5433 | Diego · integrante 2 |
| PC3 · Bruce | MCP Citas, PostgreSQL Citas | 8005, 5434 | Bruce · integrante 3 |
| PC4 · David | Robotín (Streamlit) | 8501 | David · integrante 4 |

Los cinco MCP usan Streamable HTTP en `/mcp`. Los puertos PostgreSQL del host se publican como 5433 y 5434; dentro de los contenedores conservan 5432. Los números de puerto son los acordados por el grupo. El mapa editable para Robotín está en [`contracts/servers.yaml`](../contracts/servers.yaml).

## Solicitud, respuesta y fallo

![Secuencia de una reserva con login y confirmación](diagramas/07-secuencia-reserva.png)

El flujo general cubre consultas a las cinco tarjetas. Robotín emite el JWT después del login y filtra capacidades por rol antes de llamar al servidor seleccionado. Si la capacidad modifica datos, la confirmación precede a la llamada de escritura. Si la persona cancela, Robotín descarta la acción. Una desconexión de una tarjeta no impide usar las demás.


El login es la única lectura directa de Robotín a PostgreSQL Farmacia y usa el usuario restringido `robotin_auth`. Las consultas de negocio de Robotín pasan por la tarjeta MCP Base de datos. Medicina y Marketing tampoco acceden directamente a esa base: la consultan por MCP Base de datos con sus tokens de servicio. Citas persiste en su base PostgreSQL propia; una escritura confirmada en Citas también coordina Calendar según el contrato de esa tarjeta.

## Tailscale y URLs

David administra la red privada del Grupo 1 desde PC4. Cada integrante entra con su propia cuenta, registra su computadora y comunica a David el nombre MagicDNS que aparece después de seleccionar la red del Grupo 1 en el cliente de Tailscale. Un nombre de otra red no sirve para las pruebas entre las PC del grupo. PC4 verifica primero que el equipo aparezca conectado y luego comprueba únicamente los puertos acordados para sus servicios.

1. Cada integrante instala Tailscale e inicia sesión en el tailnet privado del grupo. El dueño anuncia en su computadora el puerto de su servicio; el firewall permite esos puertos solo en la interfaz/red privada. No se publican puertos en Internet.
2. Cada servicio MCP escucha en la interfaz de red accesible por el tailnet, no solo en `localhost`, y sirve `/mcp` por Streamable HTTP.
3. Robotín carga las cinco URLs desde `contracts/servers.yaml`. Cada valor de `*_MCP_URL` se define en el entorno de PC4 con el hostname MagicDNS que Tailscale muestra para esa computadora. `contracts/.env.example` trae hosts de ejemplo reservados y no reales; reemplazarlos antes de conectar. No se guardan direcciones privadas concretas, contraseñas ni tokens reales.
4. El servicio de cada PC puede probarse localmente contra `localhost:<puerto>/mcp`; Robotín distribuido usa el nombre Tailscale del host. La URL de PostgreSQL se configura aparte y solo la consumen los servidores propietarios; el cliente Robotín llega a Farmacia directamente solo durante login.

En el Compose de PC4, cada variable `*_MCP_URL` se puede cambiar de manera independiente. Los valores del `.env.example` de Robotín apuntan a los simuladores de la red del Compose. Para sustituir una tarjeta, use el hostname MagicDNS del dueño, el puerto acordado y `/mcp`; por ejemplo, `BASE_DATOS_MCP_URL=http://<magicdns-pc2>:8004/mcp`. Las demás pueden permanecer en sus nombres de servicio simulados. `contracts/servers.yaml` conserva las referencias `${VARIABLE}` y no requiere editarse por entorno.

Para validar y levantar PC4 en PowerShell:

```powershell
$envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
docker compose --env-file $envFile -f robotin/compose.pc4.yml config -q
docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d --build
docker compose --env-file $envFile -f robotin/compose.pc4.yml ps
```

El archivo local define cada destino y los secretos de runtime; no se versiona ni se copia a la imagen. Para un endpoint real, configure también `ROBOTIN_ORIGIN` con el origen de la interfaz PC4 y pida al dueño que lo agregue a la allowlist. `ROBOTIN_AUTH_DSN` debe apuntar a la copia autorizada de Farmacia en el puerto `5433` con la identidad `robotin_auth`; la conexión directa solo recupera credenciales para login. Las consultas de negocio se hacen por MCP Base de datos. Si una URL configurada falla, Robotín muestra esa tarjeta como caída y no intenta su simulador; las otras tarjetas siguen usando su propia URL.

| Variable | Ejemplo ficticio | Uso |
| --- | --- | --- |
| `MEDICINA_MCP_URL` | `http://pc1-gahel.tailnet.example:8001/mcp` | PC1 · Medicina |
| `SOPORTE_MCP_URL` | `http://pc1-gahel.tailnet.example:8002/mcp` | PC1 · Soporte |
| `MARKETING_MCP_URL` | `http://pc2-diego.tailnet.example:8003/mcp` | PC2 · Marketing |
| `BASE_DATOS_MCP_URL` | `http://pc2-diego.tailnet.example:8004/mcp` | PC2 · Base de datos |
| `CITAS_MCP_URL` | `http://pc3-bruce.tailnet.example:8005/mcp` | PC3 · Citas |
| `ROBOTIN_URL` | `http://pc4-david.tailnet.example:8501` | Interfaz de Robotín |

El archivo `.env.example` define también nombres de origen ficticios. Los secretos JWT, credenciales PostgreSQL y credenciales Google se inyectan localmente; el ejemplo no contiene credenciales utilizables.

## Fallos y límites

Robotín registra estado por tarjeta y conserva el código HTTP que expone el transporte. Clasifica `401` como rechazo de autenticación. Para `403`, extrae solo códigos JSON reconocidos: `ORIGIN_REQUIRED`, `ORIGIN_NOT_ALLOWED` u `ORIGIN_REJECTED` se clasifican como origen no autorizado; `FORBIDDEN_ROLE`, como rechazo por rol. Si el cuerpo no trae uno de esos códigos, el resultado es acceso denegado genérico. En todos los casos conserva `http_status=403`. Los timeout se clasifican como `timeout` y los fallos de conexión como tarjeta indisponible. La captura se instala como hook HTTP antes de que el SDK MCP convierta respuestas no exitosas en errores JSON-RPC; no se analizan mensajes de excepción ni se guardan cuerpos de error. La interfaz muestra el status HTTP cuando existe.

Un timeout o desconexión deja esa tarjeta fuera de servicio y permite usar las demás. La interfaz informa la limitación y no convierte una llamada fallida en una respuesta exitosa. Para escrituras, un resultado de red incierto no debe reintentarse automáticamente porque podría duplicar el efecto; el reintento y la idempotencia quedan sujetos al contrato del servidor. La política común de timeout y reintentos debe acordarse con los responsables de las tarjetas.

## Lista reproducible para completar la integración desde PC4

Use un archivo local de entorno, cuentas ficticias, datos de prueba aislados y el origen exacto que el responsable haya agregado a `ALLOWED_ORIGINS`. En cada caso deje solo una URL efectiva para esa tarjeta: apunte su variable al host MagicDNS de prueba o al servicio simulado, sin cambiar las otras variables. Los nombres y argumentos de la columna de llamada están en `contracts/roles.yaml` y los negativos deben rechazarse tanto en Robotín como en el servidor cuando el contrato lo exige.

| Tarjeta | URL de PC4 | Caso permitido para comprobar | Caso negativo reproducible |
| --- | --- | --- | --- |
| Medicina · Gahel | `${MEDICINA_MCP_URL}` · `http://<pc1-magicdns>:8001/mcp` | `farmaceutico` → `verificar_interacciones` con medicamentos de prueba | `cliente` intenta descubrir o invocar `medicina`; Robotín y el servidor deben denegar el acceso |
| Soporte · Gahel | `${SOPORTE_MCP_URL}` · `http://<pc1-magicdns>:8002/mcp` | `cliente` → `buscar_producto` con consulta ficticia | `cliente` → `reindexar_catalogo`; debe denegarse por rol |
| Marketing · Diego | `${MARKETING_MCP_URL}` · `http://<pc2-magicdns>:8003/mcp` | `cliente` → `productos_relacionados` con producto de fixture | `cliente` → `segmentar_clientes`; debe denegarse por rol |
| Base de datos · Diego | `${BASE_DATOS_MCP_URL}` · `http://<pc2-magicdns>:8004/mcp` | `cliente` → `consultar` sobre `vw_catalogo_publico` | `cliente` → `explicar_consulta`; Robotín debe bloquearla por matriz de capacidades. Este caso no comprueba los permisos de datos de ventas. |
| Citas · Bruce | `${CITAS_MCP_URL}` · `http://<pc3-magicdns>:8005/mcp` | `cliente` → `consultar_disponibilidad` para servicio y sucursal ficticios | `gerente` → `agendar_cita`; debe denegarse por rol antes de invocar |

Ejecute los casos permitidos y negativos de forma independiente por tarjeta y registre URL sin credenciales, rol, nombre de capacidad, resultado y status HTTP. No guarde tokens ni inclúyalos en trazas. Complete además esta secuencia de integración:

### Base de datos: capacidad `explicar_consulta` y alcance de ventas

Son dos verificaciones distintas. `explicar_consulta` está reservada a `gerente`: cuando la intenta un `cliente`, Robotín debe denegarla por `roles.yaml` antes de llamar al MCP. Esa denegación solo demuestra el filtro de capacidad.

Para comprobar los permisos de datos, use otra llamada con `cliente`, esta vez a `consultar`, que sí está permitida para ese rol. En una copia desechable de Farmacia, cree dos cuentas y ventas ficticias para `cliente_id` `990001` y `990002`. Inicie sesión como cada cuenta con `robotin_auth`; como control, confirme que ambas pueden consultar `vw_catalogo_publico`. Después, con cada sesión, use `consultar` con esta consulta:

```sql
SELECT venta_id, cliente_id, total
FROM farmacia.vw_ventas_resumen
WHERE cliente_id IN (990001, 990002)
ORDER BY venta_id
```

PostgreSQL debe denegar la relación al pool `robotin_cliente` (privilegio `42501`); el servidor debe devolver un error MCP sanitizado sin filas ni datos de ventas. No confunda una respuesta vacía con una denegación. El contrato bloquea la vista de ventas para todo cliente, incluso para sus propias ventas. No use datos ni credenciales reales.

### Preparar cada cambio de destino desde PC4

1. Pida al responsable el MagicDNS vigente y la confirmación de que el proceso escucha en el puerto acordado. Use `tailscale status` y `tailscale ping <magicdns-confirmado>` para comprobar la ruta; no reutilice un hostname de ejemplo como si fuera real.
2. Edite el archivo local `%LOCALAPPDATA%\Robotin\issue12.env`. Cambie solo la variable de la tarjeta que se está probando, por ejemplo `BASE_DATOS_MCP_URL=http://<magicdns-confirmado>:8004/mcp`; mantenga las otras cuatro en sus nombres de servicio de Compose. `contracts/servers.yaml` no cambia. Al terminar la tarjeta, restaure su variable a la URL del simulador antes de pasar a otra.
3. Mantenga `ROBOTIN_ORIGIN` igual al origen efectivo de la UI de PC4. Pida a cada responsable que permita ese origen exacto en `ALLOWED_ORIGINS` antes de conectar. En el entorno aislado, compruebe una petición con el origen permitido y otra con un origen ficticio no permitido: la segunda debe conservar HTTP 403 y categoría `origen_no_autorizado`. Un 403 con `FORBIDDEN_ROLE` debe quedar como `rechazo_por_rol`; otro 403, como `acceso_denegado`. La traza solo conserva status y categoría.
4. Valide cada edición y reinicie Robotín sin reconstruir la imagen:

   ```powershell
   $envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
   docker compose --env-file $envFile -f robotin/compose.pc4.yml config -q
   docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d
   docker compose --env-file $envFile -f robotin/compose.pc4.yml ps
   ```

   Confirme en el panel de Robotín que la tarjeta elegida usa su endpoint y aparece en línea. Si falla, registre el status y la categoría y confirme que las otras tarjetas siguen disponibles. La URL real se queda en el archivo local; no copie el hostname privado a este documento.

### Orden de ejecución, evidencia y estado

| Orden | Responsable y variables locales que cambia | Recorrido y resultado esperado | Evidencia mínima, sin secretos ni datos reales | Estado remoto |
| --- | --- | --- | --- | --- |
| 1 | **Diego · PC2:** `ROBOTIN_AUTH_DSN` y `BASE_DATOS_MCP_URL` | Contra la Farmacia de prueba en `5433`, iniciar sesión con `robotin_auth`; como `cliente`, hacer una lectura permitida con `consultar` y la denegación de ventas documentada arriba. Comprobar también que `explicar_consulta` se bloquea antes del MCP por matriz. | Fecha, rol ficticio, tarjeta/capacidad, lectura exitosa, denegación de ventas sin filas y status/categoría observados. | **Verificado desde PC4** |
| 2 | **Diego · PC2:** `MARKETING_MCP_URL` | `cliente` → `productos_relacionados` permitido; `cliente` → `segmentar_clientes` denegado. Usar el endpoint activo de PC2 en la red del Grupo 1. | Fecha, rol, capacidad permitida/denegada, status/categoría y nota de qué endpoint se alcanzó. No guardar el resultado RFM ni datos de clientes. | **Verificado desde PC4** |
| 3 | **Gahel · PC1:** `MEDICINA_MCP_URL` y `SOPORTE_MCP_URL` (una a la vez) | En cada endpoint, descubrir capacidades y hacer llamadas de lectura. Medicina usa `farmaceutico` → `revisar_existencias`; Soporte usa `cliente` → `buscar_producto` y `consultar_politica`. Se comprobó además el rechazo de un origen ficticio en ambos servicios. | Evidencia del 21-12-2026: HTTP 200 en ambos `/healthz`; `/mcp` rechazó peticiones sin token con 401; descubrimiento MCP autenticado y llamadas de lectura válidas; origen distinto rechazado con HTTP 403 `origen_no_autorizado`. | **Verificado desde PC4** |
| 4 | **Gahel + Diego · PC1 y PC2:** `MEDICINA_MCP_URL` y `BASE_DATOS_MCP_URL` | Con ambos servidores reales disponibles a la vez, usar `farmaceutico` → `medicina.revisar_existencias`. Se encontró Acetaminofén en Zona 10 con 78 unidades en `farmacia.vw_inventario_vigente`, lo que confirma el recorrido de inventario remoto. | Evidencia del 21-12-2026: la respuesta incluyó una fila vigente, producto 3, sucursal 2 y 78 unidades. No se guardaron tokens ni datos de clientes. | **Verificado desde PC4** |
| 5 | **Bruce · PC3:** `CITAS_MCP_URL` | En la instancia activa con Calendar OAuth real: descubrir capacidades y, como cliente, consultar servicios/disponibilidad. La invitación, confirmación y cancelación modifican Calendar y requieren autorización explícita antes de ejecutar una prueba de escritura. `gerente` → `agendar_cita` debe denegarse. | La consulta de disponibilidad para el cliente de prueba 15, servicio `toma_presion`, sucursal 1 y el horario indicado por Bruce respondió disponible. Sin reserva ni correo enviados por esta revisión. | **Parcial: lectura verificada; escritura pendiente** |
| 6 | **Todos · PC1–PC4:** una `*_MCP_URL` por ensayo | Repetir descubrimiento, llamada permitida y negativa de las cinco tarjetas. En una instancia de prueba, cerrar temporalmente una tarjeta y confirmar que una segunda sigue respondiendo; restaurar la URL y verificar recuperación. Revisar los tres roles y que las escrituras solo ocurran tras confirmación explícita. | Una fila por tarjeta/rol/escenario: estado inicial, fallo forzado, status/categoría, tarjeta que siguió operativa y recuperación. Sin cuerpos MCP, secretos, tokens ni datos reales. | **Pendiente** |

Anota los resultados en la sección de evidencia del issue #13 o en un artefacto de revisión sanitizado y enlazable. Conserva las URL reales solo en la configuración privada de PC4. No cambies ningún estado de esta tabla a aprobado antes de ejecutar el recorrido remoto correspondiente.

Registre endpoint, identidad ficticia, permiso positivo, permiso negativo y resultado de cada paso. Si un host o cuenta no está disponible, deje ese paso como pendiente del responsable; no lo convierta en un resultado aprobado a partir de un simulador.

## Evidencia de integración incremental

El inventario del repositorio se revisa sobre la base de esta rama (`origin/main`, actualizada antes del trabajo). Una implementación fusionada no demuestra que su URL de red esté activa. Los resultados de HTTP de la tabla son ensayos contra simuladores ejecutados en PC4 y no se presentan como pruebas de servidores reales.

| Tarjeta | Responsable | Implementación en `origin/main` | Ensayo local por Streamable HTTP | Estado real por Tailscale y pendiente |
| --- | --- | --- | --- | --- |
| Medicina | Gahel · PC1 | Código #5 y adaptador de inventario #9 fusionados (PR #49 y #55) | Farmacéutico: `verificar_interacciones` con JWT de prueba; lista filtrada por rol | PC4 por Tailscale, 21-12-2026: descubrimiento MCP, origen autorizado, rechazo de origen no autorizado y `revisar_existencias` real. Acetaminofén en Zona 10 devolvió 78 unidades desde `vw_inventario_vigente` mediante el adaptador MCP a Base de datos. |
| Soporte | Gahel · PC1 | Código #6 fusionado mediante PR #54 | Cliente: `buscar_producto` con JWT de prueba; lista filtrada por rol | PC4 por Tailscale, 21-12-2026: descubrimiento MCP, `buscar_producto` devolvió coincidencias del catálogo y `consultar_politica` citó `02_devoluciones.md`; origen ficticio rechazado con 403. |
| Marketing | Diego · PC2 | Código #10 fusionado mediante PR #50 | Cliente: `productos_relacionados` con JWT de prueba; lista filtrada por rol | PC4 por Tailscale: descubrimiento y `productos_relacionados` con los tres roles; Robotín denegó `segmentar_clientes` al cliente. Las pruebas usaron los artefactos de demostración. |
| Base de datos | Diego · PC2 | Código #8 fusionado; requiere Farmacia y su configuración de roles para datos reales | Cliente, farmacéutico y gerente: `listar_vistas` por Gateway HTTP; Robotín deniega `explicar_consulta` a cliente y farmacéutico según la matriz. El mock no prueba permisos PostgreSQL ni acceso a ventas. | PC4 por Tailscale: login con los tres roles vía `vw_auth_usuarios`, lectura del catálogo autorizada y ventas denegadas al cliente. Robotín bloqueó `explicar_consulta` por matriz. |
| Citas | Bruce · PC3 | Código #11 fusionado; Calendar puede usar modo simulado en su servidor | Cliente, farmacéutico y gerente: `listar_servicios` por Gateway HTTP; `agendar_cita` denegada a gerente. No se hizo una escritura. | PC4 por Tailscale: la disponibilidad consultada para cliente de prueba 15, `toma_presion`, sucursal 1 y `2026-12-28T10:00:00-06:00` respondió disponible. Calendar está configurado con OAuth e invitaciones reales. No se creó ni canceló una reserva en esta revisión. |

Las pruebas HTTP contra los cinco simuladores rechazaron JWT inválido con 401 y un origen no permitido con 403.

PC4, PC1 y PC2 quedaron conectados a la red privada del Grupo 1. PC1 dejó activos Medicina y Soporte, y PC2 dejó activos Base de datos, Marketing y Farmacia de prueba. El 21-12-2026 se comprobaron desde PC4 las dos tarjetas de PC1 y el recorrido Medicina → Base de datos. PC3 ya informó su endpoint activo y una disponibilidad real fue consultada desde PC4; sigue pendiente una prueba de escritura porque Calendar envía invitaciones reales.

Prueba adicional desde PC4 con el servidor real de Medicina en Docker local, publicado únicamente en loopback y con el adaptador de inventario en modo fixture. Robotín descubrió y ejecutó `verificar_interacciones` con argumentos ficticios para farmacéutico y gerente. Para cliente, Robotín mostró `sin_acceso`. Esta prueba de compatibilidad local queda separada de la verificación en PC1 y del recorrido hacia el inventario real.

En PC4 también pasaron las 89 pruebas de Citas con PostgreSQL 16 en un contenedor temporal y calendario simulado. Esa suite corrió localmente. El endpoint remoto de PC3 respondió a una consulta de disponibilidad para el cliente ficticio 15, `toma_presion`, sucursal 1 y el horario de prueba. No se creó ni canceló una reserva desde Robotín porque Calendar OAuth enviaría invitaciones reales.

### Evidencia desde PC4 con PC2 · 20 de diciembre de 2026

Se resolvió PC2 en la red privada. Ambos MCP respondieron HTTP 200 en salud y HTTP 401 sin token. El rol PostgreSQL `robotin_auth` pudo contar las cinco cuentas ficticias de `vw_auth_usuarios` y PostgreSQL denegó su consulta directa a ventas con `42501`. El cliente Robotín autenticó una cuenta ficticia por rol, descubrió ambas tarjetas por Streamable HTTP y ejecutó una lectura de catálogo y `productos_relacionados`. Para cliente, `consultar` sobre `vw_ventas_resumen` devolvió un error MCP sin datos. Robotín bloqueó `explicar_consulta` y `segmentar_clientes` para ese rol.

### Evidencia desde PC4 con PC1 · 21 de diciembre de 2026

Medicina y Soporte respondieron HTTP 200 en `/healthz`. `/mcp` devolvió HTTP 401 sin token. Se descubrieron capacidades de ambos servicios por Streamable HTTP con un JWT de prueba firmado con la llave compartida y el `Origin` autorizado de PC4. En ambos endpoints, un origen ficticio no permitido recibió HTTP 403 y Robotín lo clasificó como `origen_no_autorizado`.

Como farmacéutico de prueba con sucursal 1, `medicina.revisar_existencias` consultó Acetaminofén en Zona 10 y devolvió una fila vigente de `farmacia.vw_inventario_vigente` con 78 unidades. El adaptador de Medicina usa el MCP de Base de datos para esa vista, así que la consulta confirmó el recorrido PC4 → Medicina en PC1 → Base de datos en PC2. Como cliente de prueba 15, `soporte.buscar_producto` encontró Acetaminofén en `catalogo.csv`, y `soporte.consultar_politica` respondió con cita a `02_devoluciones.md`.

Estas llamadas usaron identidades JWT de prueba firmadas desde PC4, no un inicio de sesión por la interfaz de Robotín. No se ejecutaron escrituras ni se incluyeron secretos en la evidencia. El cliente JWT local emitió una advertencia porque la llave compartida actual es menor a 32 bytes; se recomienda rotarla por una aleatoria de al menos 32 bytes en todos los servicios antes de la demostración.
