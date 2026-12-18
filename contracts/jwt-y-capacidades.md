# Contrato inicial de identidad y capacidades

Este documento cruza el alcance del PR2 con los acuerdos del Grupo 1. Es un contrato inicial para desarrollar en paralelo; los pendientes al final requieren revisión de los responsables. Los nombres de tools, resources y prompts y su matriz de roles se copian del PR2. Sus esquemas MCP completos todavía no están publicados.

## Sesiones JWT

- **Emisor:** el backend de Robotín, después de autenticar la cuenta en PostgreSQL Farmacia con el usuario restringido `robotin_auth`. El cliente de interfaz y el modelo de lenguaje no firman ni reciben el secreto.
- **Firma:** HS256. El emisor del token (`iss`) es `robotin`. El token vive cinco minutos; una sesión válida puede solicitar uno nuevo. No se publica un valor de secreto: Robotín y los MCP lo leen de `ROBOTIN_JWT_SECRET` u otro gestor local seguro acordado por el equipo.
- **Claims:** `sub` identifica la cuenta autenticada; `rol` es `cliente`, `farmaceutico` o `gerente`. Cliente lleva `cliente_id`; farmacéutico lleva `sucursal_id`. El claim ajeno al rol no se usa para elevar permisos. Gerente no requiere ninguno de esos dos campos según el contrato inicial.
- **Envío:** Robotín envía a cada MCP `Authorization: Bearer <JWT>` en cada solicitud Streamable HTTP. El token queda en el backend y se excluye de prompts, trazas y errores visibles.
- **Validación:** cada MCP exige token, permite únicamente HS256, verifica firma, `iss=robotin`, expiración y claims requeridos por rol antes de autorizar la operación. Un token ausente, vencido, alterado o con claims inválidos se rechaza con HTTP 401, como establece el PR2. Una operación rechazada no se reintenta como si hubiera sido autorizada.
- **Renovación y nuevo login:** el JWT es un token de acceso de cinco minutos, no la duración completa de la sesión. Si vence mientras Robotín conserva una sesión autenticada vigente, el backend de Robotín emite un JWT nuevo con los claims de esa sesión; el usuario no vuelve a ingresar credenciales solo por ese vencimiento. Si no hay sesión activa, la sesión venció según la política de sesión, el usuario cerró sesión o la sesión fue revocada, Robotín solicita login. Si firma, emisor o claims son inválidos (no solo expirados), Robotín descarta la sesión/token y solicita autenticación de nuevo. La duración de la sesión autenticada y el momento de renovación automática quedan por acordar en #12.
- **Origen:** cada servidor compara el encabezado `Origin` con una lista exacta permitida configurada por ambiente (por ejemplo, `ROBOTIN_ORIGIN` para llamadas del cliente; para llamadas de servicio, un origen del servicio correspondiente). Se rechazan orígenes no permitidos; `Origin` limita el origen de la petición, pero nunca reemplaza JWT ni autorización por rol. Los valores de muestra son ficticios. El comportamiento para `Origin` ausente y el código HTTP de ese rechazo quedan pendientes de acuerdo entre los cinco dueños.

### Tokens de servicio

Medicina y Marketing llaman a Base de datos como clientes MCP, usando el mismo secreto compartido y el mismo perfil criptográfico de sesión. No reutilizan un JWT de usuario:

| Emisor lógico | Rol del token | Uso permitido en Base de datos | Identidad `sub` |
| --- | --- | --- | --- |
| Servicio Medicina | `farmaceutico` | Consultas necesarias para resolver existencias de medicamentos. No obtiene ventas ni datos de clientes. | Pendiente: Gahel y David acuerdan identificador estable y si el claim `sucursal_id` limita una sucursal o permite consultar todas. |
| Servicio Marketing | `gerente` | Consultas de negocio necesarias para segmentación, abandono y reglas de asociación. Solo lectura. | Pendiente: Diego y David acuerdan identificador estable. |

Los dueños de Base de datos deben traducir esos roles a cuentas PostgreSQL con permisos mínimos sobre vistas; las credenciales SQL de cada tarjeta no se comparten con Robotín. El alcance exacto por vista/consulta está pendiente con Diego. No se guardan tokens de servicio estáticos en el repositorio; se generan en ejecución y respetan la vigencia de cinco minutos. Quién los firma y cómo se renuevan queda por acordar entre David y cada dueño de servicio.

## Matriz de capacidades por rol

Los nombres siguientes y los permisos por rol corresponden al PR2. `buscar_en_internet` es opcional en el PR2 y no puede responder precios ni existencias. Las listas ejecutables están en [`roles.yaml`](roles.yaml).

| Tarjeta | Cliente | Farmacéutico | Gerente |
| --- | --- | --- | --- |
| Medicina | No disponible | 5 tools, 3 resources, 2 prompts | 5 tools, 3 resources, 2 prompts |
| Soporte | 4 tools (una opcional), 3 resources, 2 prompts | Igual que cliente | 5 tools, 3 resources, 2 prompts |
| Marketing | Solo `productos_relacionados` | Solo `productos_relacionados` | 8 tools, 5 resources, 3 prompts |
| Base de datos | 3 tools, 2 resources, 1 prompt; PostgreSQL filtra a catálogo público | 3 tools, 2 resources, 1 prompt | 4 tools, 2 resources, 1 prompt |
| Citas | 5 tools, 2 resources, 1 prompt; solo sus citas | 6 tools, 3 resources, 2 prompts; restringido a su sucursal | Lectura de agenda, 3 tools, 3 resources, 1 prompt |

El detalle de cada nombre está en `roles.yaml`. Los filtros en Robotín mejoran la experiencia, pero no autorizan por sí mismos: los MCP vuelven a autorizar cada operación y PostgreSQL aplica los límites de datos.

## Acciones con confirmación

Antes de ejecutar una tool marcada como escritura, Robotín muestra la acción y sus datos relevantes y espera confirmación explícita. Cancelar la solicitud no invoca la tool. El PR2 identifica estas cuatro:

| Tarjeta | Tool | Motivo |
| --- | --- | --- |
| Soporte | `reindexar_catalogo` | Reconstruye el índice de documentos. |
| Citas | `agendar_cita` | Inserta una cita y crea un evento de Calendar. |
| Citas | `cancelar_cita` | Cambia el estado y elimina el evento. |
| Citas | `registrar_asistencia` | Cambia el dato de asistencia. |

La tabla identifica el control que implementará Robotín en el issue #12; #4 no implementa login, chat, agente ni ejecución de tools reales.

## Fronteras de validación

| Capa | Validaciones que le corresponden |
| --- | --- |
| Robotín (cliente/backend) | Campos de formularios y argumentos antes de enviarlos; capabilities visibles según `roles.yaml`; manejo de token de sesión; confirmación ligada a la solicitud pendiente; timeout/fallo de conexión mostrado por tarjeta; nunca delegar autorización al prompt. Los servidores siguen siendo la autoridad para acceso. |
| Cada servidor MCP | JWT/origen, rol permitido para cada tool/resource/prompt, validación completa de argumentos y reglas de negocio; errores sin filtrar secretos. Medicina aplica reglas clínicas en Prolog/servidor. Citas valida servicio, sucursal, fechas, horario, disponibilidad y propiedad. Soporte nunca inventa precios. |
| PostgreSQL Farmacia | Cuentas y permisos por rol (`roles.sql`), vistas/GRANT/REVOKE y consultas de solo lectura; la cuenta `robotin_auth` sirve únicamente al login. |
| PostgreSQL Citas | RLS por cliente/sucursal y transacciones; restricción de exclusión evita doble reserva. Citas es fuente de verdad de propiedad. |

El cliente no toma `cliente_id` del modelo: Citas obtiene la identidad del token para cliente e ignora un identificador suministrado en argumentos. `Origin` no sustituye autenticación. Los límites/filas y tiempo de consultas de Base de datos son además del permiso aplicado en PostgreSQL.

## Pendientes para cerrar con los responsables

| Campo o decisión | Responsable de acordarlo |
| --- | --- |
| Valor estable de `sub` para cada identidad de servicio y cómo generar/refrescar su JWT | David con Gahel (Medicina) y Diego (Marketing) |
| Emisor del token de servicio y ciclo de rotación del secreto compartido | David con Gahel, Diego y Bruce |
| El PR2 prescribe un mismo secreto HS256 compartido: decidir cómo impedir que un servicio con ese secreto firme tokens de otro rol, o acordar un alcance criptográfico por servicio | David con los cinco dueños |
| Allowlist por servidor, si clientes no navegador deben enviar `Origin`, respuesta ante `Origin` ausente/no permitido | David coordina; los cinco dueños implementan |
| Esquemas JSON completos de argumentos y resultados, errores MCP y formato de fechas/IDs por tool | Dueño de la tarjeta: Gahel, Diego o Bruce; David revisa como consumidor |
| Vistas exactas de PostgreSQL que puede leer cada rol y cada token de servicio; nombres de las vistas | Diego |
| Política de confirmación en Robotín: forma de vincular, caducar y cancelar una operación pendiente | David |
| Convención de expansión de `${VARIABLE}` en `servers.yaml` y estados/timeout/reintentos de conexión | David |
| Si `buscar_en_internet` se implementará; si se omite, quitarla de capacidades anunciadas | Gahel |
