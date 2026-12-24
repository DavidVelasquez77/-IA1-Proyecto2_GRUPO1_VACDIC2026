import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import * as ort from "onnxruntime-node";
import type {
  ChurnFeatureMeta,
  ChurnMetrics,
  ChurnSegmenter,
  ClientSaleLine,
  ParsedPackageManifest,
  RulesMetrics,
  RulesPackage,
} from "./types.js";

const DATE_ISO_RE = /^\d{4}-\d{2}-\d{2}$/;
const SHA256_RE = /^[a-f0-9]{64}$/i;

export interface ArtifactLoadReport {
  modelsDir: string;
  manifestFormat: "pipeline_v1" | "legacy_fixture" | null;
  manifestRunId: string | null;
  manifestCorte: string | null;
  manifestEsFixture: boolean | null;
  requireRunMatch: boolean;
  sha256Verified: boolean;
  abandono: {
    ready: boolean;
    error: string | null;
    version: string | null;
    run_id: string | null;
    fecha_corte: string | null;
    es_fixture: boolean;
    sha256_ok: boolean | null;
  };
  reglas: {
    ready: boolean;
    error: string | null;
    version: string | null;
    run_id: string | null;
    fecha_corte: string | null;
    es_fixture: boolean;
    sha256_ok: boolean | null;
  };
}

export interface PackageParityCaseResult {
  caso: string;
  prob_onnx_py: number;
  prob_onnx_ts: number;
  diff_abs: number;
  en_riesgo_py: boolean | null;
  en_riesgo_ts: boolean;
  ok: boolean;
}

export interface PackageValidationResult {
  valid: boolean;
  modelsDir: string;
  strictManifest: boolean;
  manifestFormat: "pipeline_v1" | "legacy_fixture" | null;
  run_id: string | null;
  fecha_corte: string | null;
  es_fixture: boolean | null;
  abandono: {
    version_modelo: string | null;
    clasificador: string | null;
    umbral: number | null;
    input_name: string | null;
    output_prob_name: string | null;
    indice_probabilidad_positiva: number | null;
  };
  reglas: {
    reglas_version: string | null;
    total_reglas: number | null;
    con_propuestas_margen: boolean;
  };
  sha256_verificados: Record<string, { esperado: string; obtenido: string; ok: boolean }>;
  paridad_onnx: PackageParityCaseResult[];
  errors: string[];
  warnings: string[];
}

export interface ChurnPrediction {
  corte_operativo?: string;
  cliente_id: number;
  probabilidad_abandono: number;
  umbral: number;
  en_riesgo: boolean;
  factores_principales: Array<{
    variable: string;
    valor: number | null;
    efecto: "aumenta_riesgo" | "reduce_riesgo";
    explicacion: string;
  }>;
  version_modelo: string;
  run_id: string;
  fecha_corte: string;
  es_fixture: boolean;
}

function readJSON(filePath: string): Record<string, unknown> {
  const raw = fs.readFileSync(filePath, "utf-8");
  const parsed = JSON.parse(raw) as unknown;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(`El archivo ${path.basename(filePath)} no contiene un objeto JSON válido.`);
  }
  return parsed as Record<string, unknown>;
}

function sha256File(filePath: string): string {
  const hash = crypto.createHash("sha256");
  hash.update(fs.readFileSync(filePath));
  return hash.digest("hex");
}

function resolveInsideDir(baseDir: string, relPath: string, label: string): string {
  if (!relPath || path.isAbsolute(relPath)) {
    throw new Error(`Ruta inválida en manifest (${label}): debe ser relativa.`);
  }
  const base = path.resolve(baseDir);
  const resolved = path.resolve(base, relPath);
  if (resolved !== base && !resolved.startsWith(base + path.sep)) {
    throw new Error(`Ruta fuera de la carpeta de modelos en manifest (${label}): '${relPath}'.`);
  }
  return resolved;
}

function assertCompatibleSchemaMajor(version: unknown, label: string, expectedMajor = "1"): string {
  if (typeof version !== "string" || !version.trim()) {
    throw new Error(`${label}: falta 'schema_version'.`);
  }
  const trimmed = version.trim();
  const major = trimmed.split(".")[0];
  if (major !== expectedMajor) {
    throw new Error(`${label}: schema_version '${trimmed}' incompatible (se esperaba versión mayor ${expectedMajor}.x).`);
  }
  return trimmed;
}

function assertISODate(value: unknown, label: string): string {
  if (typeof value !== "string" || !DATE_ISO_RE.test(value.trim())) {
    throw new Error(`${label}: 'fecha_corte' inválida (${String(value)}); se espera YYYY-MM-DD.`);
  }
  return value.trim();
}

function parseShaMap(raw: unknown, label: string): Record<string, string> {
  if (raw === undefined || raw === null) return {};
  if (typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error(`manifest.json: '${label}.sha256' debe ser un objeto.`);
  }
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof v !== "string" || !SHA256_RE.test(v)) {
      throw new Error(`manifest.json: SHA-256 inválido para '${label}/${k}'.`);
    }
    out[k] = v.toLowerCase();
  }
  return out;
}

/**
 * Parsea tanto el manifiesto canónico del pipeline (contracts/pipeline.md: artefactos.{abandono,reglas})
 * como el manifiesto legacy de los fixtures de #10 (abandono.model_path, reglas.rules_path).
 */
export function parsePackageManifest(obj: Record<string, unknown>): ParsedPackageManifest {
  const runId = typeof obj.run_id === "string" && obj.run_id.trim() ? obj.run_id.trim() : null;
  const fechaCorte = typeof obj.fecha_corte === "string" && DATE_ISO_RE.test(obj.fecha_corte.trim())
    ? obj.fecha_corte.trim()
    : null;
  const esFixture = typeof obj.es_fixture === "boolean" ? obj.es_fixture : null;
  const generadoEn = typeof obj.generado_en === "string" ? obj.generado_en : null;

  if (obj.artefactos && typeof obj.artefactos === "object" && !Array.isArray(obj.artefactos)) {
    const schemaVersion = assertCompatibleSchemaMajor(obj.schema_version, "manifest.json", "1");
    if (!runId) throw new Error("manifest.json: falta 'run_id'.");
    if (!fechaCorte) throw new Error("manifest.json: falta o es inválida 'fecha_corte' (YYYY-MM-DD).");
    if (esFixture === null) throw new Error("manifest.json: falta booleano 'es_fixture'.");

    const art = obj.artefactos as Record<string, unknown>;
    const ab = art.abandono as Record<string, unknown> | undefined;
    const rg = art.reglas as Record<string, unknown> | undefined;
    if (!ab || typeof ab !== "object" || Array.isArray(ab)) {
      throw new Error("manifest.json: falta 'artefactos.abandono'.");
    }
    if (!rg || typeof rg !== "object" || Array.isArray(rg)) {
      throw new Error("manifest.json: falta 'artefactos.reglas'.");
    }

    const modelRel = typeof ab.modelo === "string" ? ab.modelo : (typeof ab.model_path === "string" ? ab.model_path : "");
    const abMetricsRel = typeof ab.metrics === "string" ? ab.metrics : (typeof ab.metrics_path === "string" ? ab.metrics_path : "");
    const rulesRel = typeof rg.reglas === "string" ? rg.reglas : (typeof rg.rules_path === "string" ? rg.rules_path : "");
    const rgMetricsRel = typeof rg.metrics === "string" ? rg.metrics : (typeof rg.metrics_path === "string" ? rg.metrics_path : "");
    if (!modelRel || !abMetricsRel || !rulesRel || !rgMetricsRel) {
      throw new Error("manifest.json: faltan rutas de artefactos en 'artefactos.abandono' o 'artefactos.reglas'.");
    }

    const abVersion = typeof ab.modelo_version === "string" && ab.modelo_version.trim()
      ? ab.modelo_version.trim()
      : (typeof ab.version_modelo === "string" && ab.version_modelo.trim() ? ab.version_modelo.trim() : null);
    const rgVersion = typeof rg.reglas_version === "string" && rg.reglas_version.trim()
      ? rg.reglas_version.trim()
      : null;

    return {
      schema_version: schemaVersion,
      run_id: runId,
      fecha_corte: fechaCorte,
      es_fixture: esFixture,
      generado_en: generadoEn,
      format: "pipeline_v1",
      abandono: {
        modelRel,
        metricsRel: abMetricsRel,
        expectedVersion: abVersion,
        sha256: parseShaMap(ab.sha256, "artefactos.abandono"),
      },
      reglas: {
        rulesRel,
        metricsRel: rgMetricsRel,
        expectedVersion: rgVersion,
        sha256: parseShaMap(rg.sha256, "artefactos.reglas"),
      },
    };
  }

  // Formato legacy (fixtures de #10)
  const ab = obj.abandono as Record<string, unknown> | undefined;
  const rg = obj.reglas as Record<string, unknown> | undefined;
  return {
    schema_version: typeof obj.schema_version === "string" ? obj.schema_version : null,
    run_id: runId,
    fecha_corte: fechaCorte,
    es_fixture: esFixture,
    generado_en: generadoEn,
    format: "legacy_fixture",
    abandono: {
      modelRel: typeof ab?.model_path === "string" ? ab.model_path : "abandono/model.onnx",
      metricsRel: typeof ab?.metrics_path === "string" ? ab.metrics_path : "abandono/metrics.json",
      expectedVersion: null,
      sha256: {},
    },
    reglas: {
      rulesRel: typeof rg?.rules_path === "string" ? rg.rules_path : "reglas/reglas.json",
      metricsRel: typeof rg?.metrics_path === "string" ? rg.metrics_path : "reglas/metrics.json",
      expectedVersion: null,
      sha256: {},
    },
  };
}

function validateChurnMetrics(obj: Record<string, unknown>): ChurnMetrics {
  const required = [
    "schema_version",
    "version_modelo",
    "run_id",
    "fecha_corte",
    "horizonte_dias",
    "clasificador",
    "clase_positiva",
    "indice_probabilidad_positiva",
    "umbral",
    "features",
    "onnx",
  ];
  for (const key of required) {
    if (!(key in obj)) {
      throw new Error(`metrics.json de abandono incompleto: falta '${key}'.`);
    }
  }
  assertCompatibleSchemaMajor(obj.schema_version, "abandono/metrics.json", "1");
  assertISODate(obj.fecha_corte, "abandono/metrics.json");
  if (obj.corte_operativo !== undefined) {
    assertISODate(obj.corte_operativo, "corte_operativo de abandono");
    if (String(obj.corte_operativo) > String(obj.fecha_corte)) {
      throw new Error("corte_operativo de abandono posterior a fecha_corte.");
    }
  }

  if (typeof obj.modelo_version === "string" && obj.modelo_version !== obj.version_modelo) {
    throw new Error(
      `abandono/metrics.json inconsistente: version_modelo='${String(obj.version_modelo)}' != modelo_version='${obj.modelo_version}'.`,
    );
  }
  const features = obj.features as ChurnFeatureMeta[];
  const onnx = obj.onnx as ChurnMetrics["onnx"];
  if (!Array.isArray(features) || features.length === 0) {
    throw new Error("metrics.json de abandono debe declarar lista no vacía 'features'.");
  }
  if (!onnx || !onnx.input_name || !onnx.output_prob_name || !Array.isArray(onnx.features_order)) {
    throw new Error("metrics.json de abandono tiene bloque 'onnx' inválido.");
  }
  if (onnx.features_order.length !== features.length) {
    throw new Error("Desalineación entre 'features' y 'onnx.features_order'.");
  }
  for (let i = 0; i < features.length; i++) {
    if (features[i]?.nombre !== onnx.features_order[i]) {
      throw new Error(
        `Desalineación de orden en features[${i}]: '${features[i]?.nombre}' != '${onnx.features_order[i]}'.`,
      );
    }
  }
  if (Array.isArray(onnx.input_shape) && onnx.input_shape.length === 2 && onnx.input_shape[1] !== features.length) {
    throw new Error(`onnx.input_shape[1] (${onnx.input_shape[1]}) != cantidad de features (${features.length}).`);
  }
  if (onnx.features_order.includes("segmento_kmeans")) {
    const s = obj.segmentacion_features as ChurnSegmenter | undefined;
    const names = ["recencia_dias", "frecuencia_90d", "monto_90d"];
    const validVector = (v: unknown): v is number[] =>
      Array.isArray(v) && v.length === names.length && v.every(Number.isFinite);
    if (!s || s.metodo !== "kmeans_rfm_estandarizado" ||
        !Array.isArray(s.variables) || s.variables.join(",") !== names.join(",") ||
        !validVector(s.media) || !validVector(s.escala) || s.escala.some((v) => v <= 0) ||
        !validVector(s.medianas) || !Number.isInteger(s.k) || s.k < 1 ||
        !Array.isArray(s.centros_escalados) || s.centros_escalados.length !== s.k ||
        !s.centros_escalados.every(validVector)) {
      throw new Error("Segmentador de abandono inválido o incompleto.");
    }
  }
  const idxPos = Number(obj.indice_probabilidad_positiva);
  if (!Number.isInteger(idxPos) || idxPos < 0 || idxPos > 10) {
    throw new Error("indice_probabilidad_positiva inválido en metrics.json.");
  }
  if (Array.isArray(onnx.output_prob_shape) && onnx.output_prob_shape.length === 2 && idxPos >= onnx.output_prob_shape[1]) {
    throw new Error(
      `indice_probabilidad_positiva (${idxPos}) fuera de rango para output_prob_shape ${JSON.stringify(onnx.output_prob_shape)}.`,
    );
  }
  const umbral = Number(obj.umbral);
  if (!Number.isFinite(umbral) || umbral <= 0 || umbral >= 1) {
    throw new Error("umbral inválido en metrics.json (debe estar en (0, 1)).");
  }
  return obj as unknown as ChurnMetrics;
}

/** Asigna el centro aprendido en Python sin reajustar K-means con clientes nuevos. */
export function applyChurnSegment(
  features: Record<string, number>,
  segmenter: ChurnSegmenter,
): number {
  const scaled = segmenter.variables.map((name, i) => {
    const raw = features[name];
    const value = Number.isFinite(raw) ? raw : segmenter.medianas[i];
    return (value - segmenter.media[i]) / segmenter.escala[i];
  });
  let best = 0;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (let i = 0; i < segmenter.centros_escalados.length; i++) {
    const distance = scaled.reduce((sum, value, j) => sum + (value - segmenter.centros_escalados[i][j]) ** 2, 0);
    if (distance < bestDistance) {
      best = i;
      bestDistance = distance;
    }
  }
  return best;
}

function validateRulesPackage(obj: Record<string, unknown>): RulesPackage {
  for (const key of ["schema_version", "reglas_version", "run_id", "fecha_corte", "parametros", "reglas"]) {
    if (!(key in obj)) {
      throw new Error(`reglas.json incompleto: falta '${key}'.`);
    }
  }
  assertCompatibleSchemaMajor(obj.schema_version, "reglas.json", "1");
  assertISODate(obj.fecha_corte, "reglas.json");

  const reglas = obj.reglas;
  if (!Array.isArray(reglas)) {
    throw new Error("reglas.json: 'reglas' debe ser un arreglo.");
  }
  for (let i = 0; i < reglas.length; i++) {
    const r = reglas[i] as Record<string, unknown>;
    if (
      !Array.isArray(r.antecedentes) ||
      r.antecedentes.length === 0 ||
      r.antecedentes.some((id) => !Number.isInteger(id) || Number(id) <= 0) ||
      !Array.isArray(r.consecuentes) ||
      r.consecuentes.length === 0 ||
      r.consecuentes.some((id) => !Number.isInteger(id) || Number(id) <= 0) ||
      typeof r.soporte !== "number" ||
      !Number.isFinite(r.soporte) ||
      r.soporte < 0 ||
      r.soporte > 1 ||
      typeof r.confianza !== "number" ||
      !Number.isFinite(r.confianza) ||
      r.confianza < 0 ||
      r.confianza > 1 ||
      typeof r.lift !== "number" ||
      !Number.isFinite(r.lift) ||
      r.lift <= 0
    ) {
      throw new Error(`reglas.json: regla[${i}] inválida o fuera de rango.`);
    }
    if (!r.tipo_regla) {
      r.tipo_regla = r.antecedentes.length === 1 && r.consecuentes.length === 1 ? "simple" : "multi_antecedente";
    }
  }
  return obj as unknown as RulesPackage;
}

function validateRulesMetrics(obj: Record<string, unknown>): RulesMetrics {
  for (const key of ["schema_version", "reglas_version", "run_id", "fecha_corte", "es_fixture"]) {
    if (!(key in obj)) {
      throw new Error(`reglas/metrics.json incompleto: falta '${key}'.`);
    }
  }
  assertCompatibleSchemaMajor(obj.schema_version, "reglas/metrics.json", "1");
  assertISODate(obj.fecha_corte, "reglas/metrics.json");
  if (typeof obj.es_fixture !== "boolean") {
    throw new Error("reglas/metrics.json: 'es_fixture' debe ser booleano.");
  }
  return obj as unknown as RulesMetrics;
}

function verifyShaEntry(
  filePath: string,
  shaMap: Record<string, string>,
  label: string,
): { checked: boolean; esperado?: string; obtenido?: string; ok: boolean } {
  const baseName = path.basename(filePath);
  const esperado = shaMap[baseName];
  if (!esperado) return { checked: false, ok: true };
  const obtenido = sha256File(filePath);
  if (obtenido !== esperado) {
    throw new Error(`SHA-256 no coincide para ${label} (${baseName}): esperado ${esperado.slice(0, 12)}..., obtenido ${obtenido.slice(0, 12)}...`);
  }
  return { checked: true, esperado, obtenido, ok: true };
}

function daysBetween(fromISO: string, toISO: string): number {
  const a = new Date(`${fromISO.slice(0, 10)}T00:00:00Z`).getTime();
  const b = new Date(`${toISO.slice(0, 10)}T00:00:00Z`).getTime();
  return Math.max(0, Math.round((b - a) / 86_400_000));
}

function addDaysISO(dateISO: string, deltaDays: number): string {
  const d = new Date(`${dateISO.slice(0, 10)}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + deltaDays);
  return d.toISOString().slice(0, 10);
}

/**
 * Calcula las 11 variables al corte (<= cutoffDate) exactamente según
 * docs/fase-2/abandono-variables-y-etiqueta.md y contracts/abandono-onnx.md.
 */
export function computeClientChurnFeatures(
  lines: ClientSaleLine[],
  cutoffDate: string,
): Record<string, number> {
  const eligible = lines.filter((l) => l.fecha.slice(0, 10) <= cutoffDate.slice(0, 10));
  if (eligible.length === 0) {
    throw new Error("El cliente no tiene compras identificadas hasta la fecha de corte.");
  }

  const cut = cutoffDate.slice(0, 10);
  const start90 = addDaysISO(cut, -90);
  const start45 = addDaysISO(cut, -45);

  let maxFecha = eligible[0].fecha.slice(0, 10);
  const allVentas = new Set<number>();
  const ventas90 = new Set<number>();
  const ventasUlt45 = new Set<number>();
  const ventasPrev45 = new Set<number>();
  const cats90 = new Set<string>();

  let monto90 = 0;
  let montoUlt45 = 0;
  let montoPrev45 = 0;
  let lineas90 = 0;
  let lineasDesc90 = 0;

  for (const l of eligible) {
    const f = l.fecha.slice(0, 10);
    if (f > maxFecha) maxFecha = f;
    allVentas.add(l.venta_id);

    const net = l.cantidad * l.precio_unitario * (1 - l.descuento / 100);
    if (f > start90 && f <= cut) {
      ventas90.add(l.venta_id);
      monto90 += net;
      lineas90 += 1;
      if (l.descuento > 0) lineasDesc90 += 1;
      if (l.categoria) cats90.add(l.categoria);

      if (f > start45) {
        ventasUlt45.add(l.venta_id);
        montoUlt45 += net;
      } else {
        ventasPrev45.add(l.venta_id);
        montoPrev45 += net;
      }
    }
  }

  const freq90 = ventas90.size;
  const ticket90 = freq90 > 0 ? monto90 / freq90 : 0;
  const tendenciaMonto = (montoUlt45 - montoPrev45) / (montoPrev45 + 1.0);
  const tendenciaFreq = ventasUlt45.size - ventasPrev45.size;
  const pctDesc90 = lineas90 > 0 ? lineasDesc90 / lineas90 : 0;

  const regDate = eligible[0].fecha_registro;
  const antiguedad = regDate ? daysBetween(regDate, cut) : Number.NaN;

  return {
    recencia_dias: daysBetween(maxFecha, cut),
    frecuencia_90d: freq90,
    monto_90d: monto90,
    ticket_promedio_90d: ticket90,
    tendencia_monto_90d: tendenciaMonto,
    tendencia_frecuencia_90d: tendenciaFreq,
    frecuencia_historica: allVentas.size,
    antiguedad_dias: antiguedad,
    pct_uso_descuento_90d: pctDesc90,
    categorias_distintas_90d: cats90.size,
    afiliado_lealtad: eligible[0].afiliado_lealtad ? 1 : 0,
  };
}

/**
 * Valida un paquete completo (manifest.json + ONNX + metrics + reglas.json + reglas/metrics.json)
 * antes de activar o reemplazar la versión vigente (#20).
 */
export async function validatePackageDir(
  modelsDir: string,
  opts: { strictManifest?: boolean } = {},
): Promise<PackageValidationResult> {
  const strictManifest = opts.strictManifest ?? true;
  const dir = path.resolve(modelsDir);
  const errors: string[] = [];
  const warnings: string[] = [];
  const shaChecks: Record<string, { esperado: string; obtenido: string; ok: boolean }> = {};
  const parityCases: PackageParityCaseResult[] = [];

  const result: PackageValidationResult = {
    valid: false,
    modelsDir: dir,
    strictManifest,
    manifestFormat: null,
    run_id: null,
    fecha_corte: null,
    es_fixture: null,
    abandono: {
      version_modelo: null,
      clasificador: null,
      umbral: null,
      input_name: null,
      output_prob_name: null,
      indice_probabilidad_positiva: null,
    },
    reglas: {
      reglas_version: null,
      total_reglas: null,
      con_propuestas_margen: false,
    },
    sha256_verificados: shaChecks,
    paridad_onnx: parityCases,
    errors,
    warnings,
  };

  if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) {
    errors.push(`No existe el directorio del paquete: ${dir}`);
    return result;
  }

  let manifest: ParsedPackageManifest | null = null;
  const manifestPath = path.join(dir, "manifest.json");
  if (!fs.existsSync(manifestPath)) {
    if (strictManifest) {
      errors.push("Falta manifest.json obligatorio en la raíz del paquete.");
      return result;
    }
    warnings.push("manifest.json ausente; validando rutas por defecto sin consistencia de manifiesto.");
    manifest = {
      schema_version: null,
      run_id: null,
      fecha_corte: null,
      es_fixture: null,
      generado_en: null,
      format: "legacy_fixture",
      abandono: { modelRel: "abandono/model.onnx", metricsRel: "abandono/metrics.json", expectedVersion: null, sha256: {} },
      reglas: { rulesRel: "reglas/reglas.json", metricsRel: "reglas/metrics.json", expectedVersion: null, sha256: {} },
    };
  } else {
    try {
      manifest = parsePackageManifest(readJSON(manifestPath));
      result.manifestFormat = manifest.format;
      result.run_id = manifest.run_id;
      result.fecha_corte = manifest.fecha_corte;
      result.es_fixture = manifest.es_fixture;
      if (strictManifest && manifest.format !== "pipeline_v1") {
        errors.push("manifest.json no usa el formato canónico del pipeline (se requiere 'schema_version' 1.x y 'artefactos.{abandono,reglas}').");
      }
    } catch (err) {
      errors.push(`manifest.json inválido: ${(err as Error).message}`);
      return result;
    }
  }

  let churnMetrics: ChurnMetrics | null = null;
  let rulesPkg: RulesPackage | null = null;
  let rulesMetrics: RulesMetrics | null = null;

  // 1. Validar abandono (model.onnx + metrics.json + SHA-256 + inferencia real en onnxruntime-node)
  try {
    const oPath = resolveInsideDir(dir, manifest.abandono.modelRel, "abandono.modelo");
    const mPath = resolveInsideDir(dir, manifest.abandono.metricsRel, "abandono.metrics");
    if (!fs.existsSync(oPath)) throw new Error(`No existe ${manifest.abandono.modelRel}.`);
    if (!fs.existsSync(mPath)) throw new Error(`No existe ${manifest.abandono.metricsRel}.`);

    for (const [fp, label] of [[oPath, manifest.abandono.modelRel], [mPath, manifest.abandono.metricsRel]] as const) {
      const check = verifyShaEntry(fp, manifest.abandono.sha256, label);
      if (check.checked && check.esperado && check.obtenido) {
        shaChecks[label] = { esperado: check.esperado, obtenido: check.obtenido, ok: check.ok };
      }
    }
    if (strictManifest && manifest.format === "pipeline_v1") {
      if (!manifest.abandono.sha256[path.basename(oPath)] || !manifest.abandono.sha256[path.basename(mPath)]) {
        throw new Error("manifest.json debe incluir SHA-256 para model.onnx y abandono/metrics.json.");
      }
    }

    churnMetrics = validateChurnMetrics(readJSON(mPath));
    result.abandono = {
      version_modelo: churnMetrics.version_modelo,
      clasificador: churnMetrics.clasificador,
      umbral: churnMetrics.umbral,
      input_name: churnMetrics.onnx.input_name,
      output_prob_name: churnMetrics.onnx.output_prob_name,
      indice_probabilidad_positiva: churnMetrics.indice_probabilidad_positiva,
    };

    if (manifest.abandono.expectedVersion && churnMetrics.version_modelo !== manifest.abandono.expectedVersion) {
      throw new Error(
        `Versión de abandono no coincide con manifest (${churnMetrics.version_modelo} != ${manifest.abandono.expectedVersion}).`,
      );
    }

    const session = await ort.InferenceSession.create(oPath);
    if (!session.inputNames.includes(churnMetrics.onnx.input_name)) {
      throw new Error(
        `Tensor de entrada '${churnMetrics.onnx.input_name}' no existe en model.onnx (encontrados: ${session.inputNames.join(", ")}).`,
      );
    }
    if (!session.outputNames.includes(churnMetrics.onnx.output_prob_name)) {
      throw new Error(
        `Tensor de salida '${churnMetrics.onnx.output_prob_name}' no existe en model.onnx (encontrados: ${session.outputNames.join(", ")}).`,
      );
    }

    // Ejecutar inferencia real en onnxruntime-node (paridad si metrics trae paridad_python; sino vector de humo)
    const parityBlock = churnMetrics.paridad_python;
    const expectedLen = churnMetrics.onnx.features_order.length;
    const tolerance = parityBlock?.tolerancia ?? 1e-5;
    if (parityBlock?.vector_completo || parityBlock?.vector_con_nan_antiguedad) {
      for (const [label, entry] of [
        ["vector_completo", parityBlock.vector_completo],
        ["vector_con_nan_antiguedad", parityBlock.vector_con_nan_antiguedad],
      ] as const) {
        if (!entry) continue;
        if (entry.values.length !== expectedLen) {
          throw new Error(`paridad_python.${label} tiene longitud ${entry.values.length}, esperada ${expectedLen}.`);
        }
        const arr = Float32Array.from(entry.values.map((v) => (v === null || v === undefined ? Number.NaN : Number(v))));
        const tensor = new ort.Tensor("float32", arr, [1, expectedLen]);
        const outputs = await session.run({ [churnMetrics.onnx.input_name]: tensor });
        const probTensor = outputs[churnMetrics.onnx.output_prob_name];
        const probs = Array.from(probTensor.data as Float32Array, (x) => Number(x));
        if (churnMetrics.indice_probabilidad_positiva >= probs.length) {
          throw new Error(`indice_probabilidad_positiva (${churnMetrics.indice_probabilidad_positiva}) >= salidas ONNX (${probs.length}).`);
        }
        const pTs = probs[churnMetrics.indice_probabilidad_positiva];
        const pPy = Number(entry.prob_onnx_py);
        const diff = Math.abs(pTs - pPy);
        const enRiesgoTs = pTs >= churnMetrics.umbral;
        const ok = Number.isFinite(pTs) && diff <= tolerance && (entry.en_riesgo === undefined || enRiesgoTs === Boolean(entry.en_riesgo));
        parityCases.push({
          caso: label,
          prob_onnx_py: pPy,
          prob_onnx_ts: Number(pTs.toFixed(8)),
          diff_abs: Number(diff.toExponential(3)),
          en_riesgo_py: entry.en_riesgo === undefined ? null : Boolean(entry.en_riesgo),
          en_riesgo_ts: enRiesgoTs,
          ok,
        });
        if (!ok) {
          throw new Error(`Paridad ONNX falló en ${label}: py=${pPy}, ts=${pTs}, diff=${diff.toExponential(3)} > ${tolerance}.`);
        }
      }
    } else {
      warnings.push("abandono/metrics.json no incluye 'paridad_python'; se ejecutó inferencia de humo con ceros.");
      const tensor = new ort.Tensor("float32", new Float32Array(expectedLen), [1, expectedLen]);
      const outputs = await session.run({ [churnMetrics.onnx.input_name]: tensor });
      const probs = Array.from(outputs[churnMetrics.onnx.output_prob_name].data as Float32Array, (x) => Number(x));
      if (churnMetrics.indice_probabilidad_positiva >= probs.length || !Number.isFinite(probs[churnMetrics.indice_probabilidad_positiva])) {
        throw new Error("Inferencia de humo devolvió salida inválida o fuera de rango.");
      }
    }
  } catch (err) {
    errors.push(`abandono: ${(err as Error).message}`);
  }

  // 2. Validar reglas (reglas.json + metrics.json + SHA-256)
  try {
    const rPath = resolveInsideDir(dir, manifest.reglas.rulesRel, "reglas.reglas");
    const rmPath = resolveInsideDir(dir, manifest.reglas.metricsRel, "reglas.metrics");
    if (!fs.existsSync(rPath)) throw new Error(`No existe ${manifest.reglas.rulesRel}.`);
    if (!fs.existsSync(rmPath)) {
      if (strictManifest) {
        throw new Error(`No existe ${manifest.reglas.metricsRel} (obligatorio en validación estricta).`);
      }
      warnings.push(`No existe ${manifest.reglas.metricsRel}; continuando en modo no estricto.`);
    }

    const checks: Array<[string, string]> = [[rPath, manifest.reglas.rulesRel]];
    if (fs.existsSync(rmPath)) checks.push([rmPath, manifest.reglas.metricsRel]);
    for (const [fp, label] of checks) {
      const check = verifyShaEntry(fp, manifest.reglas.sha256, label);
      if (check.checked && check.esperado && check.obtenido) {
        shaChecks[label] = { esperado: check.esperado, obtenido: check.obtenido, ok: check.ok };
      }
    }
    if (strictManifest && manifest.format === "pipeline_v1") {
      if (!manifest.reglas.sha256[path.basename(rPath)] || !manifest.reglas.sha256[path.basename(rmPath)]) {
        throw new Error("manifest.json debe incluir SHA-256 para reglas.json y reglas/metrics.json.");
      }
    }

    rulesPkg = validateRulesPackage(readJSON(rPath));
    if (fs.existsSync(rmPath)) {
      rulesMetrics = validateRulesMetrics(readJSON(rmPath));
    }
    const propuestas = rulesMetrics?.propuestas_comerciales;
    const conMargen = Array.isArray(propuestas) && propuestas.some((p) => p.margen_disponible === true);
    result.reglas = {
      reglas_version: rulesPkg.reglas_version,
      total_reglas: rulesPkg.reglas.length,
      con_propuestas_margen: conMargen,
    };

    if (manifest.reglas.expectedVersion && rulesPkg.reglas_version !== manifest.reglas.expectedVersion) {
      throw new Error(
        `Versión de reglas no coincide con manifest (${rulesPkg.reglas_version} != ${manifest.reglas.expectedVersion}).`,
      );
    }
    if (rulesMetrics && rulesMetrics.reglas_version !== rulesPkg.reglas_version) {
      throw new Error(
        `reglas/metrics.json (${rulesMetrics.reglas_version}) no coincide con reglas.json (${rulesPkg.reglas_version}).`,
      );
    }
  } catch (err) {
    errors.push(`reglas: ${(err as Error).message}`);
  }

  // 3. Validar consistencia cruzada de corrida, fecha de corte y es_fixture
  if (churnMetrics && rulesPkg) {
    if (churnMetrics.run_id !== rulesPkg.run_id) {
      errors.push(`Corridas mezcladas: abandono tiene run_id='${churnMetrics.run_id}' y reglas tiene run_id='${rulesPkg.run_id}'.`);
    }
    if (churnMetrics.fecha_corte !== rulesPkg.fecha_corte) {
      errors.push(`Fechas de corte mezcladas: abandono='${churnMetrics.fecha_corte}' y reglas='${rulesPkg.fecha_corte}'.`);
    }
    if (Boolean(churnMetrics.es_fixture) !== Boolean(rulesPkg.es_fixture)) {
      errors.push(`Bandera es_fixture inconsistente entre abandono (${churnMetrics.es_fixture}) y reglas (${rulesPkg.es_fixture}).`);
    }
  }
  if (manifest.run_id) {
    if (churnMetrics && churnMetrics.run_id !== manifest.run_id) {
      errors.push(`run_id de abandono ('${churnMetrics.run_id}') no coincide con manifest ('${manifest.run_id}').`);
    }
    if (rulesPkg && rulesPkg.run_id !== manifest.run_id) {
      errors.push(`run_id de reglas ('${rulesPkg.run_id}') no coincide con manifest ('${manifest.run_id}').`);
    }
    if (rulesMetrics && rulesMetrics.run_id !== manifest.run_id) {
      errors.push(`run_id de reglas/metrics.json ('${rulesMetrics.run_id}') no coincide con manifest ('${manifest.run_id}').`);
    }
  }
  if (manifest.fecha_corte) {
    if (churnMetrics && churnMetrics.fecha_corte !== manifest.fecha_corte) {
      errors.push(`fecha_corte de abandono ('${churnMetrics.fecha_corte}') no coincide con manifest ('${manifest.fecha_corte}').`);
    }
    if (rulesPkg && rulesPkg.fecha_corte !== manifest.fecha_corte) {
      errors.push(`fecha_corte de reglas ('${rulesPkg.fecha_corte}') no coincide con manifest ('${manifest.fecha_corte}').`);
    }
    if (rulesMetrics && rulesMetrics.fecha_corte !== manifest.fecha_corte) {
      errors.push(`fecha_corte de reglas/metrics.json ('${rulesMetrics.fecha_corte}') no coincide con manifest ('${manifest.fecha_corte}').`);
    }
  }
  if (manifest.es_fixture !== null) {
    if (churnMetrics && Boolean(churnMetrics.es_fixture) !== manifest.es_fixture) {
      errors.push(`es_fixture de abandono (${churnMetrics.es_fixture}) no coincide con manifest (${manifest.es_fixture}).`);
    }
    if (rulesPkg && Boolean(rulesPkg.es_fixture) !== manifest.es_fixture) {
      errors.push(`es_fixture de reglas (${rulesPkg.es_fixture}) no coincide con manifest (${manifest.es_fixture}).`);
    }
    if (rulesMetrics && rulesMetrics.es_fixture !== manifest.es_fixture) {
      errors.push(`es_fixture de reglas/metrics.json (${rulesMetrics.es_fixture}) no coincide con manifest (${manifest.es_fixture}).`);
    }
  }

  result.valid = errors.length === 0;
  return result;
}

export class ArtifactStore {
  private churnSession: ort.InferenceSession | null = null;
  private churnMetrics: ChurnMetrics | null = null;
  private rulesPackage: RulesPackage | null = null;
  private rulesMetrics: RulesMetrics | null = null;
  private report: ArtifactLoadReport;

  constructor(modelsDir: string) {
    this.report = {
      modelsDir,
      manifestFormat: null,
      manifestRunId: null,
      manifestCorte: null,
      manifestEsFixture: null,
      requireRunMatch: false,
      sha256Verified: false,
      abandono: { ready: false, error: null, version: null, run_id: null, fecha_corte: null, es_fixture: false, sha256_ok: null },
      reglas: { ready: false, error: null, version: null, run_id: null, fecha_corte: null, es_fixture: false, sha256_ok: null },
    };
  }

  async load(requireManifestMatch = false): Promise<ArtifactLoadReport> {
    const dir = this.report.modelsDir;
    this.report.requireRunMatch = requireManifestMatch;
    this.report.sha256Verified = false;
    this.churnSession = null;
    this.churnMetrics = null;
    this.rulesPackage = null;
    this.rulesMetrics = null;

    let manifest: ParsedPackageManifest = {
      schema_version: null,
      run_id: null,
      fecha_corte: null,
      es_fixture: null,
      generado_en: null,
      format: "legacy_fixture",
      abandono: { modelRel: "abandono/model.onnx", metricsRel: "abandono/metrics.json", expectedVersion: null, sha256: {} },
      reglas: { rulesRel: "reglas/reglas.json", metricsRel: "reglas/metrics.json", expectedVersion: null, sha256: {} },
    };

    const manifestPath = path.join(dir, "manifest.json");
    if (fs.existsSync(manifestPath)) {
      try {
        manifest = parsePackageManifest(readJSON(manifestPath));
        this.report.manifestFormat = manifest.format;
        this.report.manifestRunId = manifest.run_id;
        this.report.manifestCorte = manifest.fecha_corte;
        this.report.manifestEsFixture = manifest.es_fixture;
      } catch (err) {
        const msg = `MANIFEST_INVALID: ${(err as Error).message}`;
        this.report.abandono.error = `MODEL_UNAVAILABLE: ${msg}`;
        this.report.reglas.error = `RULES_UNAVAILABLE: ${msg}`;
        return this.report;
      }
    } else if (requireManifestMatch) {
      const msg = "MANIFEST_MISSING: falta manifest.json obligatorio con MARKETING_REQUIRE_RUN_MATCH=true.";
      this.report.abandono.error = `MODEL_UNAVAILABLE: ${msg}`;
      this.report.reglas.error = `RULES_UNAVAILABLE: ${msg}`;
      return this.report;
    }

    let abShaAllOk: boolean | null = null;
    let rgShaAllOk: boolean | null = null;

    // 1. Cargar modelo ONNX de abandono (fallo controlado si falta/corrompido/incompatible)
    try {
      const mPath = resolveInsideDir(dir, manifest.abandono.metricsRel, "abandono.metrics");
      const oPath = resolveInsideDir(dir, manifest.abandono.modelRel, "abandono.modelo");
      if (!fs.existsSync(mPath)) throw new Error(`No existe ${manifest.abandono.metricsRel}`);
      if (!fs.existsSync(oPath)) throw new Error(`No existe ${manifest.abandono.modelRel}`);

      const c1 = verifyShaEntry(oPath, manifest.abandono.sha256, manifest.abandono.modelRel);
      const c2 = verifyShaEntry(mPath, manifest.abandono.sha256, manifest.abandono.metricsRel);
      if (requireManifestMatch && manifest.format === "pipeline_v1" && (!c1.checked || !c2.checked)) {
        throw new Error("Faltan hashes SHA-256 obligatorios de abandono en manifest.json.");
      }
      abShaAllOk = c1.checked || c2.checked ? c1.ok && c2.ok : null;

      const metrics = validateChurnMetrics(readJSON(mPath));
      if (requireManifestMatch) {
        if (manifest.run_id && metrics.run_id !== manifest.run_id) {
          throw new Error(`run_id de abandono (${metrics.run_id}) no coincide con manifest (${manifest.run_id}).`);
        }
        if (manifest.fecha_corte && metrics.fecha_corte !== manifest.fecha_corte) {
          throw new Error(`fecha_corte de abandono (${metrics.fecha_corte}) no coincide con manifest (${manifest.fecha_corte}).`);
        }
        if (manifest.es_fixture !== null && Boolean(metrics.es_fixture) !== manifest.es_fixture) {
          throw new Error(`es_fixture de abandono (${metrics.es_fixture}) no coincide con manifest (${manifest.es_fixture}).`);
        }
        if (manifest.abandono.expectedVersion && metrics.version_modelo !== manifest.abandono.expectedVersion) {
          throw new Error(`version_modelo (${metrics.version_modelo}) no coincide con manifest (${manifest.abandono.expectedVersion}).`);
        }
      }

      const session = await ort.InferenceSession.create(oPath);
      if (!session.inputNames.includes(metrics.onnx.input_name)) {
        throw new Error(`Tensor de entrada '${metrics.onnx.input_name}' no existe en model.onnx (encontrados: ${session.inputNames.join(", ")}).`);
      }
      if (!session.outputNames.includes(metrics.onnx.output_prob_name)) {
        throw new Error(`Tensor de salida '${metrics.onnx.output_prob_name}' no existe en model.onnx (encontrados: ${session.outputNames.join(", ")}).`);
      }
      this.churnMetrics = metrics;
      this.churnSession = session;
      this.report.abandono = {
        ready: true,
        error: null,
        version: metrics.version_modelo,
        run_id: metrics.run_id,
        fecha_corte: metrics.fecha_corte,
        es_fixture: Boolean(metrics.es_fixture),
        sha256_ok: abShaAllOk,
      };
    } catch (err) {
      this.churnSession = null;
      this.churnMetrics = null;
      this.report.abandono = {
        ready: false,
        error: `MODEL_UNAVAILABLE: ${(err as Error).message}`,
        version: null,
        run_id: null,
        fecha_corte: null,
        es_fixture: false,
        sha256_ok: false,
      };
    }

    // 2. Cargar reglas de asociación JSON (fallo controlado independiente del ONNX)
    try {
      const rPath = resolveInsideDir(dir, manifest.reglas.rulesRel, "reglas.reglas");
      const rmPath = resolveInsideDir(dir, manifest.reglas.metricsRel, "reglas.metrics");
      if (!fs.existsSync(rPath)) throw new Error(`No existe ${manifest.reglas.rulesRel}`);
      if (requireManifestMatch && !fs.existsSync(rmPath)) {
        throw new Error(`No existe ${manifest.reglas.metricsRel} (requerido con MARKETING_REQUIRE_RUN_MATCH=true).`);
      }

      const c1 = verifyShaEntry(rPath, manifest.reglas.sha256, manifest.reglas.rulesRel);
      const c2 = fs.existsSync(rmPath)
        ? verifyShaEntry(rmPath, manifest.reglas.sha256, manifest.reglas.metricsRel)
        : { checked: false, ok: true };
      if (requireManifestMatch && manifest.format === "pipeline_v1" && (!c1.checked || !c2.checked)) {
        throw new Error("Faltan hashes SHA-256 obligatorios de reglas en manifest.json.");
      }
      rgShaAllOk = c1.checked || c2.checked ? c1.ok && c2.ok : null;

      const pkg = validateRulesPackage(readJSON(rPath));
      let rm: RulesMetrics | null = null;
      if (fs.existsSync(rmPath)) {
        rm = validateRulesMetrics(readJSON(rmPath));
      }

      if (requireManifestMatch) {
        if (manifest.run_id && pkg.run_id !== manifest.run_id) {
          throw new Error(`run_id de reglas (${pkg.run_id}) no coincide con manifest (${manifest.run_id}).`);
        }
        if (manifest.fecha_corte && pkg.fecha_corte !== manifest.fecha_corte) {
          throw new Error(`fecha_corte de reglas (${pkg.fecha_corte}) no coincide con manifest (${manifest.fecha_corte}).`);
        }
        if (manifest.es_fixture !== null && Boolean(pkg.es_fixture) !== manifest.es_fixture) {
          throw new Error(`es_fixture de reglas (${pkg.es_fixture}) no coincide con manifest (${manifest.es_fixture}).`);
        }
        if (manifest.reglas.expectedVersion && pkg.reglas_version !== manifest.reglas.expectedVersion) {
          throw new Error(`reglas_version (${pkg.reglas_version}) no coincide con manifest (${manifest.reglas.expectedVersion}).`);
        }
        if (rm) {
          if (rm.run_id !== pkg.run_id || rm.fecha_corte !== pkg.fecha_corte || rm.reglas_version !== pkg.reglas_version || rm.es_fixture !== Boolean(pkg.es_fixture)) {
            throw new Error("reglas/metrics.json no coincide con reglas.json en run_id, fecha_corte, reglas_version o es_fixture.");
          }
        }
      }

      this.rulesPackage = pkg;
      this.rulesMetrics = rm;
      this.report.reglas = {
        ready: true,
        error: null,
        version: pkg.reglas_version,
        run_id: pkg.run_id,
        fecha_corte: pkg.fecha_corte,
        es_fixture: Boolean(pkg.es_fixture),
        sha256_ok: rgShaAllOk,
      };
    } catch (err) {
      this.rulesPackage = null;
      this.rulesMetrics = null;
      this.report.reglas = {
        ready: false,
        error: `RULES_UNAVAILABLE: ${(err as Error).message}`,
        version: null,
        run_id: null,
        fecha_corte: null,
        es_fixture: false,
        sha256_ok: false,
      };
    }

    // 3. En modo estricto, ambos artefactos deben pertenecer exactamente a la misma corrida y corte.
    if (requireManifestMatch && this.churnMetrics && this.rulesPackage) {
      const mismatched =
        this.churnMetrics.run_id !== this.rulesPackage.run_id ||
        this.churnMetrics.fecha_corte !== this.rulesPackage.fecha_corte ||
        Boolean(this.churnMetrics.es_fixture) !== Boolean(this.rulesPackage.es_fixture);
      if (mismatched) {
        const msg = "RUN_MISMATCH: abandono y reglas pertenecen a corridas/cortes distintos.";
        this.churnSession = null;
        this.churnMetrics = null;
        this.rulesPackage = null;
        this.rulesMetrics = null;
        this.report.abandono = { ...this.report.abandono, ready: false, error: `MODEL_UNAVAILABLE: ${msg}` };
        this.report.reglas = { ...this.report.reglas, ready: false, error: `RULES_UNAVAILABLE: ${msg}` };
      }
    }

    this.report.sha256Verified = Boolean(abShaAllOk === true && rgShaAllOk === true);
    return this.report;
  }

  getLoadReport(): ArtifactLoadReport {
    return this.report;
  }

  getChurnMetrics(): ChurnMetrics {
    if (!this.churnMetrics || !this.churnSession) {
      throw new Error(this.report.abandono.error ?? "MODEL_UNAVAILABLE: modelo de abandono no cargado.");
    }
    return this.churnMetrics;
  }

  getRulesPackage(): RulesPackage {
    if (!this.rulesPackage) {
      throw new Error(this.report.reglas.error ?? "RULES_UNAVAILABLE: reglas de asociación no cargadas.");
    }
    return this.rulesPackage;
  }

  getRulesMetrics(): RulesMetrics | null {
    return this.rulesMetrics;
  }

  /** Inferencia ONNX directa usando Float32Array (permite NaN para SimpleImputer dentro del grafo). */
  async predictRawVector(values: Array<number | null>): Promise<{ probabilidad: number; enRiesgo: boolean; probs: number[] }> {
    if (!this.churnSession || !this.churnMetrics) {
      throw new Error(this.report.abandono.error ?? "MODEL_UNAVAILABLE: modelo de abandono no cargado.");
    }
    const expectedLen = this.churnMetrics.onnx.features_order.length;
    if (values.length !== expectedLen) {
      throw new Error(`Longitud de vector inválida: recibida ${values.length}, esperada ${expectedLen}.`);
    }
    const floatArr = Float32Array.from(values.map((v) => (v === null || v === undefined ? Number.NaN : Number(v))));
    const tensor = new ort.Tensor("float32", floatArr, [1, expectedLen]);
    const outputs = await this.churnSession.run({ [this.churnMetrics.onnx.input_name]: tensor });
    const probTensor = outputs[this.churnMetrics.onnx.output_prob_name];
    if (!probTensor || !probTensor.data) {
      throw new Error(`Salida de probabilidad '${this.churnMetrics.onnx.output_prob_name}' vacía.`);
    }
    const probs = Array.from(probTensor.data as Float32Array, (x) => Number(x));
    const idx = this.churnMetrics.indice_probabilidad_positiva;
    if (idx < 0 || idx >= probs.length) {
      throw new Error(`indice_probabilidad_positiva (${idx}) fuera de rango para salida ONNX (${probs.length}).`);
    }
    const probabilidad = probs[idx];
    if (!Number.isFinite(probabilidad)) {
      throw new Error(`Probabilidad inválida en índice ${idx}.`);
    }
    return {
      probabilidad,
      enRiesgo: probabilidad >= this.churnMetrics.umbral,
      probs,
    };
  }

  async predictClient(clienteId: number, featureMap: Record<string, number>): Promise<ChurnPrediction> {
    const metrics = this.getChurnMetrics();
    const prepared = { ...featureMap };
    if (metrics.onnx.features_order.includes("segmento_kmeans")) {
      if (!metrics.segmentacion_features) throw new Error("Falta el segmentador del modelo de abandono.");
      prepared.segmento_kmeans = applyChurnSegment(prepared, metrics.segmentacion_features);
    }
    const vector = metrics.onnx.features_order.map((name) => {
      const val = prepared[name];
      return val === undefined ? Number.NaN : val;
    });
    const res = await this.predictRawVector(vector);

    const scored = metrics.features.map((meta) => {
      const raw = prepared[meta.nombre];
      const safeVal = Number.isFinite(raw) ? raw : meta.media_train;
      const z = meta.std_train > 1e-12 ? (safeVal - meta.media_train) / meta.std_train : 0;
      const sign = meta.direccion_riesgo === "mayor_aumenta_riesgo" ? 1 : -1;
      const impact = z * sign * meta.importancia_global;
      const efecto: "aumenta_riesgo" | "reduce_riesgo" = impact >= 0 ? "aumenta_riesgo" : "reduce_riesgo";
      return {
        variable: meta.nombre,
        valor: Number.isFinite(raw) ? Number(raw.toFixed(4)) : null,
        efecto,
        score: Math.abs(impact),
        explicacion: formatFactorExplanation(meta, raw),
      };
    });
    scored.sort((a, b) => b.score - a.score);

    return {
      cliente_id: clienteId,
      probabilidad_abandono: Number(res.probabilidad.toFixed(6)),
      umbral: metrics.umbral,
      en_riesgo: res.enRiesgo,
      factores_principales: scored.slice(0, 3).map(({ score: _s, ...rest }) => rest),
      version_modelo: metrics.version_modelo,
      run_id: metrics.run_id,
      fecha_corte: metrics.fecha_corte,
      corte_operativo: metrics.corte_operativo ?? metrics.fecha_corte,
      es_fixture: Boolean(metrics.es_fixture),
    };
  }
}

function formatFactorExplanation(meta: ChurnFeatureMeta, raw: number): string {
  if (!Number.isFinite(raw)) {
    return `${meta.nombre} no estuvo disponible al corte; se aplicó la mediana de entrenamiento.`;
  }
  switch (meta.nombre) {
    case "recencia_dias":
      return `Lleva ${Math.round(raw)} días sin comprar (referencia promedio: ${meta.media_train.toFixed(1)} días).`;
    case "frecuencia_90d":
      return `Registra ${Math.round(raw)} compra(s) en los últimos 90 días (referencia: ${meta.media_train.toFixed(1)}).`;
    case "monto_90d":
      return `Gasto neto de Q${raw.toFixed(2)} en los últimos 90 días (referencia: Q${meta.media_train.toFixed(2)}).`;
    case "tendencia_monto_90d":
      return raw < 0
        ? `Su gasto reciente cayó respecto al tramo previo de 45 días (tendencia ${raw.toFixed(2)}).`
        : `Su gasto reciente aumentó respecto al tramo previo de 45 días (tendencia ${raw.toFixed(2)}).`;
    case "tendencia_frecuencia_90d":
      return raw < 0
        ? `Redujo sus visitas en ${Math.abs(Math.round(raw))} compra(s) en los últimos 45 días.`
        : `Mantuvo o aumentó sus visitas en los últimos 45 días (${raw >= 0 ? "+" : ""}${Math.round(raw)}).`;
    default:
      return `${meta.nombre} observable al corte: ${raw.toFixed(2)} (referencia: ${meta.media_train.toFixed(2)}).`;
  }
}
