/**
 * CLI validador de paquete versionado de Fase 2 antes de activarlo en Marketing (#20).
 *
 * Uso:
 *   node dist/validatePackage.js <ruta/a/paquete/models> [--allow-legacy]
 */
import { validatePackageDir } from "./artifacts.js";

function parseArgs(argv: string[]): { dir: string; strictManifest: boolean } {
  let dir = "";
  let strictManifest = true;
  for (const arg of argv) {
    if (arg === "--allow-legacy") {
      strictManifest = false;
    } else if (!arg.startsWith("--") && !dir) {
      dir = arg;
    }
  }
  if (!dir) {
    throw new Error("Uso: node dist/validatePackage.js <ruta/a/models> [--allow-legacy]");
  }
  return { dir, strictManifest };
}

async function main(): Promise<void> {
  const { dir, strictManifest } = parseArgs(process.argv.slice(2));
  const result = await validatePackageDir(dir, { strictManifest });
  process.stdout.write(JSON.stringify(result, null, 2) + "\n");
  if (!result.valid) {
    process.exit(1);
  }
}

main().catch((err) => {
  process.stderr.write(`[validate-package] ERROR: ${(err as Error).message}\n`);
  process.exit(1);
});
