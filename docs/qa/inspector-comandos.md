# QA · Evidencia y comandos de MCP Inspector (`#25` · `RBT-M5-02`)

**Fecha:** 22 de diciembre de 2026  
**Seguridad:** ningún token JWT ni contraseña aparece en comandos, salidas ni capturas.

---

## 1. Evidencias registradas

* **Base de datos MCP (`http://100.93.229.44:8004/mcp`, 15 vistas incl. `vw_producto_costo`):**
  * Transcripción CLI completa (Fase 2, 415 líneas): [`evidencias/inspector-basedatos-cli.txt`](evidencias/inspector-basedatos-cli.txt)
  * Capturas GUI de referencia: [Tools](../evidencias/inspector/base-datos.png) · [Resources](../evidencias/inspector/base-datos-recursos.png) · [Prompts](../evidencias/inspector/base-datos-prompts.png)
* **Marketing MCP (`http://100.93.229.44:8003/mcp`, corrida real `pc2-final-002`):**
  * Transcripción CLI completa (Fase 2, 371 líneas): [`evidencias/inspector-marketing-cli.txt`](evidencias/inspector-marketing-cli.txt)
  * Capturas GUI de referencia: [Tools](../evidencias/inspector/marketing.png) · [Resources](../evidencias/inspector/marketing-recursos.png) · [Prompts](../evidencias/inspector/marketing-prompts.png)

| Servidor | Listados con esquemas | Tool válida | Tool inválida | Resource leído | Prompt obtenido |
| --- | --- | --- | --- | --- | --- |
| Base de datos (`:8004`) | `4` tools, `1` resource, `1` template, `1` prompt | `listar_vistas`, `consultar` (`vw_producto_costo LIMIT 3`) | `consultar` con `DELETE` (rechazado) | `bd://vistas` | `pregunta_a_sql` |
| Marketing (`:8003`) | `gerente`: `8` tools, `4` resources, `1` template, `3` prompts · `cliente`: `1` tool | `productos_relacionados("Multiversina", 5)` como `cliente` | `riesgo_abandono(15)` como `cliente` (rechazado) | `marketing://modelos/abandono` (`pc2-final-002`, `sha256_verificado: true`) | `plan_de_retencion` |

---

## 2. Comandos reproducibles (CLI y GUI)

```bash
# Generar JWT efímeros solo en memoria (sin imprimirlos en logs o capturas)
export TOK_GER="$(ROBOTIN_JWT_SECRET="$ROBOTIN_JWT_SECRET" node servers/marketing/dist/tokenPrueba.js --sub inspector-ger --rol gerente)"
export TOK_CLI="$(ROBOTIN_JWT_SECRET="$ROBOTIN_JWT_SECRET" node servers/marketing/dist/tokenPrueba.js --sub inspector-cli --rol cliente --cliente-id 15)"

# Base de datos MCP (:8004/mcp)
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8004/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method tools/list
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8004/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method resources/read --uri bd://vistas
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8004/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method prompts/get --prompt-name pregunta_a_sql --prompt-args "pregunta=Que productos tienen costo menor a 15?"

# Marketing MCP (:8003/mcp)
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8003/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method tools/list
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8003/mcp --transport http --header "Authorization: Bearer $TOK_CLI" --method tools/call --tool-name productos_relacionados --tool-arg producto=Multiversina --tool-arg n=5
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8003/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method resources/read --uri marketing://modelos/abandono
npx -y @modelcontextprotocol/inspector --cli http://100.93.229.44:8003/mcp --transport http --header "Authorization: Bearer $TOK_GER" --method prompts/get --prompt-name plan_de_retencion
```

*(Para inspección GUI: ejecutar `npx -y @modelcontextprotocol/inspector`, elegir transporte **Streamable HTTP** y ocultar el campo `Authorization` antes de capturar pantalla.)*
