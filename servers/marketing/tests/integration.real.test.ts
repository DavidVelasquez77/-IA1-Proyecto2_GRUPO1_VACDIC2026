import path from "node:path";
import { describe, expect, it } from "vitest";
import { ArtifactStore, computeClientChurnFeatures } from "../src/artifacts.js";
import { evaluateK, segmentClients } from "../src/clustering.js";
import { BaseDatosMCPClient } from "../src/dbClient.js";
import { findRelatedProducts } from "../src/recommendations.js";

const REAL_RUN_DIR = path.resolve(
  import.meta.dirname,
  "../../../fase2/docs/evidencias/corrida-pc2/paquete/models",
);
const BD_URL = (process.env.MARKETING_TEST_BASE_DATOS_URL ?? "").trim();
const JWT_SECRET = (process.env.MARKETING_TEST_JWT_SECRET ?? "").trim();

describe.skipIf(!BD_URL || !JWT_SECRET)("Integración real Marketing <-> Base de datos MCP (:8004) <-> PostgreSQL (pc2-final-002)", () => {
  it("consume RFM real, infiere riesgo ONNX de pc2-final-002 y filtra receta/stock real en productos_relacionados", async () => {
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

    const artifacts = new ArtifactStore(REAL_RUN_DIR);
    const rep = await artifacts.load(true);
    expect(rep.abandono.ready).toBe(true);
    expect(rep.reglas.ready).toBe(true);
    expect(rep.sha256Verified).toBe(true);
    expect(rep.manifestRunId).toBe("pc2-final-002");

    // Riesgo real al corte 2026-11-29 con cliente 1
    const lines = await db.fetchClientSaleLines("2026-11-29", 1);
    expect(lines.length).toBeGreaterThan(0);
    const feats = computeClientChurnFeatures(lines, "2026-11-29");
    const pred = await artifacts.predictClient(1, feats);
    expect(pred.run_id).toBe("pc2-final-002");
    expect(pred.fecha_corte).toBe("2026-11-29");
    expect(pred.es_fixture).toBe(false);
    expect(pred.probabilidad_abandono).toBeGreaterThanOrEqual(0);
    expect(pred.probabilidad_abandono).toBeLessThanOrEqual(1);

    // Recomendaciones reales Multiversina -> Suero oral
    const cliRec = await findRelatedProducts(artifacts, db, "Multiversina", "cliente", 5);
    expect(cliRec.producto_resuelto_id).toBe(18);
    expect(cliRec.run_id).toBe("pc2-final-002");
    expect(cliRec.es_fixture).toBe(false);
    expect(cliRec.recomendaciones.every((r) => !r.requiere_receta && r.disponible)).toBe(true);
  });
});
