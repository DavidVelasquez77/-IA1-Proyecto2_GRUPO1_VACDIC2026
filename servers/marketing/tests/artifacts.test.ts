import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ArtifactStore } from "../src/artifacts.js";
import { findRelatedProducts } from "../src/recommendations.js";
import type { DataProvider, ProductInventoryRow } from "../src/types.js";

const FIXTURES_DIR = path.resolve(import.meta.dirname, "../fixtures/models");

function makeMockDB(inventory: ProductInventoryRow[]): DataProvider {
  return {
    async fetchClientRFM() {
      return [];
    },
    async fetchClientSaleLines() {
      return [];
    },
    async resolveProducts(query: string) {
      if (query.toLowerCase() === "antigripal") {
        return [{ producto_id: 5, nombre: "Antigripal", presentacion: "sobres x 10", requiere_receta: false }];
      }
      return [];
    },
    async fetchInventoryByProductIds(ids: number[]) {
      return inventory.filter((row) => ids.includes(row.producto_id));
    },
  };
}

describe("Artefactos ONNX, paridad Python-TS, errores y filtro de recomendaciones", () => {
  it("carga model.onnx y reglas.json reales y mantiene paridad <= 1e-5 con Python (completo y con NaN)", async () => {
    const store = new ArtifactStore(FIXTURES_DIR);
    const report = await store.load(false);
    expect(report.abandono.ready).toBe(true);
    expect(report.reglas.ready).toBe(true);
    expect(report.abandono.es_fixture).toBe(true);

    const rawMetrics = JSON.parse(
      fs.readFileSync(path.join(FIXTURES_DIR, "abandono/metrics.json"), "utf-8"),
    ) as {
      paridad_fixture_python: {
        vector_completo: { values: number[]; prob_onnx_py: number };
        vector_con_nan_antiguedad: { values: Array<number | null>; prob_onnx_py: number };
      };
    };

    const full = await store.predictRawVector(rawMetrics.paridad_fixture_python.vector_completo.values);
    expect(Math.abs(full.probabilidad - rawMetrics.paridad_fixture_python.vector_completo.prob_onnx_py)).toBeLessThanOrEqual(1e-5);

    const withNan = await store.predictRawVector(rawMetrics.paridad_fixture_python.vector_con_nan_antiguedad.values);
    expect(Math.abs(withNan.probabilidad - rawMetrics.paridad_fixture_python.vector_con_nan_antiguedad.prob_onnx_py)).toBeLessThanOrEqual(1e-5);
    expect(full.enRiesgo).toBe(true);
    expect(withNan.enRiesgo).toBe(false);
  });

  it("maneja artefactos faltantes o corruptos sin tumbar el servidor", async () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "mkt-bad-models-"));
    try {
      fs.mkdirSync(path.join(tmp, "abandono"), { recursive: true });
      fs.mkdirSync(path.join(tmp, "reglas"), { recursive: true });
      fs.writeFileSync(path.join(tmp, "abandono", "model.onnx"), "no-es-un-onnx-valido");
      fs.writeFileSync(path.join(tmp, "abandono", "metrics.json"), "{}");
      fs.writeFileSync(path.join(tmp, "reglas", "reglas.json"), "{ json roto");

      const store = new ArtifactStore(tmp);
      const rep = await store.load(false);
      expect(rep.abandono.ready).toBe(false);
      expect(rep.abandono.error).toContain("MODEL_UNAVAILABLE");
      expect(rep.reglas.ready).toBe(false);
      expect(rep.reglas.error).toContain("RULES_UNAVAILABLE");
      expect(() => store.getChurnMetrics()).toThrow(/MODEL_UNAVAILABLE/);
      expect(() => store.getRulesPackage()).toThrow(/RULES_UNAVAILABLE/);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });

  it("filtra receta, stock cero e ignora multi_antecedente ANTES de recortar a n para cliente", async () => {
    const store = new ArtifactStore(FIXTURES_DIR);
    await store.load(false);

    // Paquete #14 para Antigripal (5):
    //   lift 4.0 -> 7 (Pañuelos, libre, stock 20)   [PERMITIDO]
    //   lift 3.2 -> [5,8]->[7] multi_antecedente     [IGNORADO en consulta simple]
    //   lift 2.8 -> 11 (Amoxicilina, receta=true)    [EXCLUIDO para cliente]
    //   lift 2.5 -> 8 (Vitamina C, libre, stock 15)  [PERMITIDO]
    //   lift 1.5 -> 1 (Aspirina, libre, stock 0)     [EXCLUIDO para cliente]
    const mockDb = makeMockDB([
      { producto_id: 7, producto: "Pañuelos desechables", principio_activo: "no aplica", presentacion: "caja x 100", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 20 },
      { producto_id: 11, producto: "Amoxicilina", principio_activo: "amoxicilina", presentacion: "cápsulas 500 mg x 21", requiere_receta: true, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 30 },
      { producto_id: 8, producto: "Vitamina C", principio_activo: "ácido ascórbico", presentacion: "tabletas efervescentes x 10", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 15 },
      { producto_id: 1, producto: "Aspirina", principio_activo: "ácido acetilsalicílico", presentacion: "tabletas 500 mg x 20", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 0 },
    ]);

    const cli = await findRelatedProducts(store, mockDb, "Antigripal", "cliente", 2);
    expect(cli.recomendaciones.map((r) => r.producto_id)).toEqual([7, 8]);
    expect(cli.filtrados_omitidos).toBe(2);
    expect(cli.reglas_version).toBe("reglas-v1.0.0-fixture");
    expect(cli.es_fixture).toBe(true);
    expect(cli.recomendaciones.every((r) => !r.requiere_receta && r.disponible)).toBe(true);

    const ger = await findRelatedProducts(store, mockDb, "Antigripal", "gerente", 2);
    expect(ger.recomendaciones.map((r) => r.producto_id)).toEqual([7, 11]);
    expect(ger.nota_negocio).toContain("no sustituye a la tarjeta de Medicina");
  });
});
