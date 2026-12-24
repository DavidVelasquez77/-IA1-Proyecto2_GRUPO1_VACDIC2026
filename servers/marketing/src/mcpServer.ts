import http from "node:http";
import { McpServer, ResourceTemplate } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import {
  ErrorCode,
  GetPromptRequestSchema,
  ListPromptsRequestSchema,
  ListResourceTemplatesRequestSchema,
  ListResourcesRequestSchema,
  McpError,
  ReadResourceRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { ArtifactStore, computeClientChurnFeatures, type ChurnPrediction } from "./artifacts.js";
import { AuthError, AuthValidator } from "./auth.js";
import { buildCampaignProposal } from "./campaigns.js";
import { DEFAULT_CLUSTERING_VARIABLES, VARIABLE_CATALOG, evaluateK, segmentClients } from "./clustering.js";
import { findRelatedProducts } from "./recommendations.js";
import type { AuthClaims, ClientSaleLine, DataProvider, SegmentationState } from "./types.js";

function jsonContent(payload: unknown) {
  return {
    content: [{ type: "text" as const, text: JSON.stringify(payload, null, 2) }],
  };
}

function errorContent(message: string) {
  return {
    isError: true,
    content: [{ type: "text" as const, text: message }],
  };
}

function writeJSON(res: http.ServerResponse, status: number, payload: unknown): void {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(payload));
}

async function readJsonBody(req: http.IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) {
    chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
  }
  const raw = Buffer.concat(chunks).toString("utf-8").trim();
  if (!raw) return undefined;
  return JSON.parse(raw) as unknown;
}

export class MarketingService {
  private currentSegmentation: SegmentationState | null = null;

  constructor(
    private readonly db: DataProvider,
    private readonly artifacts: ArtifactStore,
  ) {}

  getCurrentSegmentation(): SegmentationState | null {
    return this.currentSegmentation;
  }

  private requireSegmentation(): SegmentationState {
    if (!this.currentSegmentation) {
      throw new Error("Aún no existe una segmentación vigente. Ejecuta primero segmentar_clientes(k).");
    }
    return this.currentSegmentation;
  }

  private async predictAllAtCutoff(lines: ClientSaleLine[], cutoffDate: string): Promise<ChurnPrediction[]> {
    const byClient = new Map<number, ClientSaleLine[]>();
    for (const l of lines) {
      const list = byClient.get(l.cliente_id) ?? [];
      list.push(l);
      byClient.set(l.cliente_id, list);
    }

    const predictions: ChurnPrediction[] = [];
    for (const [clienteId, cliLines] of byClient.entries()) {
      const features = computeClientChurnFeatures(cliLines, cutoffDate);
      const pred = await this.artifacts.predictClient(clienteId, features);
      predictions.push(pred);
    }
    predictions.sort((a, b) => b.probabilidad_abandono - a.probabilidad_abandono || a.cliente_id - b.cliente_id);
    return predictions;
  }

  /**
   * Construye una instancia McpServer acotada al rol verificado del JWT:
   *  - cliente / farmaceutico: solo productos_relacionados (0 resources, 0 prompts).
   *  - gerente: 8 tools, 5 resources/templates y 3 prompts.
   */
  buildMcpServerForClaims(claims: AuthClaims): McpServer {
    const server = new McpServer(
      {
        name: "robotin-marketing",
        version: "1.0.0",
      },
      {
        capabilities: {
          tools: {},
          resources: {},
          prompts: {},
        },
      },
    );

    // Única tool compartida por los 3 roles
    server.registerTool(
      "productos_relacionados",
      {
        title: "Productos relacionados",
        description:
          "Devuelve productos que se compran junto con el indicado según reglas de asociación (soporte, confianza y lift). Para cliente excluye receta y sin disponibilidad vigente.",
        inputSchema: {
          producto: z.string().min(1).describe("Nombre o principio activo del producto"),
          n: z.number().int().min(1).max(20).optional().describe("Máximo de recomendaciones (por defecto 5)"),
        },
      },
      async ({ producto, n }) => {
        try {
          const result = await findRelatedProducts(this.artifacts, this.db, producto, claims.rol, n ?? 5);
          return jsonContent(result);
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    if (claims.rol !== "gerente") {
      // Responder listas vacías y rechazar invocaciones directas sin romper el descubrimiento MCP.
      server.server.setRequestHandler(ListResourcesRequestSchema, async () => ({ resources: [] }));
      server.server.setRequestHandler(ListResourceTemplatesRequestSchema, async () => ({ resourceTemplates: [] }));
      server.server.setRequestHandler(ListPromptsRequestSchema, async () => ({ prompts: [] }));
      server.server.setRequestHandler(ReadResourceRequestSchema, async () => {
        throw new McpError(ErrorCode.InvalidRequest, `FORBIDDEN_ROLE: el rol ${claims.rol} no tiene acceso a recursos de Marketing.`);
      });
      server.server.setRequestHandler(GetPromptRequestSchema, async () => {
        throw new McpError(ErrorCode.InvalidRequest, `FORBIDDEN_ROLE: el rol ${claims.rol} no tiene acceso a prompts de Marketing.`);
      });
      return server;
    }

    // ====================== Tools exclusivas de gerente ======================
    server.registerTool(
      "evaluar_k",
      {
        title: "Evaluar k para K-means",
        description:
          "Calcula inercia (método del codo) y coeficiente de silueta para cada k aplicable y sugiere un valor justificado sin fijar k en código.",
        inputSchema: {
          k_min: z.number().int().min(2).max(20).optional().describe("Mínimo k a evaluar (por defecto 2)"),
          k_max: z.number().int().min(2).max(20).optional().describe("Máximo k a evaluar (por defecto 10)"),
        },
      },
      async ({ k_min, k_max }) => {
        try {
          const rows = await this.db.fetchClientRFM();
          return jsonContent(evaluateK(rows, k_min ?? 2, k_max ?? 10));
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "segmentar_clientes",
      {
        title: "Segmentar clientes (K-means)",
        description:
          "Ejecuta K-means en TypeScript sobre variables RFM escaladas con el k elegido por el usuario o evaluar_k.",
        inputSchema: {
          k: z.number().int().min(2).max(20).describe("Número de segmentos (nunca fijo en código)"),
          variables: z
            .array(z.string())
            .optional()
            .describe(`Variables opcionales; por defecto: ${DEFAULT_CLUSTERING_VARIABLES.join(", ")}`),
        },
      },
      async ({ k, variables }) => {
        try {
          const rows = await this.db.fetchClientRFM();
          const state = segmentClients(rows, k, variables);
          this.currentSegmentation = state;
          return jsonContent({
            segmentacion_id: state.segmentacion_id,
            fecha: state.fecha,
            fecha_referencia_rfm: state.fecha_referencia_rfm,
            k: state.k,
            silueta: state.silueta,
            inercia: state.inercia,
            total_clientes: state.total_clientes,
            variables_usadas: state.variables_usadas,
            variables_excluidas_constantes: state.variables_excluidas_constantes,
            segmentos: state.segmentos,
          });
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "describir_segmento",
      {
        title: "Describir segmento",
        description: "Devuelve el perfil promedio, variables representativas y nombre propuesto para un segmento.",
        inputSchema: {
          segmento_id: z.number().int().min(1).describe("Identificador del segmento"),
        },
      },
      async ({ segmento_id }) => {
        try {
          const state = this.requireSegmentation();
          const seg = state.segmentos.find((s) => s.segmento_id === segmento_id);
          if (!seg) {
            return errorContent(`Segmento ${segmento_id} no encontrado en la segmentación actual (1..${state.k}).`);
          }
          return jsonContent({
            segmentacion_id: state.segmentacion_id,
            fecha: state.fecha,
            ...seg,
          });
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "segmento_de_cliente",
      {
        title: "Segmento de un cliente",
        description: "Devuelve el segmento asignado a un cliente y su distancia euclidiana al centroide escalado.",
        inputSchema: {
          cliente_id: z.number().int().min(1).describe("ID del cliente"),
        },
      },
      async ({ cliente_id }) => {
        try {
          const state = this.requireSegmentation();
          const assign = state.clientAssignments.get(cliente_id);
          if (!assign) {
            return errorContent(`Cliente ${cliente_id} no encontrado en la segmentación actual.`);
          }
          const seg = state.segmentos.find((s) => s.segmento_id === assign.segmento_id);
          return jsonContent({
            segmentacion_id: state.segmentacion_id,
            cliente_id,
            segmento_id: assign.segmento_id,
            nombre_segmento: seg?.nombre ?? `Segmento ${assign.segmento_id}`,
            distancia_centroide: assign.distancia,
            variables_cliente: {
              recencia_dias: assign.rfm.recencia_dias,
              frecuencia_ventas: assign.rfm.frecuencia_ventas,
              monto_total: assign.rfm.monto_total,
              ticket_promedio: assign.rfm.ticket_promedio,
              pct_uso_promocion: assign.rfm.pct_uso_promocion,
              afiliado_lealtad: assign.rfm.afiliado_lealtad,
              categoria_preferida: assign.rfm.categoria_preferida,
              sucursal_habitual: assign.rfm.sucursal_habitual,
            },
          });
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "riesgo_abandono",
      {
        title: "Riesgo de abandono por cliente",
        description:
          "Ejecuta el modelo ONNX de Fase 2 (sin reentrenar) para estimar probabilidad de abandono, umbral y factores observables.",
        inputSchema: {
          cliente_id: z.number().int().min(1).describe("ID del cliente identificado"),
        },
      },
      async ({ cliente_id }) => {
        try {
          const metrics = this.artifacts.getChurnMetrics();
          const cutoff = metrics.corte_operativo ?? metrics.fecha_corte;
          const lines = await this.db.fetchClientSaleLines(cutoff, cliente_id);
          if (lines.length === 0) {
            return errorContent(
              `El cliente ${cliente_id} no registra compras identificadas hasta la fecha de corte ${cutoff}.`,
            );
          }
          const features = computeClientChurnFeatures(lines, cutoff);
          const pred = await this.artifacts.predictClient(cliente_id, features);
          return jsonContent(pred);
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "clientes_en_riesgo",
      {
        title: "Clientes en riesgo de abandono",
        description:
          "Lista los n clientes con mayor probabilidad de abandono por encima del umbral (opcionalmente filtrados por segmento).",
        inputSchema: {
          n: z.number().int().min(1).max(200).optional().describe("Cantidad máxima (por defecto 20)"),
          segmento_id: z.number().int().min(1).optional().describe("Filtrar por ID de segmento actual"),
        },
      },
      async ({ n, segmento_id }) => {
        try {
          const metrics = this.artifacts.getChurnMetrics();
          const segState = segmento_id !== undefined ? this.requireSegmentation() : this.currentSegmentation;
          if (segmento_id !== undefined && segState && !segState.segmentos.some((s) => s.segmento_id === segmento_id)) {
            return errorContent(`Segmento ${segmento_id} no existe en la segmentación actual.`);
          }

          const cutoff = metrics.corte_operativo ?? metrics.fecha_corte;
          const lines = await this.db.fetchClientSaleLines(cutoff);
          const allPreds = await this.predictAllAtCutoff(lines, cutoff);
          const filtered = allPreds
            .filter((p) => p.en_riesgo)
            .map((p) => {
              const assign = segState?.clientAssignments.get(p.cliente_id);
              const seg = assign ? segState?.segmentos.find((s) => s.segmento_id === assign.segmento_id) : undefined;
              return {
                ...p,
                segmento_id: assign?.segmento_id ?? null,
                nombre_segmento: seg?.nombre ?? null,
              };
            })
            .filter((p) => segmento_id === undefined || p.segmento_id === segmento_id);
          const requested = filtered.slice(0, n ?? 20);

          return jsonContent({
            version_modelo: metrics.version_modelo,
            run_id: metrics.run_id,
            fecha_corte: metrics.fecha_corte,
            corte_operativo: cutoff,
            es_fixture: Boolean(metrics.es_fixture),
            umbral: metrics.umbral,
            segmento_id_filtro: segmento_id ?? null,
            total_evaluados: allPreds.length,
            total_en_riesgo: filtered.length,
            total_devueltos: requested.length,
            clientes: requested,
          });
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    server.registerTool(
      "proponer_campana",
      {
        title: "Proponer campaña por segmento",
        description:
          "Genera una campaña concreta (objetivo, productos, canal, descuento, mensaje y métrica de éxito) justificada con el perfil del segmento.",
        inputSchema: {
          segmento_id: z.number().int().min(1).describe("ID del segmento"),
          objetivo: z.string().optional().describe("Objetivo comercial opcional"),
        },
      },
      async ({ segmento_id, objetivo }) => {
        try {
          const state = this.requireSegmentation();
          const seg = state.segmentos.find((s) => s.segmento_id === segmento_id);
          if (!seg) {
            return errorContent(`Segmento ${segmento_id} no encontrado en la segmentación actual.`);
          }
          return jsonContent(buildCampaignProposal(seg, state, objetivo));
        } catch (err) {
          return errorContent((err as Error).message);
        }
      },
    );

    // ===================== 5 Resources / Templates (gerente) =====================
    server.registerResource(
      "variables_clustering",
      "marketing://variables",
      {
        title: "Variables de segmentación",
        description: "Definición, cálculo y escalado de cada variable usada en K-means.",
        mimeType: "application/json",
      },
      async (uri) => ({
        contents: [
          {
            uri: uri.href,
            mimeType: "application/json",
            text: JSON.stringify({ variables: VARIABLE_CATALOG }, null, 2),
          },
        ],
      }),
    );

    server.registerResource(
      "segmentacion_actual",
      "marketing://segmentacion/actual",
      {
        title: "Segmentación actual",
        description: "Última segmentación ejecutada (k, silueta, fecha, tamaños y nombres).",
        mimeType: "application/json",
      },
      async (uri) => {
        const payload = this.currentSegmentation
          ? {
              segmentacion_id: this.currentSegmentation.segmentacion_id,
              fecha: this.currentSegmentation.fecha,
              fecha_referencia_rfm: this.currentSegmentation.fecha_referencia_rfm,
              k: this.currentSegmentation.k,
              silueta: this.currentSegmentation.silueta,
              inercia: this.currentSegmentation.inercia,
              total_clientes: this.currentSegmentation.total_clientes,
              variables_usadas: this.currentSegmentation.variables_usadas,
              segmentos: this.currentSegmentation.segmentos,
            }
          : { disponible: false, mensaje: "Aún no se ha ejecutado segmentar_clientes(k)." };
        return {
          contents: [{ uri: uri.href, mimeType: "application/json", text: JSON.stringify(payload, null, 2) }],
        };
      },
    );

    server.registerResource(
      "detalle_segmento",
      new ResourceTemplate("marketing://segmentos/{id}", { list: undefined }),
      {
        title: "Perfil y campaña de un segmento",
        description: "Perfil completo y campaña propuesta para un segmento específico.",
        mimeType: "application/json",
      },
      async (uri, vars) => {
        const segId = Number(vars.id);
        if (!this.currentSegmentation || !Number.isInteger(segId)) {
          throw new Error("Segmentación no disponible o id inválido.");
        }
        const seg = this.currentSegmentation.segmentos.find((s) => s.segmento_id === segId);
        if (!seg) {
          throw new Error(`Segmento ${vars.id} no encontrado.`);
        }
        const campana = buildCampaignProposal(seg, this.currentSegmentation);
        return {
          contents: [
            {
              uri: uri.href,
              mimeType: "application/json",
              text: JSON.stringify({ perfil: seg, campana }, null, 2),
            },
          ],
        };
      },
    );

    server.registerResource(
      "modelo_abandono",
      "marketing://modelos/abandono",
      {
        title: "Ficha del modelo de abandono",
        description: "Clasificador, fecha de corte, horizonte, umbral, métricas y matriz de confusión.",
        mimeType: "application/json",
      },
      async (uri) => {
        let payload: unknown;
        try {
          const rep = this.artifacts.getLoadReport();
          const m = this.artifacts.getChurnMetrics();
          payload = {
            manifest_run_id: rep.manifestRunId,
            manifest_fecha_corte: rep.manifestCorte,
            sha256_verificado: rep.abandono.sha256_ok,
            ...m,
          };
        } catch (err) {
          payload = { disponible: false, error: (err as Error).message };
        }
        return {
          contents: [{ uri: uri.href, mimeType: "application/json", text: JSON.stringify(payload, null, 2) }],
        };
      },
    );

    server.registerResource(
      "reglas_asociacion",
      "marketing://reglas-asociacion",
      {
        title: "Reglas de asociación activas",
        description: "Reglas principales con soporte, confianza, lift y mínimos utilizados.",
        mimeType: "application/json",
      },
      async (uri) => {
        let payload: unknown;
        try {
          const rep = this.artifacts.getLoadReport();
          const pkg = this.artifacts.getRulesPackage();
          const metrics = this.artifacts.getRulesMetrics();
          payload = {
            manifest_run_id: rep.manifestRunId,
            manifest_fecha_corte: rep.manifestCorte,
            sha256_verificado: rep.reglas.sha256_ok,
            reglas_version: pkg.reglas_version,
            run_id: pkg.run_id,
            fecha_corte: pkg.fecha_corte,
            es_fixture: Boolean(pkg.es_fixture),
            parametros: pkg.parametros,
            evaluacion_top_5: metrics?.evaluacion_top_5 ?? null,
            resumen_reglas: metrics?.resumen_reglas ?? null,
            propuestas_comerciales: metrics?.propuestas_comerciales ?? null,
            reglas_principales: pkg.reglas.slice(0, 20),
          };
        } catch (err) {
          payload = { disponible: false, error: (err as Error).message };
        }
        return {
          contents: [{ uri: uri.href, mimeType: "application/json", text: JSON.stringify(payload, null, 2) }],
        };
      },
    );

    // ========================== 3 Prompts (gerente) ==========================
    server.registerPrompt(
      "plan_de_campanas",
      {
        title: "Plan de campañas del mes",
        description: "Encadena evaluar_k, segmentar_clientes, describir_segmento y proponer_campana.",
        argsSchema: {
          mes: z.string().min(1).describe("Mes objetivo del plan (ej. Enero 2027)"),
        },
      },
      ({ mes }) => ({
        messages: [
          {
            role: "user",
            content: {
              type: "text",
              text:
                `Construye el plan comercial de campañas para ${mes} siguiendo este orden:\n` +
                `1. Llama evaluar_k() y explica la tabla de codo (inercia) y silueta.\n` +
                `2. Ejecuta segmentar_clientes(k) con el k justificado (nunca fijo).\n` +
                `3. Para cada segmento llama describir_segmento(segmento_id) y proponer_campana(segmento_id).\n` +
                `4. Resume los canales, descuentos, mensajes y métricas de éxito sin usar jerga innecesaria.`,
            },
          },
        ],
      }),
    );

    server.registerPrompt(
      "explicar_segmentacion",
      {
        title: "Explicar segmentación vigente",
        description: "Explica a un gerente, sin jerga técnica, por qué se eligió k y qué distingue a cada segmento.",
      },
      () => ({
        messages: [
          {
            role: "user",
            content: {
              type: "text",
              text:
                "Lee el recurso marketing://segmentacion/actual y explica al gerente, en lenguaje de negocio claro y sin jerga matemática, " +
                "por qué se eligió ese número de grupos (k), cuál es la calidad general de separación y qué diferencia a cada segmento.",
            },
          },
        ],
      }),
    );

    server.registerPrompt(
      "plan_de_retencion",
      {
        title: "Plan de retención de clientes",
        description: "Encadena clientes_en_riesgo, describir_segmento y proponer_campana.",
        argsSchema: {
          segmento_id: z.string().optional().describe("ID de segmento opcional para enfocar la retención"),
        },
      },
      ({ segmento_id }) => ({
        messages: [
          {
            role: "user",
            content: {
              type: "text",
              text:
                `Prepara un plan de retención${segmento_id ? ` enfocado en el segmento ${segmento_id}` : ""}:\n` +
                `1. Llama clientes_en_riesgo(${segmento_id ? `segmento_id=${segmento_id}` : ""}).\n` +
                `2. Si hay segmentación vigente, llama describir_segmento para los grupos afectados.\n` +
                `3. Llama proponer_campana con objetivo de retención y muestra versión y fecha de corte del modelo ONNX.`,
            },
          },
        ],
      }),
    );

    return server;
  }
}

export function createHttpServer(
  service: MarketingService,
  artifacts: ArtifactStore,
  validator: AuthValidator,
): http.Server {
  return http.createServer(async (req, res) => {
    try {
      const reqUrl = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);

      if (req.method === "GET" && reqUrl.pathname === "/healthz") {
        const rep = artifacts.getLoadReport();
        writeJSON(res, 200, {
          status: "ok",
          service: "marketing-mcp",
          version: "1.0.0",
          artifacts: {
            manifest_format: rep.manifestFormat,
            manifest_run_id: rep.manifestRunId,
            manifest_fecha_corte: rep.manifestCorte,
            manifest_es_fixture: rep.manifestEsFixture,
            require_run_match: rep.requireRunMatch,
            sha256_verified: rep.sha256Verified,
            abandono_ready: rep.abandono.ready,
            abandono_version: rep.abandono.version,
            abandono_run_id: rep.abandono.run_id,
            abandono_fecha_corte: rep.abandono.fecha_corte,
            abandono_es_fixture: rep.abandono.es_fixture,
            abandono_error: rep.abandono.error,
            reglas_ready: rep.reglas.ready,
            reglas_version: rep.reglas.version,
            reglas_run_id: rep.reglas.run_id,
            reglas_fecha_corte: rep.reglas.fecha_corte,
            reglas_es_fixture: rep.reglas.es_fixture,
            reglas_error: rep.reglas.error,
          },
        });
        return;
      }

      if (reqUrl.pathname !== "/mcp") {
        writeJSON(res, 404, { error: { code: "NOT_FOUND", message: "Ruta no encontrada." } });
        return;
      }

      let claims: AuthClaims;
      try {
        claims = await validator.verifyRequest(req);
      } catch (err) {
        if (err instanceof AuthError) {
          writeJSON(res, err.statusCode, { error: { code: err.code, message: err.message } });
          return;
        }
        writeJSON(res, 401, { error: { code: "UNAUTHORIZED", message: "No autorizado." } });
        return;
      }

      if (req.method === "POST") {
        const body = await readJsonBody(req);
        const mcpServer = service.buildMcpServerForClaims(claims);
        const transport = new StreamableHTTPServerTransport({
          sessionIdGenerator: undefined,
          enableJsonResponse: true,
        });
        res.on("close", () => {
          void transport.close();
          void mcpServer.close();
        });
        await mcpServer.connect(transport);
        await transport.handleRequest(req, res, body);
        return;
      }

      // Stateless mode rejects GET/DELETE session streams with 405 per MCP spec.
      writeJSON(res, 405, { error: { code: "METHOD_NOT_ALLOWED", message: "Método HTTP no permitido en modo stateless." } });
    } catch (err) {
      if (!res.headersSent) {
        writeJSON(res, 500, {
          error: { code: "INTERNAL_ERROR", message: "Error interno procesando la solicitud MCP." },
        });
      }
      // Log mínimo sin exponer tokens ni secretos
      console.error("[marketing-mcp] error:", (err as Error).message);
    }
  });
}
