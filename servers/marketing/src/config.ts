import path from "node:path";

export interface MarketingConfig {
  port: number;
  bindHost: string;
  baseDatosMcpUrl: string;
  jwtSecret: string;
  jwtIssuer: string;
  serviceSub: string;
  allowedOrigins: string[];
  requireOrigin: boolean;
  modelsDir: string;
  pageSize: number;
  requireManifestMatch: boolean;
}

function parseCSV(raw: string | undefined): string[] {
  if (!raw) return [];
  return raw
    .split(",")
    .map((s) => s.trim().replace(/\/+$/, ""))
    .filter(Boolean);
}

export function loadConfig(): MarketingConfig {
  const port = Number(process.env.PORT ?? "8003");
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("PORT inválido");
  }

  const jwtSecret = (process.env.ROBOTIN_JWT_SECRET ?? "").trim();
  if (jwtSecret.length < 16) {
    throw new Error("ROBOTIN_JWT_SECRET es obligatorio y debe tener al menos 16 caracteres");
  }

  const baseDatosMcpUrl = (process.env.BASE_DATOS_MCP_URL ?? "").trim();
  if (!baseDatosMcpUrl) {
    throw new Error("BASE_DATOS_MCP_URL es obligatorio");
  }

  const pageSize = Number(process.env.MARKETING_DB_PAGE_SIZE ?? "500");
  if (!Number.isInteger(pageSize) || pageSize < 1 || pageSize > 500) {
    throw new Error("MARKETING_DB_PAGE_SIZE debe estar entre 1 y 500");
  }

  return {
    port,
    bindHost: (process.env.BIND_HOST ?? "0.0.0.0").trim(),
    baseDatosMcpUrl,
    jwtSecret,
    jwtIssuer: (process.env.ROBOTIN_JWT_ISSUER ?? "robotin").trim(),
    serviceSub: (process.env.MARKETING_SERVICE_SUB ?? "svc-marketing").trim(),
    allowedOrigins: parseCSV(process.env.ALLOWED_ORIGINS),
    requireOrigin: (process.env.REQUIRE_ORIGIN ?? "false").trim().toLowerCase() === "true",
    modelsDir: path.resolve(process.env.MARKETING_MODELS_DIR ?? "./fixtures/models"),
    pageSize,
    requireManifestMatch: (process.env.MARKETING_REQUIRE_RUN_MATCH ?? "false").trim().toLowerCase() === "true",
  };
}
