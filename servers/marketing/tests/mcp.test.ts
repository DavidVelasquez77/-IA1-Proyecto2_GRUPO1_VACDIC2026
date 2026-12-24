import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { SignJWT } from "jose";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ArtifactStore } from "../src/artifacts.js";
import { AuthValidator } from "../src/auth.js";
import { MarketingService, createHttpServer } from "../src/mcpServer.js";
import type { ClientRFMRow, ClientSaleLine, DataProvider } from "../src/types.js";

const SECRET = "secreto-prueba-marketing-mcp-1234567890";
const FIXTURES_DIR = path.resolve(import.meta.dirname, "../fixtures/models");

async function sign(sub: string, rol: "cliente" | "farmaceutico" | "gerente", extra: Record<string, unknown> = {}) {
  const now = Math.floor(Date.now() / 1000);
  return new SignJWT({ rol, ...extra })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer("robotin")
    .setSubject(sub)
    .setIssuedAt(now)
    .setExpirationTime(now + 300)
    .sign(new TextEncoder().encode(SECRET));
}

function mockProvider(): DataProvider {
  const rfm: ClientRFMRow[] = [];
  for (let i = 1; i <= 12; i++) {
    const high = i <= 6;
    rfm.push({
      cliente_id: i,
      ultima_compra: high ? "2026-11-25" : "2026-08-20",
      recencia_dias: high ? 5 + i : 80 + i,
      frecuencia_ventas: high ? 10 + i : 1,
      monto_total: high ? 1000 + i * 20 : 60 + i * 5,
      ticket_promedio: high ? 100 : 60,
      categoria_preferida: high ? "vitaminas" : "analgésico",
      sucursal_habitual_id: high ? 2 : 1,
      sucursal_habitual: high ? "Zona 10" : "Zona 1",
      lineas_con_descuento: high ? 2 : 0,
      total_lineas: high ? 10 : 2,
      pct_uso_promocion: high ? 0.2 : 0,
      afiliado_lealtad: high ? 1 : 0,
      fecha_registro: "2025-07-01",
    });
  }
  const lines: ClientSaleLine[] = [
    { cliente_id: 1, venta_id: 100, fecha: "2026-07-20", categoria: "analgésico", cantidad: 1, precio_unitario: 78.5, descuento: 0, afiliado_lealtad: true, fecha_registro: "2025-07-01" },
    { cliente_id: 2, venta_id: 101, fecha: "2026-09-20", categoria: "vitaminas", cantidad: 3, precio_unitario: 120, descuento: 10, afiliado_lealtad: true, fecha_registro: "2025-07-01" },
  ];

  return {
    async fetchClientRFM() { return rfm; },
    async fetchClientSaleLines(_cut, cid) {
      return cid === undefined ? lines : lines.filter((l) => l.cliente_id === cid);
    },
    async resolveProducts(q) {
      if (q.toLowerCase() === "antigripal") {
        return [{ producto_id: 5, nombre: "Antigripal", presentacion: "sobres x 10", requiere_receta: false }];
      }
      return [];
    },
    async fetchInventoryByProductIds(ids) {
      const all = [
        { producto_id: 7, producto: "Pañuelos desechables", principio_activo: "no aplica", presentacion: "caja x 100", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 25 },
        { producto_id: 11, producto: "Amoxicilina", principio_activo: "amoxicilina", presentacion: "cápsulas 500 mg x 21", requiere_receta: true, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 10 },
        { producto_id: 8, producto: "Vitamina C", principio_activo: "ácido ascórbico", presentacion: "tabletas efervescentes x 10", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 12 },
        { producto_id: 1, producto: "Aspirina", principio_activo: "ácido acetilsalicílico", presentacion: "tabletas 500 mg x 20", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 0 },
      ];
      return all.filter((r) => ids.includes(r.producto_id));
    },
  };
}

async function connect(url: string, token: string): Promise<Client> {
  const transport = new StreamableHTTPClientTransport(new URL(url), {
    requestInit: { headers: { Authorization: `Bearer ${token}` } },
  });
  const client = new Client({ name: "vitest-mcp-client", version: "1.0.0" });
  await client.connect(transport);
  return client;
}

describe("Servidor MCP Marketing: permisos, 8 tools, 5 resources y 3 prompts", () => {
  it("aplica 401/403, aísla roles y expone todas las capacidades al gerente", async () => {
    const artifacts = new ArtifactStore(FIXTURES_DIR);
    await artifacts.load(false);
    const service = new MarketingService(mockProvider(), artifacts);
    const validator = new AuthValidator({
      secret: SECRET,
      issuer: "robotin",
      allowedOrigins: ["http://localhost:8501"],
      requireOrigin: false,
    });
    const httpSrv = createHttpServer(service, artifacts, validator);
    await new Promise<void>((resolve) => httpSrv.listen(0, "127.0.0.1", resolve));
    const port = (httpSrv.address() as AddressInfo).port;
    const mcpUrl = `http://127.0.0.1:${port}/mcp`;

    try {
      // HTTP 401 sin token / token alterado; 403 origin inválido
      const rNoTok = await fetch(mcpUrl, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      expect(rNoTok.status).toBe(401);
      const rBadTok = await fetch(mcpUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer alterado.jwt.falso" },
        body: "{}",
      });
      expect(rBadTok.status).toBe(401);
      const gerTok = await sign("gerente", "gerente");
      const rBadOrigin = await fetch(mcpUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${gerTok}`, Origin: "http://evil.example" },
        body: "{}",
      });
      expect(rBadOrigin.status).toBe(403);

      // CLIENTE: solo productos_relacionados, 0 resources, 0 prompts
      const cli = await connect(mcpUrl, await sign("cliente15", "cliente", { cliente_id: 15 }));
      const cliTools = await cli.listTools();
      expect(cliTools.tools.map((t) => t.name)).toEqual(["productos_relacionados"]);
      expect((await cli.listResources()).resources).toHaveLength(0);
      expect((await cli.listResourceTemplates()).resourceTemplates).toHaveLength(0);
      expect((await cli.listPrompts()).prompts).toHaveLength(0);

      const cliDenied = await cli.callTool({ name: "evaluar_k", arguments: {} });
      expect(cliDenied.isError).toBe(true);
      await expect(cli.readResource({ uri: "marketing://modelos/abandono" })).rejects.toThrow(/FORBIDDEN_ROLE/);
      await expect(cli.getPrompt({ name: "plan_de_campanas", arguments: { mes: "Enero" } })).rejects.toThrow(/FORBIDDEN_ROLE/);
      const cliRecsRaw = await cli.callTool({ name: "productos_relacionados", arguments: { producto: "Antigripal", n: 5 } });
      const cliRecs = JSON.parse((cliRecsRaw.content[0] as { text: string }).text) as { recomendaciones: Array<{ producto_id: number; requiere_receta: boolean }> };
      expect(cliRecs.recomendaciones.map((r) => r.producto_id)).toEqual([7, 8]);
      await cli.close();

      // FARMACÉUTICO: solo productos_relacionados
      const farm = await connect(mcpUrl, await sign("farm.zona10", "farmaceutico", { sucursal_id: 2 }));
      expect((await farm.listTools()).tools.map((t) => t.name)).toEqual(["productos_relacionados"]);
      expect((await farm.callTool({ name: "riesgo_abandono", arguments: { cliente_id: 1 } })).isError).toBe(true);
      await farm.close();

      // GERENTE: 8 tools, 4 resources + 1 template (=5), 3 prompts
      const ger = await connect(mcpUrl, gerTok);
      const gTools = (await ger.listTools()).tools.map((t) => t.name).sort();
      expect(gTools).toEqual([
        "clientes_en_riesgo",
        "describir_segmento",
        "evaluar_k",
        "productos_relacionados",
        "proponer_campana",
        "riesgo_abandono",
        "segmentar_clientes",
        "segmento_de_cliente",
      ]);
      const gRes = await ger.listResources();
      const gTpl = await ger.listResourceTemplates();
      expect(gRes.resources.length + gTpl.resourceTemplates.length).toBe(5);
      expect((await ger.listPrompts()).prompts.map((p) => p.name).sort()).toEqual([
        "explicar_segmentacion",
        "plan_de_campanas",
        "plan_de_retencion",
      ]);

      // Flujo completo gerente: evaluar_k -> segmentar_clientes -> describir -> segmento_de_cliente -> campana -> riesgo_abandono -> clientes_en_riesgo
      const ev = JSON.parse(((await ger.callTool({ name: "evaluar_k", arguments: { k_min: 2, k_max: 4 } })).content[0] as { text: string }).text);
      expect(ev.tabla.length).toBe(3);

      const seg = JSON.parse(((await ger.callTool({ name: "segmentar_clientes", arguments: { k: 2 } })).content[0] as { text: string }).text);
      expect(seg.k).toBe(2);
      expect(seg.total_clientes).toBe(12);

      expect((await ger.callTool({ name: "describir_segmento", arguments: { segmento_id: 1 } })).isError).toBeFalsy();
      expect((await ger.callTool({ name: "segmento_de_cliente", arguments: { cliente_id: 1 } })).isError).toBeFalsy();
      expect((await ger.callTool({ name: "proponer_campana", arguments: { segmento_id: 1 } })).isError).toBeFalsy();

      const risk = JSON.parse(((await ger.callTool({ name: "riesgo_abandono", arguments: { cliente_id: 1 } })).content[0] as { text: string }).text);
      expect(risk.version_modelo).toBe("abandono-v1.0.0-fixture");
      expect(risk.es_fixture).toBe(true);
      expect(risk.probabilidad_abandono).toBeGreaterThan(0);

      const atRisk = JSON.parse(((await ger.callTool({ name: "clientes_en_riesgo", arguments: { n: 10 } })).content[0] as { text: string }).text);
      expect(atRisk.run_id).toBe("fixture-dev-001");
      expect(atRisk.clientes.length).toBeGreaterThanOrEqual(1);
      const limited = JSON.parse(((await ger.callTool({ name: "clientes_en_riesgo", arguments: { n: 1 } })).content[0] as { text: string }).text);
      expect(limited.total_devueltos).toBe(1);
      expect(limited.total_en_riesgo).toBe(atRisk.total_en_riesgo);
      expect(limited.total_evaluados).toBeGreaterThanOrEqual(limited.total_en_riesgo);

      // Lectura de recursos y prompts
      for (const uri of [
        "marketing://variables",
        "marketing://segmentacion/actual",
        "marketing://segmentos/1",
        "marketing://modelos/abandono",
        "marketing://reglas-asociacion",
      ]) {
        const rr = await ger.readResource({ uri });
        expect(rr.contents.length).toBeGreaterThan(0);
      }
      const pm = await ger.getPrompt({ name: "plan_de_campanas", arguments: { mes: "Enero 2027" } });
      expect(pm.messages.length).toBeGreaterThan(0);
      await ger.close();
    } finally {
      await new Promise<void>((resolve) => httpSrv.close(() => resolve()));
    }
  });
});
