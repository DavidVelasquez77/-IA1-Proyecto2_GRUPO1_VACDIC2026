# Integración continua

El flujo se ejecuta en cada pull request hacia `main` y en cada push a `main`. El resultado final se publica como **CI Check**.

| Etapa | Comprobaciones |
| --- | --- |
| Contratos y configuración | Contratos MCP, matriz de roles y fixtures. |
| Fase 1 | Robotín, seguridad, cinco servidores MCP y sus imágenes. Medicina usa pytest y plunit, Soporte y Base de datos usan Go, Marketing usa Vitest y Citas usa unittest. Se prueban clientes MCP por Streamable HTTP y el rechazo de tokens inválidos. |
| Fase 2 | Runner, pronóstico, abandono, contratos de reglas y paridad de modelos. Las pruebas de limpieza se incorporan con el módulo de limpieza. |
| CI Check | Requiere éxito de contratos y de ambas fases. Un fallo o una etapa omitida impide aprobarlo. |

Los trabajos de Fase 1 y Fase 2 se ejecutan en paralelo después de contratos. Se mantienen ejecutables aunque falle la validación de contratos para obtener resultados de ambas fases.

Base de datos inicia PostgreSQL y carga el paquete de Farmacia y `db/roles.sql`. Citas inicia otro PostgreSQL, carga `db/citas.sql` sobre un esquema de prueba y verifica el aislamiento de citas con un calendario simulado. Las credenciales del CI son temporales y no se conectan a equipos externos.

El modelo de lenguaje se evalúa localmente. Los resultados están en [evidencias](evidencias/fase1-evaluacion.md).
