import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { mintServiceToken } from "./auth.js";
import type {
  BaseDatosQueryResult,
  ClientRFMRow,
  ClientSaleLine,
  DataProvider,
  ProductInventoryRow,
} from "./types.js";

function sqlEscapeLiteral(raw: string): string {
  return raw.replace(/'/g, "''");
}

function daysBetweenISO(fromISO: string, toISO: string): number {
  const a = new Date(`${fromISO.slice(0, 10)}T00:00:00Z`).getTime();
  const b = new Date(`${toISO.slice(0, 10)}T00:00:00Z`).getTime();
  return Math.max(0, Math.round((b - a) / 86_400_000));
}

function rowsToObjects(res: BaseDatosQueryResult): Array<Record<string, unknown>> {
  return res.filas.map((row) => {
    const obj: Record<string, unknown> = {};
    res.columnas.forEach((col, i) => {
      obj[col] = row[i];
    });
    return obj;
  });
}

function parseQueryResult(toolResult: {
  isError?: boolean;
  structuredContent?: Record<string, unknown>;
  content?: Array<{ type: string; text?: string }>;
}): BaseDatosQueryResult {
  if (toolResult.isError) {
    const msg = toolResult.content?.find((c) => c.type === "text")?.text ?? "Error en Base de datos MCP";
    throw new Error(msg);
  }
  if (toolResult.structuredContent && Array.isArray(toolResult.structuredContent.columnas)) {
    return toolResult.structuredContent as unknown as BaseDatosQueryResult;
  }
  const text = toolResult.content?.find((c) => c.type === "text")?.text;
  if (!text) {
    throw new Error("Respuesta vacía del servidor de Base de datos MCP");
  }
  return JSON.parse(text) as BaseDatosQueryResult;
}

export interface BaseDatosClientOptions {
  endpointUrl: string;
  jwtSecret: string;
  jwtIssuer: string;
  serviceSub: string;
  pageSize: number;
}

/**
 * Cliente MCP interno de Marketing hacia Base de datos (:8004/mcp).
 * Usa exclusivamente un token de servicio con rol gerente; esa identidad
 * nunca se expone ni eleva permisos al usuario que llama a Marketing.
 */
export class BaseDatosMCPClient implements DataProvider {
  private readonly opts: BaseDatosClientOptions;
  private cachedToken: { token: string; expiresAt: number } | null = null;

  constructor(opts: BaseDatosClientOptions) {
    this.opts = opts;
  }

  private async getServiceToken(): Promise<string> {
    const now = Date.now();
    if (this.cachedToken && this.cachedToken.expiresAt - now > 30_000) {
      return this.cachedToken.token;
    }
    const token = await mintServiceToken(
      this.opts.jwtSecret,
      this.opts.jwtIssuer,
      this.opts.serviceSub,
      "gerente",
      300,
    );
    this.cachedToken = { token, expiresAt: now + 300_000 };
    return token;
  }

  private async withClient<T>(operation: (client: Client) => Promise<T>): Promise<T> {
    const token = await this.getServiceToken();
    const transport = new StreamableHTTPClientTransport(new URL(this.opts.endpointUrl), {
      requestInit: {
        headers: {
          Authorization: `Bearer ${token}`,
        },
      },
    });
    const client = new Client({ name: "marketing-db-client", version: "1.0.0" });
    try {
      await client.connect(transport);
      return await operation(client);
    } finally {
      await client.close().catch(() => undefined);
    }
  }

  private async query(client: Client, sql: string, limite: number): Promise<BaseDatosQueryResult> {
    const result = await client.callTool({ name: "consultar", arguments: { sql, limite } });
    return parseQueryResult(result as Parameters<typeof parseQueryResult>[0]);
  }

  async consultar(sql: string, limite = this.opts.pageSize): Promise<BaseDatosQueryResult> {
    return this.withClient((client) => this.query(client, sql, limite));
  }

  /** Paginación determinista verificando `truncado` para no omitir registros. */
  async fetchAllRows(baseSelectSQL: string, idColumn: string): Promise<Array<Record<string, unknown>>> {
    return this.withClient(async (client) => {
      const collected: Array<Record<string, unknown>> = [];
      const maxPages = 500;
      for (let page = 0; page < maxPages; page++) {
        const pagedSQL = `${baseSelectSQL} ORDER BY ${idColumn} ASC LIMIT ${this.opts.pageSize} OFFSET ${collected.length}`;
        const res = await this.query(client, pagedSQL, this.opts.pageSize);
        const rows = rowsToObjects(res);
        collected.push(...rows);
        if (rows.length < this.opts.pageSize && !res.truncado) {
          return collected;
        }
        if (rows.length === 0) {
          throw new Error("Base de datos indicó una página truncada sin filas.");
        }
      }
      throw new Error("Se alcanzó el límite de páginas antes de completar la consulta de Base de datos.");
    });
  }

  async fetchClientRFM(referenceDate?: string): Promise<ClientRFMRow[]> {
    const rows = await this.fetchAllRows(
      `SELECT cliente_id, ultima_compra, frecuencia_ventas, monto_total, ticket_promedio,
              categoria_preferida, sucursal_habitual_id, sucursal_habitual,
              lineas_con_descuento, total_lineas, pct_uso_promocion,
              afiliado_lealtad, fecha_registro
       FROM farmacia.vw_marketing_clientes_rfm`,
      "cliente_id",
    );

    // Si no se fija fecha de referencia, se usa la última compra observada en el dataset
    // (evita sesgos por reloj del sistema frente a snapshots históricos).
    const maxDate =
      referenceDate ??
      rows.reduce<string>((acc, r) => {
        const d = String(r.ultima_compra ?? "").slice(0, 10);
        return d > acc ? d : acc;
      }, "2026-01-01");

    return rows.map((r) => {
      const ultimaCompra = String(r.ultima_compra ?? "").slice(0, 10);
      return {
        cliente_id: Number(r.cliente_id),
        ultima_compra: ultimaCompra,
        recencia_dias: daysBetweenISO(ultimaCompra, maxDate),
        frecuencia_ventas: Number(r.frecuencia_ventas ?? 0),
        monto_total: Number(r.monto_total ?? 0),
        ticket_promedio: Number(r.ticket_promedio ?? 0),
        categoria_preferida: String(r.categoria_preferida ?? "sin_categoria"),
        sucursal_habitual_id: r.sucursal_habitual_id == null ? null : Number(r.sucursal_habitual_id),
        sucursal_habitual: String(r.sucursal_habitual ?? "sin_sucursal"),
        lineas_con_descuento: Number(r.lineas_con_descuento ?? 0),
        total_lineas: Number(r.total_lineas ?? 0),
        pct_uso_promocion: Number(r.pct_uso_promocion ?? 0),
        afiliado_lealtad: r.afiliado_lealtad ? 1 : 0,
        fecha_registro: String(r.fecha_registro ?? "").slice(0, 10),
      };
    });
  }

  async fetchClientSaleLines(cutoffDate: string, clienteId?: number): Promise<ClientSaleLine[]> {
    const safeCutoff = sqlEscapeLiteral(cutoffDate.slice(0, 10));
    const whereClient = clienteId !== undefined ? `AND dv.cliente_id = ${Math.trunc(clienteId)}` : "";
    const sql = `
      SELECT
        dv.detalle_id,
        dv.cliente_id,
        dv.venta_id,
        dv.fecha::date AS fecha,
        dv.categoria,
        dv.cantidad,
        dv.precio_unitario,
        dv.descuento,
        ca.afiliado_lealtad,
        ca.fecha_registro
      FROM farmacia.vw_detalle_ventas dv
      JOIN farmacia.vw_clientes_analisis ca ON ca.cliente_id = dv.cliente_id
      WHERE dv.cliente_id IS NOT NULL
        AND dv.fecha::date <= DATE '${safeCutoff}'
        ${whereClient}
    `;
    const rows = await this.fetchAllRows(sql, "dv.detalle_id");
    return rows.map((r) => ({
      cliente_id: Number(r.cliente_id),
      venta_id: Number(r.venta_id),
      fecha: String(r.fecha ?? "").slice(0, 10),
      categoria: String(r.categoria ?? ""),
      cantidad: Number(r.cantidad ?? 0),
      precio_unitario: Number(r.precio_unitario ?? 0),
      descuento: Number(r.descuento ?? 0),
      afiliado_lealtad: Boolean(r.afiliado_lealtad),
      fecha_registro: r.fecha_registro ? String(r.fecha_registro).slice(0, 10) : null,
    }));
  }

  async resolveProducts(query: string): Promise<Array<{ producto_id: number; nombre: string; presentacion: string; requiere_receta: boolean }>> {
    const cleaned = query.trim();
    if (!cleaned) return [];
    const idRequest = /^(?:id[ _-]*)?(\d+)$/i.exec(cleaned);
    if (idRequest) {
      const id = Number(idRequest[1]);
      if (!Number.isInteger(id) || id < 1 || id > 2_147_483_647) return [];
      const response = await this.consultar(
        "SELECT producto_id, nombre, presentacion, requiere_receta " +
        "FROM farmacia.vw_catalogo_farmaceutico WHERE producto_id = " + id,
        1,
      );
      return rowsToObjects(response).map((row) => ({
        producto_id: Number(row.producto_id),
        nombre: String(row.nombre),
        presentacion: String(row.presentacion),
        requiere_receta: Boolean(row.requiere_receta),
      }));
    }
    const lit = sqlEscapeLiteral(cleaned);
    const sqlExact = `
      SELECT producto_id, nombre, presentacion, requiere_receta
      FROM farmacia.vw_catalogo_farmaceutico
      WHERE LOWER(nombre) = LOWER('${lit}')
         OR LOWER(principio_activo) = LOWER('${lit}')
      ORDER BY producto_id ASC
    `;
    const exact = rowsToObjects(await this.consultar(sqlExact, 50));
    const chosen = exact.length > 0
      ? exact
      : rowsToObjects(
          await this.consultar(
            `SELECT producto_id, nombre, presentacion, requiere_receta
             FROM farmacia.vw_catalogo_farmaceutico
             WHERE LOWER(nombre) LIKE LOWER('%${lit}%')
                OR LOWER(principio_activo) LIKE LOWER('%${lit}%')
             ORDER BY producto_id ASC`,
            50,
          ),
        );
    return chosen.map((r) => ({
      producto_id: Number(r.producto_id),
      nombre: String(r.nombre),
      presentacion: String(r.presentacion),
      requiere_receta: Boolean(r.requiere_receta),
    }));
  }

  async fetchInventoryByProductIds(productIds: number[]): Promise<ProductInventoryRow[]> {
    const safeIds = Array.from(new Set(productIds.filter((n) => Number.isInteger(n) && n > 0)));
    if (safeIds.length === 0) return [];
    const sql = `
      SELECT producto_id, producto, principio_activo, presentacion, requiere_receta,
             sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias
      FROM farmacia.vw_inventario_vigente
      WHERE producto_id IN (${safeIds.join(",")})
      ORDER BY producto_id ASC, sucursal_id ASC
    `;
    const rows = rowsToObjects(await this.consultar(sql, 500));
    return rows.map((r) => ({
      producto_id: Number(r.producto_id),
      producto: String(r.producto),
      principio_activo: String(r.principio_activo),
      presentacion: String(r.presentacion),
      requiere_receta: Boolean(r.requiere_receta),
      sucursal_id: Number(r.sucursal_id),
      sucursal: String(r.sucursal),
      region: String(r.region),
      estado_sucursal: String(r.estado_sucursal),
      fecha_vigencia: String(r.fecha_vigencia ?? "").slice(0, 10),
      existencias: Number(r.existencias ?? 0),
    }));
  }
}
