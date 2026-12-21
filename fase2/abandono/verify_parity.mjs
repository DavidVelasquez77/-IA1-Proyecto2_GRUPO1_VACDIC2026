#!/usr/bin/env node
/**
 * Verificador de paridad Python <-> TypeScript (onnxruntime-node) para #19.
 * Usa exactamente las mismas rutas y reglas de carga que servers/marketing/.
 *
 * Uso:
 *   node fase2/abandono/verify_parity.mjs --models-dir models/abandono [--out salida.json] [--check-features fixture.json]
 */
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const repoRoot = path.resolve(import.meta.dirname, "../..");
const marketingPkg = path.join(repoRoot, "servers/marketing/package.json");
const require = createRequire(marketingPkg);
const ort = require("onnxruntime-node");

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--") && i + 1 < argv.length) {
      args[argv[i].slice(2)] = argv[i + 1];
      i++;
    }
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const modelsDir = path.resolve(args["models-dir"] || "models/abandono");
const modelPath = path.join(modelsDir, "model.onnx");
const metricsPath = path.join(modelsDir, "metrics.json");

const metrics = JSON.parse(fs.readFileSync(metricsPath, "utf8"));
const session = await ort.InferenceSession.create(modelPath);

const inputName = metrics.onnx.input_name;
const probName = metrics.onnx.output_prob_name;
const posIdx = metrics.indice_probabilidad_positiva;
const threshold = metrics.umbral;
const tolerance = metrics.paridad_python?.tolerancia ?? 1e-5;

if (!session.inputNames.includes(inputName)) {
  throw new Error(`Input '${inputName}' no encontrado en ONNX (${session.inputNames.join(", ")}).`);
}
if (!session.outputNames.includes(probName)) {
  throw new Error(`Output '${probName}' no encontrado en ONNX (${session.outputNames.join(", ")}).`);
}

async function runCase(label, entry) {
  const values = entry.values.map((v) => (v === null || v === undefined ? Number.NaN : Number(v)));
  const tensor = new ort.Tensor("float32", Float32Array.from(values), [1, values.length]);
  const outputs = await session.run({ [inputName]: tensor });
  const probs = Array.from(outputs[probName].data, (x) => Number(x));
  const probTs = probs[posIdx];
  const probPy = Number(entry.prob_onnx_py);
  const diff = Math.abs(probTs - probPy);
  const enRiesgoTs = probTs >= threshold;
  const ok = diff <= tolerance && enRiesgoTs === Boolean(entry.en_riesgo);
  return {
    caso: label,
    prob_onnx_py: probPy,
    prob_onnx_ts: Number(probTs.toFixed(8)),
    diff_abs: Number(diff.toExponential(3)),
    umbral: threshold,
    en_riesgo_py: Boolean(entry.en_riesgo),
    en_riesgo_ts: enRiesgoTs,
    paridad_ok: ok,
  };
}

const results = [];
results.push(await runCase("vector_completo", metrics.paridad_python.vector_completo));
results.push(await runCase("vector_con_nan_antiguedad", metrics.paridad_python.vector_con_nan_antiguedad));

const summary = {
  models_dir: path.relative(repoRoot, modelsDir),
  version_modelo: metrics.version_modelo,
  run_id: metrics.run_id,
  fecha_corte: metrics.fecha_corte,
  clasificador: metrics.clasificador,
  indice_probabilidad_positiva: posIdx,
  input_name: inputName,
  output_prob_name: probName,
  tolerancia: tolerance,
  todos_ok: results.every((r) => r.paridad_ok),
  casos: results,
};

const jsonText = JSON.stringify(summary, null, 2) + "\n";
if (args.out) {
  const outPath = path.resolve(args.out);
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, jsonText, "utf8");
}
process.stdout.write(jsonText);
if (!summary.todos_ok) {
  process.exit(1);
}
