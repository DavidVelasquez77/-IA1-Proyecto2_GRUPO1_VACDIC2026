import type { ArtifactStore } from "./artifacts.js";
import type { DataProvider, UserRole } from "./types.js";

export interface RelatedProductItem {
  producto_id: number;
  producto: string;
  presentacion: string;
  requiere_receta: boolean;
  disponible: boolean;
  soporte: number;
  confianza: number;
  lift: number;
}

export interface RelatedProductsResult {
  producto_consultado: string;
  producto_resuelto_id: number | null;
  recomendaciones: RelatedProductItem[];
  filtrados_omitidos: number;
  reglas_version: string;
  run_id: string;
  fecha_corte: string;
  es_fixture: boolean;
  nota_negocio: string;
}

/**
 * Resuelve productos relacionados aplicando reglas de negocio estrictas:
 *  - Solo reglas `simple` con 1 antecedente y `lift > 1.0`.
 *  - Orden determinista: lift DESC, confianza DESC, soporte DESC, consecuente_id ASC.
 *  - Validación de receta y existencias vigentes en Base de datos ANTES de cortar a `n`.
 *  - Para `cliente`, excluye estrictamente productos con receta, sin stock o sin disponibilidad verificada.
 */
export async function findRelatedProducts(
  artifacts: ArtifactStore,
  db: DataProvider,
  query: string,
  callerRole: UserRole,
  n = 5,
): Promise<RelatedProductsResult> {
  if (!Number.isInteger(n) || n < 1 || n > 20) {
    throw new Error("El parámetro n debe ser un entero entre 1 y 20.");
  }

  const pkg = artifacts.getRulesPackage();
  const matches = await db.resolveProducts(query);
  if (matches.length === 0) {
    return {
      producto_consultado: query,
      producto_resuelto_id: null,
      recomendaciones: [],
      filtrados_omitidos: 0,
      reglas_version: pkg.reglas_version,
      run_id: pkg.run_id,
      fecha_corte: pkg.fecha_corte,
      es_fixture: Boolean(pkg.es_fixture),
      nota_negocio: "No se encontró el producto consultado en el catálogo vigente.",
    };
  }

  const source = matches[0];
  const candidateRules = pkg.reglas
    .filter(
      (r) =>
        r.tipo_regla === "simple" &&
        r.antecedentes.length === 1 &&
        r.antecedentes[0] === source.producto_id &&
        r.consecuentes.length === 1 &&
        r.consecuentes[0] !== source.producto_id &&
        r.lift > 1.0,
    )
    .sort((a, b) => {
      if (b.lift !== a.lift) return b.lift - a.lift;
      if (b.confianza !== a.confianza) return b.confianza - a.confianza;
      if (b.soporte !== a.soporte) return b.soporte - a.soporte;
      return a.consecuentes[0] - b.consecuentes[0];
    });

  // Deduplicar consecuentes manteniendo la regla de mayor prioridad
  const uniqueRules: typeof candidateRules = [];
  const seen = new Set<number>();
  for (const r of candidateRules) {
    const cid = r.consecuentes[0];
    if (seen.has(cid)) continue;
    seen.add(cid);
    uniqueRules.push(r);
  }

  if (uniqueRules.length === 0) {
    return {
      producto_consultado: query,
      producto_resuelto_id: source.producto_id,
      recomendaciones: [],
      filtrados_omitidos: 0,
      reglas_version: pkg.reglas_version,
      run_id: pkg.run_id,
      fecha_corte: pkg.fecha_corte,
      es_fixture: Boolean(pkg.es_fixture),
      nota_negocio: "No hay reglas de asociación simples con lift > 1 para este producto.",
    };
  }

  const candidateIds = uniqueRules.map((r) => r.consecuentes[0]);
  const invRows = await db.fetchInventoryByProductIds(candidateIds);

  // Agrupar estado vigente por producto_id (solo sucursales abiertas cuentan para disponibilidad)
  const invByProduct = new Map<
    number,
    { nombre: string; presentacion: string; requiereReceta: boolean; stockAbiertas: number }
  >();
  for (const row of invRows) {
    const current = invByProduct.get(row.producto_id) ?? {
      nombre: row.producto,
      presentacion: row.presentacion,
      requiereReceta: row.requiere_receta,
      stockAbiertas: 0,
    };
    if (row.estado_sucursal === "abierta") {
      current.stockAbiertas += Math.max(0, row.existencias);
    }
    invByProduct.set(row.producto_id, current);
  }

  const accepted: RelatedProductItem[] = [];
  let filteredOut = 0;

  for (const rule of uniqueRules) {
    const cid = rule.consecuentes[0];
    const info = invByProduct.get(cid);

    if (!info) {
      // Sin confirmación de disponibilidad vigente -> excluir para cliente
      if (callerRole === "cliente") {
        filteredOut += 1;
        continue;
      }
      accepted.push({
        producto_id: cid,
        producto: rule.consecuentes_nombres[0] ?? `Producto ${cid}`,
        presentacion: "no_verificada",
        requiere_receta: false,
        disponible: false,
        soporte: rule.soporte,
        confianza: rule.confianza,
        lift: rule.lift,
      });
      continue;
    }

    const disponible = info.stockAbiertas > 0;
    if (callerRole === "cliente" && (info.requiereReceta || !disponible)) {
      filteredOut += 1;
      continue;
    }

    accepted.push({
      producto_id: cid,
      producto: info.nombre,
      presentacion: info.presentacion,
      requiere_receta: info.requiereReceta,
      disponible,
      soporte: rule.soporte,
      confianza: rule.confianza,
      lift: rule.lift,
    });
  }

  const finalItems = accepted.slice(0, n);
  const nota =
    callerRole === "cliente"
      ? "Sugerencias comerciales de venta libre con disponibilidad vigente; no sustituyen orientación médica."
      : "Recomendación comercial basada en historial de co-compra; no sustituye a la tarjeta de Medicina.";

  return {
    producto_consultado: query,
    producto_resuelto_id: source.producto_id,
    recomendaciones: finalItems,
    filtrados_omitidos: filteredOut,
    reglas_version: pkg.reglas_version,
    run_id: pkg.run_id,
    fecha_corte: pkg.fecha_corte,
    es_fixture: Boolean(pkg.es_fixture),
    nota_negocio: nota,
  };
}
