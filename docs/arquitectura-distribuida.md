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

1. Cada integrante instala Tailscale e inicia sesión en el tailnet privado del grupo. El dueño anuncia en su computadora el puerto de su servicio; el firewall permite esos puertos solo en la interfaz/red privada. No se publican puertos en Internet.
2. Cada servicio MCP escucha en la interfaz de red accesible por el tailnet, no solo en `localhost`, y sirve `/mcp` por Streamable HTTP.
3. Robotín carga las cinco URLs desde `contracts/servers.yaml`. Cada valor de `*_MCP_URL` se define en el entorno de PC4 con el hostname MagicDNS que Tailscale muestra para esa computadora. `contracts/.env.example` trae hosts de ejemplo reservados y no reales; reemplazarlos antes de conectar. No se guardan direcciones privadas concretas, contraseñas ni tokens reales.
4. El servicio de cada PC puede probarse localmente contra `localhost:<puerto>/mcp`; Robotín distribuido usa el nombre Tailscale del host. La URL de PostgreSQL se configura aparte y solo la consumen los servidores propietarios; el cliente Robotín llega a Farmacia directamente solo durante login.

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

Robotín registra estado por tarjeta. Un timeout o desconexión deja esa tarjeta fuera de servicio y permite usar las demás. La interfaz informa la limitación y no convierte una llamada fallida en una respuesta exitosa. Para escrituras, un resultado de red incierto no debe reintentarse automáticamente porque podría duplicar el efecto; el reintento y la idempotencia quedan sujetos al contrato del servidor. La política común de timeout y reintentos debe acordarse en el issue de integración #13.
