# Evidencia de MCP Inspector · Fase 1

Verificación desde PC4 por Streamable HTTP el 21 de diciembre de 2026. Se utilizó MCP Inspector 1.0.9 con una sesión de gerente de prueba y el origen autorizado. Las capturas muestran conexiones reales y las listas de herramientas, recursos y prompts. El registro [de operaciones](inspector-operaciones.json) resume las llamadas sin guardar tokens ni respuestas con datos.

| Servidor | Captura | Tool válida | Tool con argumentos faltantes | Recurso leído | Prompt obtenido |
| --- | --- | --- | --- | --- | --- |
| Medicina | [Captura](inspector/medicina.png) | verificar_interacciones | verificar_interacciones | medicina://enfermedades | consulta_paciente |
| Soporte | [Captura](inspector/soporte.png) | consultar_precio | consultar_precio | soporte://documentos | atencion_cliente |
| Marketing | [Captura](inspector/marketing.png) | productos_relacionados | productos_relacionados | marketing://variables | plan_de_campanas |
| Base de datos | [Captura](inspector/base-datos.png) | listar_vistas | describir_vista | bd://vistas | pregunta_a_sql |
| Citas | [Captura](inspector/citas.png) | listar_servicios | consultar_disponibilidad | citas://servicios | resumen_agenda |

## Capturas por pestaña

| Servidor | Tools | Resources | Prompts |
| --- | --- | --- | --- |
| Medicina | [Tools](inspector/medicina.png) | [Resources](inspector/medicina-recursos.png) | [Prompts](inspector/medicina-prompts.png) |
| Soporte | [Tools](inspector/soporte.png) | [Resources](inspector/soporte-recursos.png) | [Prompts](inspector/soporte-prompts.png) |
| Marketing | [Tools](inspector/marketing.png) | [Resources](inspector/marketing-recursos.png) | [Prompts](inspector/marketing-prompts.png) |
| Base de datos | [Tools](inspector/base-datos.png) | [Resources](inspector/base-datos-recursos.png) | [Prompts](inspector/base-datos-prompts.png) |
| Citas | [Tools](inspector/citas.png) | [Resources](inspector/citas-recursos.png) | [Prompts](inspector/citas-prompts.png) |
Las cinco llamadas inválidas devolvieron `isError=true`. Las operaciones válidas, lecturas de recursos y obtenciones de prompts respondieron sin error de protocolo. Se usaron argumentos ficticios de lectura. No se ejecutaron escrituras desde Inspector.

## Reproducir

En PC4, abrir `npx @modelcontextprotocol/inspector@1.0.9`. Elegir Streamable HTTP, introducir la URL de la tarjeta y añadir los encabezados `Authorization: Bearer <JWT de sesión vigente>` y `Origin: <origen autorizado>` en Authentication. Obtener el JWT mediante el login autorizado de Robotín. En Tools, listar y ejecutar las llamadas de la tabla. En Resources y Prompts, listar y abrir el recurso y el prompt indicados.

También se puede usar el CLI con una sesión temporal guardada solo en el entorno local.

```powershell
npx @modelcontextprotocol/inspector@1.0.9 --cli $env:MEDICINA_MCP_URL --transport http --header "Authorization: Bearer $env:ROBOTIN_TEST_JWT" --header "Origin: $env:ROBOTIN_ORIGIN" --method tools/list
```

Repetir con `--method resources/list` y `--method prompts/list`. El CLI admite `--method resources/read --uri <uri>`, `--method prompts/get --prompt-name <nombre> --prompt-args clave=valor` y `--method tools/call --tool-name <nombre> --tool-arg clave=valor`. El token expira y debe renovarse mediante el login. No guardar tokens en capturas, archivos versionados ni reportes.
