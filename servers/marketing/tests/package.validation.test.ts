import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ArtifactStore, validatePackageDir } from "../src/artifacts.js";
import { findRelatedProducts } from "../src/recommendations.js";
import type { DataProvider, ProductInventoryRow } from "../src/types.js";

const CORRIDA_PC2_MODELS = path.resolve(
  import.meta.dirname,
  "../../../fase2/docs/evidencias/corrida-pc2/paquete/models",
);

function copyDir(src: string, dst: string): void {
  fs.cpSync(src, dst, { recursive: true });
}

function makeTempPkgCopy(): string {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "mkt-pkg20-"));
  copyDir(CORRIDA_PC2_MODELS, dir);
  return dir;
}

function makeMockInventoryProvider(): DataProvider {
  const catalog = [
    { producto_id: 5, nombre: "Antigripal", presentacion: "sobres x 10", requiere_receta: false },
    { producto_id: 18, nombre: "Multiversina", presentacion: "tabletas 50 mg x 12", requiere_receta: false },
    { producto_id: 17, nombre: "Vibranium-C", presentacion: "tabletas efervescentes x 10", requiere_receta: false },
  ];
  const inv: ProductInventoryRow[] = [
    { producto_id: 9, producto: "Suero oral", principio_activo: "sales rehidratación", presentacion: "sobre 1 L", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 15 },
    { producto_id: 7, producto: "Pañuelos desechables", principio_activo: "no aplica", presentacion: "caja x 100", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 0 }, // stock 0 -> excluir para cliente
    { producto_id: 6, producto: "Jarabe para la tos", principio_activo: "dextrometorfano", presentacion: "frasco 120 ml", requiere_receta: true, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 12 }, // receta -> excluir para cliente
    { producto_id: 8, producto: "Vitamina C", principio_activo: "ácido ascórbico", presentacion: "tabletas efervescentes x 10", requiere_receta: false, sucursal_id: 1, sucursal: "Zona 1", region: "Metropolitana", estado_sucursal: "abierta", fecha_vigencia: "2026-11-30", existencias: 8 },
  ];
  return {
    async fetchClientRFM() { return []; },
    async fetchClientSaleLines() { return []; },
    async resolveProducts(q) {
      return catalog.filter((p) => p.nombre.toLowerCase() === q.toLowerCase());
    },
    async fetchInventoryByProductIds(ids) {
      return inv.filter((r) => ids.includes(r.producto_id));
    },
  };
}

describe("Issue #20 · Validador de paquete versionado, consistencia de corrida y rechazos", () => {
  it("valida la corrida real pc2-final-002 (SHA-256, tensores ONNX, reglas, margen y paridad <= 1e-5)", async () => {
    const res = await validatePackageDir(CORRIDA_PC2_MODELS, { strictManifest: true });
    expect(res.errors).toEqual([]);
    expect(res.valid).toBe(true);
    expect(res.manifestFormat).toBe("pipeline_v1");
    expect(res.run_id).toBe("pc2-final-002");
    expect(res.fecha_corte).toBe("2026-11-29");
    expect(res.es_fixture).toBe(false);
    expect(res.abandono.version_modelo).toBe("abandono-v1.0.0-20261129");
    expect(res.reglas.reglas_version).toBe("reglas-v1.0.0");
    expect(res.reglas.total_reglas).toBe(8);
    expect(res.reglas.con_propuestas_margen).toBe(true);
    expect(Object.keys(res.sha256_verificados).length).toBe(4);
    expect(Object.values(res.sha256_verificados).every((c) => c.ok)).toBe(true);
    expect(res.paridad_onnx.length).toBe(2);
    expect(res.paridad_onnx.every((c) => c.ok && c.diff_abs <= 1e-5)).toBe(true);

    const store = new ArtifactStore(CORRIDA_PC2_MODELS);
    const rep = await store.load(true);
    expect(rep.abandono.ready).toBe(true);
    expect(rep.reglas.ready).toBe(true);
    expect(rep.sha256Verified).toBe(true);
    expect(rep.manifestRunId).toBe("pc2-final-002");
    expect(rep.manifestCorte).toBe("2026-11-29");
    expect(rep.manifestEsFixture).toBe(false);
  });

  it("rechaza paquete incompleto (sin reglas/metrics.json o sin manifest.json)", async () => {
    const tmp1 = makeTempPkgCopy();
    const tmp2 = makeTempPkgCopy();
    try {
      fs.unlinkSync(path.join(tmp1, "reglas/metrics.json"));
      const r1 = await validatePackageDir(tmp1, { strictManifest: true });
      expect(r1.valid).toBe(false);
      expect(r1.errors.join(" ")).toMatch(/reglas\/metrics\.json/i);

      fs.unlinkSync(path.join(tmp2, "manifest.json"));
      const r2 = await validatePackageDir(tmp2, { strictManifest: true });
      expect(r2.valid).toBe(false);
      expect(r2.errors.join(" ")).toMatch(/manifest\.json/i);

      const store = new ArtifactStore(tmp2);
      const rep = await store.load(true);
      expect(rep.abandono.ready).toBe(false);
      expect(rep.reglas.ready).toBe(false);
      expect(rep.abandono.error).toContain("MANIFEST_MISSING");
    } finally {
      fs.rmSync(tmp1, { recursive: true, force: true });
      fs.rmSync(tmp2, { recursive: true, force: true });
    }
  });

  it("rechaza archivo alterado (SHA-256 inválido)", async () => {
    const tmp = makeTempPkgCopy();
    try {
      const reglasPath = path.join(tmp, "reglas/reglas.json");
      const obj = JSON.parse(fs.readFileSync(reglasPath, "utf-8"));
      obj.reglas[0].lift = 99.0;
      fs.writeFileSync(reglasPath, JSON.stringify(obj, null, 2));

      const res = await validatePackageDir(tmp, { strictManifest: true });
      expect(res.valid).toBe(false);
      expect(res.errors.join(" ")).toMatch(/SHA-256/i);

      const store = new ArtifactStore(tmp);
      const rep = await store.load(true);
      expect(rep.reglas.ready).toBe(false);
      expect(rep.abandono.ready).toBe(true); // fallo controlado aislado
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  });

  it("rechaza corridas mezcladas, fecha_corte distinta, schema_version incompatible y path traversal", async () => {
    const tmpMixed = makeTempPkgCopy();
    const tmpSchema = makeTempPkgCopy();
    const tmpTrav = makeTempPkgCopy();
    try {
      // Corrida mezclada en manifest
      const mPath = path.join(tmpMixed, "manifest.json");
      const m = JSON.parse(fs.readFileSync(mPath, "utf-8"));
      m.run_id = "otra-corrida-999";
      fs.writeFileSync(mPath, JSON.stringify(m, null, 2));
      const rMixed = await validatePackageDir(tmpMixed, { strictManifest: true });
      expect(rMixed.valid).toBe(false);
      expect(rMixed.errors.join(" ")).toMatch(/run_id/i);
      const storeMixed = new ArtifactStore(tmpMixed);
      const repMixed = await storeMixed.load(true);
      expect(repMixed.abandono.ready).toBe(false);
      expect(repMixed.reglas.ready).toBe(false);

      // schema_version incompatible (2.0)
      const msPath = path.join(tmpSchema, "manifest.json");
      const ms = JSON.parse(fs.readFileSync(msPath, "utf-8"));
      ms.schema_version = "2.0";
      fs.writeFileSync(msPath, JSON.stringify(ms, null, 2));
      const rSchema = await validatePackageDir(tmpSchema, { strictManifest: true });
      expect(rSchema.valid).toBe(false);
      expect(rSchema.errors.join(" ")).toMatch(/incompatible/i);

      // Path traversal
      const mtPath = path.join(tmpTrav, "manifest.json");
      const mt = JSON.parse(fs.readFileSync(mtPath, "utf-8"));
      mt.artefactos.reglas.reglas = "../../etc/passwd";
      fs.writeFileSync(mtPath, JSON.stringify(mt, null, 2));
      const rTrav = await validatePackageDir(tmpTrav, { strictManifest: true });
      expect(rTrav.valid).toBe(false);
      expect(rTrav.errors.join(" ")).toMatch(/fuera de la carpeta/i);
    } finally {
      fs.rmSync(tmpMixed, { recursive: true, force: true });
      fs.rmSync(tmpSchema, { recursive: true, force: true });
      fs.rmSync(tmpTrav, { recursive: true, force: true });
    }
  });

  it("filtra estrictamente receta y stock cero para cliente en productos_relacionados con reglas reales de pc2-final-002", async () => {
    const store = new ArtifactStore(CORRIDA_PC2_MODELS);
    await store.load(true);
    const db = makeMockInventoryProvider();

    // Antigripal (5) en pc2-final-002 -> Pañuelos (7, stock 0) y Jarabe (6, receta=true)
    const cliAnt = await findRelatedProducts(store, db, "Antigripal", "cliente", 5);
    expect(cliAnt.run_id).toBe("pc2-final-002");
    expect(cliAnt.fecha_corte).toBe("2026-11-29");
    expect(cliAnt.es_fixture).toBe(false);
    expect(cliAnt.recomendaciones).toEqual([]);
    expect(cliAnt.filtrados_omitidos).toBe(2);

    // Gerente sí ve ambas reglas históricas
    const gerAnt = await findRelatedProducts(store, db, "Antigripal", "gerente", 5);
    expect(gerAnt.recomendaciones.map((r) => r.producto_id)).toEqual([7, 6]);

    // Multiversina (18) -> Suero oral (9, libre, stock 15) -> permitido para cliente, sin costo/margen
    const cliMult = await findRelatedProducts(store, db, "Multiversina", "cliente", 5);
    expect(cliMult.recomendaciones.map((r) => r.producto_id)).toEqual([9]);
    const serialized = JSON.stringify(cliMult);
    expect(serialized).not.toContain("costo");
    expect(serialized).not.toContain("margen");
  });
});
