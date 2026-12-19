import fs from "node:fs";
import path from "node:path";
import * as ort from "onnxruntime-node";
import type {
  ChurnFeatureMeta,
  ChurnMetrics,
  ClientSaleLine,
  RulesMetrics,
  RulesPackage,
} from "./types.js";

export interface ArtifactLoadReport {
  modelsDir: string;
  manifestRunId: string | null;
  manifestCorte: string | null;
  abandono: {
    ready: boolean;
    error: string | null;
    version: string | null;
    run_id: string | null;
    fecha_corte: string | null;
    es_fixture: boolean;
  };
  reglas: {
    ready: boolean;
    error: string | null;
    version: string | null;
    run_id: string | null;
    fecha_corte: string | null;
    es_fixture: boolean;
  };
}

export interface ChurnPrediction {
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

function validateChurnMetrics(obj: Record<string, unknown>): ChurnMetrics {
  const required = [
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
  const idxPos = Number(obj.indice_probabilidad_positiva);
  if (!Number.isInteger(idxPos) || idxPos < 0 || idxPos > 10) {
    throw new Error("indice_probabilidad_positiva inválido en metrics.json.");
  }
  const umbral = Number(obj.umbral);
  if (!Number.isFinite(umbral) || umbral <= 0 || umbral >= 1) {
    throw new Error("umbral inválido en metrics.json (debe estar en (0, 1)).");
  }
  return obj as unknown as ChurnMetrics;
}

function validateRulesPackage(obj: Record<string, unknown>): RulesPackage {
  for (const key of ["reglas_version", "run_id", "fecha_corte", "parametros", "reglas"]) {
    if (!(key in obj)) {
      throw new Error(`reglas.json incompleto: falta '${key}'.`);
    }
  }
  const reglas = obj.reglas;
  if (!Array.isArray(reglas)) {
    throw new Error("reglas.json: 'reglas' debe ser un arreglo.");
  }
  for (let i = 0; i < reglas.length; i++) {
    const r = reglas[i] as Record<string, unknown>;
    if (
      !Array.isArray(r.antecedentes) ||
      !Array.isArray(r.consecuentes) ||
      typeof r.soporte !== "number" ||
      typeof r.confianza !== "number" ||
      typeof r.lift !== "number"
    ) {
      throw new Error(`reglas.json: regla[${i}] inválida o incompleta.`);
    }
    if (!r.tipo_regla) {
      r.tipo_regla = r.antecedentes.length === 1 && r.consecuentes.length === 1 ? "simple" : "multi_antecedente";
    }
  }
  return obj as unknown as RulesPackage;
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

export class ArtifactStore {
  private churnSession: ort.InferenceSession | null = null;
  private churnMetrics: ChurnMetrics | null = null;
  private rulesPackage: RulesPackage | null = null;
  private rulesMetrics: RulesMetrics | null = null;
  private report: ArtifactLoadReport;

  constructor(modelsDir: string) {
    this.report = {
      modelsDir,
      manifestRunId: null,
      manifestCorte: null,
      abandono: { ready: false, error: null, version: null, run_id: null, fecha_corte: null, es_fixture: false },
      reglas: { ready: false, error: null, version: null, run_id: null, fecha_corte: null, es_fixture: false },
    };
  }

  async load(requireManifestMatch = false): Promise<ArtifactLoadReport> {
    const dir = this.report.modelsDir;
    let modelRel = "abandono/model.onnx";
    let churnMetricsRel = "abandono/metrics.json";
    let rulesRel = "reglas/reglas.json";
    let rulesMetricsRel = "reglas/metrics.json";

    const manifestPath = path.join(dir, "manifest.json");
    if (fs.existsSync(manifestPath)) {
      try {
        const m = readJSON(manifestPath);
        this.report.manifestRunId = typeof m.run_id === "string" ? m.run_id : null;
        this.report.manifestCorte = typeof m.fecha_corte === "string" ? m.fecha_corte : null;
        const ab = m.abandono as Record<string, unknown> | undefined;
        const rg = m.reglas as Record<string, unknown> | undefined;
        if (typeof ab?.model_path === "string") modelRel = ab.model_path;
        if (typeof ab?.metrics_path === "string") churnMetricsRel = ab.metrics_path;
        if (typeof rg?.rules_path === "string") rulesRel = rg.rules_path;
        if (typeof rg?.metrics_path === "string") rulesMetricsRel = rg.metrics_path;
      } catch (err) {
        this.report.abandono.error = `manifest.json inválido: ${(err as Error).message}`;
        this.report.reglas.error = this.report.abandono.error;
      }
    }

    // 1. Cargar modelo ONNX de abandono (fallo controlado si falta/corrompido)
    try {
      const mPath = path.join(dir, churnMetricsRel);
      const oPath = path.join(dir, modelRel);
      if (!fs.existsSync(mPath)) throw new Error(`No existe ${churnMetricsRel}`);
      if (!fs.existsSync(oPath)) throw new Error(`No existe ${modelRel}`);
      const metrics = validateChurnMetrics(readJSON(mPath));
      if (requireManifestMatch && this.report.manifestRunId && metrics.run_id !== this.report.manifestRunId) {
        throw new Error(`run_id de abandono (${metrics.run_id}) no coincide con manifest (${this.report.manifestRunId}).`);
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
      };
    }

    // 2. Cargar reglas de asociación JSON (fallo controlado independiente del ONNX)
    try {
      const rPath = path.join(dir, rulesRel);
      const rmPath = path.join(dir, rulesMetricsRel);
      if (!fs.existsSync(rPath)) throw new Error(`No existe ${rulesRel}`);
      const pkg = validateRulesPackage(readJSON(rPath));
      if (requireManifestMatch && this.report.manifestRunId && pkg.run_id !== this.report.manifestRunId) {
        throw new Error(`run_id de reglas (${pkg.run_id}) no coincide con manifest (${this.report.manifestRunId}).`);
      }
      let rm: RulesMetrics | null = null;
      if (fs.existsSync(rmPath)) {
        rm = readJSON(rmPath) as unknown as RulesMetrics;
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
      };
    }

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
    const vector = metrics.onnx.features_order.map((name) => {
      const val = featureMap[name];
      return val === undefined ? Number.NaN : val;
    });
    const res = await this.predictRawVector(vector);

    const scored = metrics.features.map((meta) => {
      const raw = featureMap[meta.nombre];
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
