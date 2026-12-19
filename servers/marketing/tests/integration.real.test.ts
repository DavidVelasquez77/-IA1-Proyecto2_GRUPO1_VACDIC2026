import path from "node:path";
import { describe, expect, it } from "vitest";
import { ArtifactStore } from "../src/artifacts.js";
import { evaluateK, segmentClients } from "../src/clustering.js";
import { BaseDatosMCPClient } from "../src/dbClient.js";
import { findRelatedProducts } from "../src/recommendations.js";

const FIXTURES_DIR = path.resolve(import.meta.dirname, "../fixtures/models");
const BD_URL = (process.env.MARKETING_TEST_BASE_DATOS_URL ?? "").trim();
const JWT_SECRET = (process.env.MARKETING_TEST_JWT_SECRET ?? "").trim();

describe.skipIf(!BD_URL || !JWT_SECRET)("Integración real Marketing <-> Base de datos MCP (:8004) <-> PostgreSQL", () => {
  it("consume los 120 clientes RFM reales, ejecuta K-means y filtra receta/stock real en productos_relacionados", async () => {
    const db = new BaseDatosMCPClient({
      endpointUrl: BD_URL,
      jwtSecret: JWT_SECRET,
      jwtIssuer: "robotin",
      serviceSub: "svc-marketing",
      pageSize: 50, // fuerza paginación determinista (3 páginas para 120 clientes)
    });

    const rfm = await db.fetchClientRFM();
    expect(rfm.length).toBe(120);

    const ev = evaluateK(rfm, 2, 6);
    expect(ev.tabla.length).toBe(5);
    const seg = segmentClients(rfm, ev.k_sugerido);
    expect(seg.total_clientes).toBe(120);
    expect(seg.segmentos.reduce((s, g) => s + g.tamano, 0)).toBe(120);

    const artifacts = new ArtifactStore(FIXTURES_DIR);
    await artifacts.load(false);

    const cliRec = await findRelatedProducts(artifacts, db, "Antigripal", "cliente", 5);
    expect(cliRec.producto_resuelto_id).toBe(5);
    expect(cliRec.recomendaciones.every((r) => !r.requiere_receta && r.disponible)).toBe(true);
    expect(cliRec.recomendaciones.some((r) => r.producto_id === 11)).toBe(false); // Amoxicilina excluida

    const gerRec = await findRelatedProducts(artifacts, db, "Antigripal", "gerente", 5);
    expect(gerRec.recomendaciones.some((r) => r.producto_id === 11)).toBe(true); // Gerente sí ve la regla histórica con receta
  });
});
