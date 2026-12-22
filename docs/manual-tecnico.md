# Manual técnico de Robotín

Proyecto 2 · Laboratorio de IA 1 · Grupo 1

Este manual describe el despliegue y la integración de la Fase 1. La Fase 2 produce los artefactos analíticos que consume Marketing. Para operar la interfaz consulte el [manual de usuario](manual-usuario.md).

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
La consulta encadenada de Marketing usa el resultado de evaluar k para segmentar y después describir un segmento. La secuencia se basa en la [prueba dirigida](evidencias/fase1-cadena-marketing-modelo.json). La [prueba de Medicina](evidencias/fase1-cadena-medicina-modelo-final.json) registra diagnóstico, recomendación y consulta de existencias.

![Secuencia de herramientas para analizar segmentos](diagramas/08-secuencia-encadenada-marketing.png)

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

Cada PC ejecuta sus servicios con Docker Compose. Los workflows de cada servidor y de Robotín se ejecutan en los pull requests hacia main. Las [capturas de Inspector](evidencias/fase1-inspector.md) y la [evaluación del agente](evidencias/fase1-evaluacion.md) documentan las comprobaciones locales. El resultado remoto se consulta en GitHub Actions.

## 7. Estructura de desglose del trabajo

David mantiene Robotín, los contratos y la integración. Diego mantiene Farmacia y Marketing. Gahel mantiene Medicina y Soporte. Bruce mantiene Citas y coordina la ejecución del pipeline. Los fixtures permiten trabajar en paralelo mientras se preparan los servidores.

![EDT con los entregables de los cuatro responsables](diagramas/02-edt.png)

## 8. Catálogo y permisos

El [catálogo MCP](catalogo-mcp.json) contiene las descripciones, esquemas de entrada, recursos, plantillas y argumentos de prompts obtenidos de los cinco servidores con una sesión de gerente. Es una captura del 21 de diciembre de 2026. El cliente descubre las capacidades al iniciar sesión y aplica la [matriz de roles](../contracts/roles.yaml). Los esquemas publicados por cada servidor prevalecen al ejecutar.

El control opera en tres capas. Robotín filtra las capacidades del rol autenticado. Cada servidor valida la firma, el emisor y el alcance del token. PostgreSQL restringe las vistas mediante [roles.sql](../db/roles.sql) y las filas de Citas mediante [citas.sql](../db/citas.sql). El login consulta la vista de autenticación con robotin_auth. Los identificadores de usuario y sucursal proceden de la sesión autenticada.

## 9. Decisiones de implementación

| Componente | Lenguaje, SDK y decisiones |
| --- | --- |
| Robotín | Python, Streamlit, LangGraph y adaptador MCP de LangChain. El proveedor del modelo se configura por entorno. La sesión firma JWT y los envía fuera del contexto del modelo. |
| Medicina | Python, SDK MCP para Python y SWI-Prolog mediante Janus. Consulta inventario por MCP Base de datos con identidad de servicio. Los datos del ejercicio son académicos. [Guía](../servers/medicina/README.md). |
| Soporte | Go, SDK MCP para Go y RAG. Ollama nomic-embed-text genera embeddings de filas y secciones de políticas. La búsqueda usa un umbral configurable de 0,55 por defecto. El precio requiere coincidencia exacta en el catálogo. [Guía](../servers/soporte/README.md). |
| Marketing | TypeScript, SDK MCP para TypeScript y K-means sobre variables RFM estandarizadas. Evalúa inercia y silueta para elegir k. Carga el modelo ONNX y las reglas JSON versionadas por la Fase 2. [Guía](../servers/marketing/README.md). |
| Base de datos | Go, SDK MCP para Go y pgx. Selecciona el pool PostgreSQL según el rol validado y ejecuta consultas de solo lectura con límites. [Guía](../servers/basedatos/README.md). |
| Citas | Python, SDK MCP para Python, PostgreSQL con seguridad por filas y Google Calendar mediante OAuth. Las credenciales de Google permanecen en PC3. Las reservas se confirman en Robotín y la identidad se obtiene del token. [Guía](../servers/citas/README.md). |

## 10. Operación y evidencia

Para instalar y probar desde PC4 consulte la [guía distribuida](arquitectura-distribuida.md) y el [manual de usuario](manual-usuario.md). La [evaluación](evidencias/fase1-evaluacion.md) registra la selección de herramientas, las preguntas trampa, las pruebas de privacidad y el análisis de fallos. El [reporte Inspector](evidencias/fase1-inspector.md) incluye las cinco capturas y las instrucciones para abrir los servidores.

Las capturas y pruebas reales corresponden a la red del equipo durante la verificación. Para la evaluación con datos nuevos se deben actualizar las conexiones, cargar los artefactos correspondientes y repetir los controles. Las credenciales y las capturas con tokens se mantienen fuera del repositorio.

El [informe de participación](informe-participacion.md) es un borrador. El equipo debe confirmar las revisiones y los porcentajes antes de entregarlo.

Consulta los [controles de seguridad del agente](seguridad-robotin.md) para revisar las pruebas de inyección y sus límites.
