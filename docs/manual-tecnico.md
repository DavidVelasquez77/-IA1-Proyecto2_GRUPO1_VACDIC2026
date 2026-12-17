# Manual técnico de Robotín

Proyecto 2 · Laboratorio de IA 1 · Grupo 1

Este manual recoge el diseño y los contratos iniciales del issue **#4 [RBT-M1-01]**. La Fase 1 cubre el cliente Robotín y los cinco servidores MCP. La Fase 2 incorpora el pipeline analítico. En el #4 se puede validar la configuración y los fixtures sin depender de los servicios reales. La implementación del cliente se sigue en #12 y la integración de los servidores en #13.

## 1. Arquitectura general empresarial

Cliente, farmacéutico y gerente entran por la misma interfaz. Robotín habilita las capacidades de cada cuenta según el rol autenticado. Los servicios cubren Medicina, Soporte, Marketing, Base de datos y Citas. Google Calendar es externo al sistema. El pipeline analítico de la Fase 2 procesa datos fuera del chat y produce artefactos para sus consumidores.

![Arquitectura empresarial con actores, capacidades, bases y Calendar](diagramas/03-arquitectura-empresarial.png)

## 2. Arquitectura técnica y red

Los equipos se conectan por el tailnet privado del grupo. Los cinco servicios exponen `/mcp` por Streamable HTTP. Los puertos siguientes son del host.

| Equipo | Responsable | Servicios |
| --- | --- | --- |
| PC1 | Gahel | Medicina `8001` y Soporte `8002` |
| PC2 | Diego | Marketing `8003`, MCP Base de datos `8004` y PostgreSQL Farmacia `5433` |
| PC3 | Bruce | MCP Citas `8005` y PostgreSQL Citas `5434` |
| PC4 | David | Robotín en Streamlit `8501` |

![Arquitectura técnica con los cuatro equipos, servicios y puertos](diagramas/05-arquitectura-tecnica.png)

Robotín usa `robotin_auth` para el acceso directo a PostgreSQL Farmacia durante el login. Las consultas de negocio pasan por MCP Base de datos. Medicina y Marketing usan ese MCP con sus respectivos tokens de servicio. Citas usa su propia base PostgreSQL y coordina Google Calendar según el contrato de la tarjeta.

Para preparar una integración, define las URLs en el entorno a partir de [la configuración de ejemplo](../contracts/.env.example). Usa los nombres MagicDNS reales del tailnet en cada máquina y conserva los secretos en el entorno local. La [guía de red](arquitectura-distribuida.md) detalla las variables y las comprobaciones de conexión, y [servers.yaml](../contracts/servers.yaml) identifica los cinco endpoints.

## 3. Flujo general e identidad

El backend autentica la cuenta y emite un JWT HS256 con emisor `robotin` y vigencia de cinco minutos. Las solicitudes MCP llevan el token como Bearer. Robotín filtra las capacidades por rol y cada servidor valida el token y sus permisos antes de operar. Las escrituras designadas requieren una confirmación explícita. Cancelar descarta la acción pendiente. Ante un resultado incierto de escritura, Robotín informa el fallo y evita el reintento automático.

![Flujo desde el inicio de sesión hasta la consulta o confirmación de escritura](diagramas/01-flujo-general.png)

Consulta la [matriz de roles](../contracts/roles.yaml) y el [contrato de identidad y capacidades](../contracts/jwt-y-capacidades.md) para ver los claims por rol, la renovación, el tratamiento de `Origin` y los acuerdos pendientes.

## 4. Secuencia de una reserva

La secuencia muestra el acceso a Farmacia para el login y la invocación de `agendar_cita` tras la confirmación del cliente. Citas valida la identidad y persiste en PostgreSQL Citas. La integración con Calendar se rige por el contrato de Citas. Si el cliente cancela la solicitud antes de confirmar, Robotín descarta la acción.

![Secuencia de login y reserva con ramas de confirmación y cancelación](diagramas/07-secuencia-reserva.png)

## 5. Modelo entidad–relación

El modelo adjunto muestra las tablas de Farmacia y las tablas del esquema `agenda` de Citas. Fue elaborado a partir de los esquemas SQL de `base_datos_robotin_Calificación`. Para migraciones o comprobaciones de nulabilidad, restricciones y cardinalidades, usa los archivos `farmacia/01_esquema.sql` y `citas/01_esquema.sql` de la versión de la base que cargará el equipo. Los IDs de cliente y sucursal en Citas son referencias lógicas a Farmacia.

![Modelo entidad–relación de Farmacia y Citas](diagramas/06-modelo-entidad-relacion.png)

[Abrir el modelo a tamaño completo](diagramas/06-modelo-entidad-relacion.png)

## 6. Integración continua y despliegue

El [workflow de contratos](../.github/workflows/contracts.yml) se activa en los PR hacia `main`. Valida el YAML y los fixtures, ejecuta las pruebas de regresión y permite revisar el resultado desde el PR. La imagen conserva el estado de diseño en que se preparó el workflow. El resultado de cada ejecución se consulta en GitHub Actions.

![Pipeline desde la rama por issue hasta el despliegue manual previsto](diagramas/04-pipeline-ci-cd.png)

Desde la raíz del repositorio, ejecuta las mismas verificaciones principales del workflow. En Windows puedes sustituir `python` por `py -3.14` si usas Python Launcher.

```text
python -m pip install -r requirements-ci.txt
python -B scripts/validate_contracts.py
python -B -m unittest discover -s tests -v
```

El despliegue distribuido se prepara en cada PC y se verifica con MCP Inspector y Robotín cuando las tarjetas estén listas. La [guía de CI](ci-inicial.md) detalla la cobertura actual y las pruebas previstas.

## 7. Estructura de desglose del trabajo

David mantiene Robotín, los contratos y la integración. Diego mantiene Farmacia y Marketing. Gahel mantiene Medicina y Soporte. Bruce mantiene Citas y coordina la ejecución del pipeline. Los fixtures permiten trabajar en paralelo mientras se preparan los servidores.

![EDT con los entregables de los cuatro responsables](diagramas/02-edt.png)
