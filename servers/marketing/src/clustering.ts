import { kmeans } from "ml-kmeans";
import { describeSegmentBehavior } from "./campaigns.js";
import type {
  ClientRFMRow,
  KEvaluationEntry,
  KEvaluationResult,
  SegmentSummary,
  SegmentationState,
} from "./types.js";

export interface VariableDefinition {
  nombre: string;
  descripcion: string;
  calculo: string;
  escalado: string;
}

export const DEFAULT_CLUSTERING_VARIABLES: readonly string[] = [
  "recencia_dias",
  "frecuencia_ventas",
  "monto_total",
  "ticket_promedio",
  "pct_uso_promocion",
  "afiliado_lealtad",
];

export const VARIABLE_CATALOG: readonly VariableDefinition[] = [
  {
    nombre: "recencia_dias",
    descripcion: "Días transcurridos entre la última compra del cliente y la fecha de referencia.",
    calculo: "reference_date - MAX(venta.fecha)::date",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
  {
    nombre: "frecuencia_ventas",
    descripcion: "Número de transacciones distintas realizadas por el cliente.",
    calculo: "COUNT(DISTINCT venta.venta_id)",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
  {
    nombre: "monto_total",
    descripcion: "Gasto neto acumulado calculado sobre líneas de detalle (sin duplicar venta.total).",
    calculo: "SUM(cantidad * precio_unitario * (1 - descuento / 100.0))",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
  {
    nombre: "ticket_promedio",
    descripcion: "Monto neto promedio por transacción.",
    calculo: "monto_total / frecuencia_ventas",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
  {
    nombre: "pct_uso_promocion",
    descripcion: "Proporción de líneas de compra con descuento mayor que cero.",
    calculo: "lineas_con_descuento / total_lineas",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
  {
    nombre: "afiliado_lealtad",
    descripcion: "Indicador binario de afiliación al programa de lealtad.",
    calculo: "1 si cliente.afiliado_lealtad = true; 0 en caso contrario",
    escalado: "z-score (x - media) / desv_estandar; excluida si desv_estandar == 0",
  },
];

function euclidean(a: number[], b: number[]): number {
  let sum = 0;
  for (let i = 0; i < a.length; i++) {
    const d = (a[i] ?? 0) - (b[i] ?? 0);
    sum += d * d;
  }
  return Math.sqrt(sum);
}

function squaredEuclidean(a: number[], b: number[]): number {
  let sum = 0;
  for (let i = 0; i < a.length; i++) {
    const d = (a[i] ?? 0) - (b[i] ?? 0);
    sum += d * d;
  }
  return sum;
}

export function scaleMatrix(
  rows: ClientRFMRow[],
  requestedVars?: string[],
): {
  matrix: number[][];
  usedVars: string[];
  excludedConstantVars: string[];
  means: Record<string, number>;
  stds: Record<string, number>;
} {
  const allowed = new Set(DEFAULT_CLUSTERING_VARIABLES);
  const vars = (requestedVars && requestedVars.length > 0 ? requestedVars : [...DEFAULT_CLUSTERING_VARIABLES]).map((v) =>
    v.trim(),
  );
  for (const v of vars) {
    if (!allowed.has(v)) {
      throw new Error(`Variable no soportada para clustering: ${v}. Permitidas: ${[...DEFAULT_CLUSTERING_VARIABLES].join(", ")}`);
    }
  }
  if (rows.length === 0) {
    throw new Error("No hay clientes con compras para segmentar.");
  }

  const means: Record<string, number> = {};
  const stds: Record<string, number> = {};
  const usedVars: string[] = [];
  const excludedConstantVars: string[] = [];

  // Imputación simple por media de columna si existiera algún NaN/no finito
  const colValues: Record<string, number[]> = {};
  for (const v of vars) {
    const raw = rows.map((r) => Number((r as unknown as Record<string, unknown>)[v]));
    const finite = raw.filter((x) => Number.isFinite(x));
    if (finite.length === 0) {
      excludedConstantVars.push(v);
      continue;
    }
    const mean = finite.reduce((a, b) => a + b, 0) / finite.length;
    const filled = raw.map((x) => (Number.isFinite(x) ? x : mean));
    const variance = filled.reduce((acc, x) => acc + (x - mean) ** 2, 0) / filled.length;
    const std = Math.sqrt(variance);
    means[v] = mean;
    stds[v] = std;
    if (std < 1e-12) {
      excludedConstantVars.push(v);
    } else {
      usedVars.push(v);
      colValues[v] = filled;
    }
  }

  if (usedVars.length === 0) {
    throw new Error("Todas las variables seleccionadas son constantes o inválidas; no es posible agrupar clientes.");
  }

  const matrix: number[][] = rows.map((_, idx) =>
    usedVars.map((v) => (colValues[v][idx] - means[v]) / stds[v]),
  );

  return { matrix, usedVars, excludedConstantVars, means, stds };
}

export function computeInertia(matrix: number[][], clusters: number[], centroids: number[][]): number {
  let wcss = 0;
  for (let i = 0; i < matrix.length; i++) {
    const c = clusters[i];
    wcss += squaredEuclidean(matrix[i], centroids[c]);
  }
  return Number(wcss.toFixed(4));
}

export function computeSilhouette(matrix: number[][], clusters: number[], k: number): number {
  const n = matrix.length;
  if (n <= 2 || k < 2 || k >= n) return 0;

  const clusterMembers = new Map<number, number[]>();
  for (let i = 0; i < n; i++) {
    const list = clusterMembers.get(clusters[i]) ?? [];
    list.push(i);
    clusterMembers.set(clusters[i], list);
  }
  if (clusterMembers.size < 2) return 0;

  let totalSil = 0;
  for (let i = 0; i < n; i++) {
    const myCluster = clusters[i];
    const myMembers = clusterMembers.get(myCluster) ?? [];
    if (myMembers.length <= 1) {
      continue; // silueta definida como 0 para singleton
    }

    let aSum = 0;
    for (const j of myMembers) {
      if (j !== i) aSum += euclidean(matrix[i], matrix[j]);
    }
    const a = aSum / (myMembers.length - 1);

    let b = Number.POSITIVE_INFINITY;
    for (const [otherCluster, members] of clusterMembers.entries()) {
      if (otherCluster === myCluster || members.length === 0) continue;
      let dSum = 0;
      for (const j of members) {
        dSum += euclidean(matrix[i], matrix[j]);
      }
      const avg = dSum / members.length;
      if (avg < b) b = avg;
    }

    const denom = Math.max(a, b);
    totalSil += denom > 0 ? (b - a) / denom : 0;
  }

  return Number((totalSil / n).toFixed(4));
}

function topCounts(values: string[], limit = 3): string[] {
  const counts = new Map<string, number>();
  for (const v of values) {
    if (!v) continue;
    counts.set(v, (counts.get(v) ?? 0) + 1);
  }
  return [...counts.entries()]
    .sort((a, b) => (b[1] !== a[1] ? b[1] - a[1] : a[0].localeCompare(b[0])))
    .slice(0, limit)
    .map(([label]) => label);
}

export function evaluateK(
  rows: ClientRFMRow[],
  kMin = 2,
  kMax = 10,
  requestedVars?: string[],
): KEvaluationResult {
  const n = rows.length;
  if (n < 3) {
    throw new Error(`Se requieren al menos 3 clientes para evaluar k (recibidos: ${n}).`);
  }
  if (!Number.isInteger(kMin) || !Number.isInteger(kMax) || kMin < 2 || kMax < kMin) {
    throw new Error("Rango de k inválido: se exige k_min entero >= 2 y k_max >= k_min.");
  }

  const effectiveMax = Math.min(kMax, n - 1);
  const effectiveMin = Math.min(kMin, effectiveMax);
  if (effectiveMin > effectiveMax) {
    throw new Error(`Clientes insuficientes (${n}) para el rango [${kMin}, ${kMax}].`);
  }

  const { matrix, usedVars, excludedConstantVars } = scaleMatrix(rows, requestedVars);
  const tabla: KEvaluationEntry[] = [];

  for (let k = effectiveMin; k <= effectiveMax; k++) {
    const res = kmeans(matrix, k, { seed: 42, initialization: "kmeans++", maxIterations: 150 });
    const inercia = computeInertia(matrix, res.clusters, res.centroids);
    const silueta = computeSilhouette(matrix, res.clusters, k);
    tabla.push({ k, inercia, silueta });
  }

  const silhouetteTolerance = 0.005;
  const maximum = tabla.reduce((best, entry) => entry.silueta > best.silueta ? entry : best);
  const selected = tabla.find((entry) => maximum.silueta - entry.silueta <= silhouetteTolerance)!;
  const justification = selected.k === maximum.k
    ? `k=${selected.k} obtuvo la silueta máxima (${selected.silueta.toFixed(4)}).`
    : `k=${maximum.k} obtuvo la silueta máxima (${maximum.silueta.toFixed(4)}). ` +
      `Se sugiere k=${selected.k} (${selected.silueta.toFixed(4)}) porque es el menor k ` +
      `a no más de ${silhouetteTolerance} puntos del máximo.`;

  const adjustedNote =
    effectiveMax < kMax
      ? ` El rango superior se ajustó de ${kMax} a ${effectiveMax} porque hay ${n} clientes (se requiere k < N).`
      : "";

  return {
    k_min_solicitado: kMin,
    k_max_solicitado: kMax,
    k_min_aplicado: effectiveMin,
    k_max_aplicado: effectiveMax,
    total_clientes: n,
    variables_usadas: usedVars,
    variables_excluidas_constantes: excludedConstantVars,
    tabla,
    k_sugerido: selected.k,
    justificacion:
      `${justification} Su inercia es ${selected.inercia.toFixed(2)} sobre ${n} clientes. ` +
      `La tabla permite revisar el codo antes de elegir el k definitivo.${adjustedNote}`,
  };
}

export function segmentClients(
  rows: ClientRFMRow[],
  k: number,
  requestedVars?: string[],
): SegmentationState {
  const n = rows.length;
  if (!Number.isInteger(k) || k < 2) {
    throw new Error("El parámetro k debe ser un entero mayor o igual a 2.");
  }
  if (n <= k) {
    throw new Error(`Clientes insuficientes (${n}) para formar ${k} segmentos; se requiere k < N.`);
  }

  const { matrix, usedVars, excludedConstantVars, means, stds } = scaleMatrix(rows, requestedVars);
  const res = kmeans(matrix, k, { seed: 42, initialization: "kmeans++", maxIterations: 150 });
  const inercia = computeInertia(matrix, res.clusters, res.centroids);
  const silueta = computeSilhouette(matrix, res.clusters, k);

  // Orden estable de cluster IDs por monto_total promedio (o primer centroide si no está)
  const rawClusters = new Map<number, number[]>();
  for (let i = 0; i < n; i++) {
    const cid = res.clusters[i];
    const list = rawClusters.get(cid) ?? [];
    list.push(i);
    rawClusters.set(cid, list);
  }
  const sortVarIdx = Math.max(0, usedVars.indexOf("monto_total"));
  const orderedIds = [...rawClusters.keys()].sort(
    (a, b) => (res.centroids[b]?.[sortVarIdx] ?? 0) - (res.centroids[a]?.[sortVarIdx] ?? 0),
  );
  const remap = new Map<number, number>();
  orderedIds.forEach((oldId, newIdx) => remap.set(oldId, newIdx + 1));

  const scaledCentroids: number[][] = orderedIds.map((oldId) => res.centroids[oldId]);
  const clientAssignments = new Map<number, { segmento_id: number; distancia: number; rfm: ClientRFMRow }>();
  const refDate = rows.reduce<string>((acc, r) => (r.ultima_compra > acc ? r.ultima_compra : acc), "");

  for (let i = 0; i < n; i++) {
    const oldId = res.clusters[i];
    const newId = remap.get(oldId) ?? 1;
    const dist = Number(euclidean(matrix[i], res.centroids[oldId]).toFixed(4));
    clientAssignments.set(rows[i].cliente_id, {
      segmento_id: newId,
      distancia: dist,
      rfm: rows[i],
    });
  }

  const state: SegmentationState = {
    segmentacion_id: `seg-${new Date().toISOString().replace(/[:.]/g, "-")}-k${k}`,
    fecha: new Date().toISOString(),
    fecha_referencia_rfm: refDate,
    k,
    silueta,
    inercia,
    total_clientes: n,
    variables_usadas: usedVars,
    variables_excluidas_constantes: excludedConstantVars,
    means,
    stds,
    scaledCentroids,
    clientAssignments,
    segmentos: [],
  };

  for (let idx = 0; idx < orderedIds.length; idx++) {
    const oldId = orderedIds[idx];
    const segId = idx + 1;
    const memberIndices = rawClusters.get(oldId) ?? [];
    const memberRows = memberIndices.map((i) => rows[i]);
    const centroidOriginal: Record<string, number> = {};

    for (let vIdx = 0; vIdx < usedVars.length; vIdx++) {
      const v = usedVars[vIdx];
      const orig = res.centroids[oldId][vIdx] * stds[v] + means[v];
      centroidOriginal[v] = Number(orig.toFixed(4));
    }

    const summary: SegmentSummary = {
      segmento_id: segId,
      nombre: `Segmento ${segId}`,
      tamano: memberRows.length,
      porcentaje_clientes: Number(((memberRows.length / n) * 100).toFixed(2)),
      centroide_original: centroidOriginal,
      categorias_principales: topCounts(memberRows.map((r) => r.categoria_preferida), 3),
      sucursales_principales: topCounts(memberRows.map((r) => r.sucursal_habitual), 2),
      variables_representativas: [],
    };
    const behavior = describeSegmentBehavior(summary, state);
    summary.nombre = behavior.nombre;
    summary.variables_representativas = behavior.variables_representativas;
    state.segmentos.push(summary);
  }

  return state;
}
