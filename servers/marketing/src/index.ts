import { ArtifactStore } from "./artifacts.js";
import { AuthValidator } from "./auth.js";
import { loadConfig } from "./config.js";
import { BaseDatosMCPClient } from "./dbClient.js";
import { MarketingService, createHttpServer } from "./mcpServer.js";

async function main(): Promise<void> {
  const cfg = loadConfig();

  const artifacts = new ArtifactStore(cfg.modelsDir);
  const report = await artifacts.load(cfg.requireManifestMatch);
  console.log(
    `[marketing-mcp] artefactos -> abandono=${report.abandono.ready ? report.abandono.version : report.abandono.error} | reglas=${report.reglas.ready ? report.reglas.version : report.reglas.error}`,
  );

  const dbClient = new BaseDatosMCPClient({
    endpointUrl: cfg.baseDatosMcpUrl,
    jwtSecret: cfg.jwtSecret,
    jwtIssuer: cfg.jwtIssuer,
    serviceSub: cfg.serviceSub,
    pageSize: cfg.pageSize,
  });

  const validator = new AuthValidator({
    secret: cfg.jwtSecret,
    issuer: cfg.jwtIssuer,
    allowedOrigins: cfg.allowedOrigins,
    requireOrigin: cfg.requireOrigin,
  });

  const service = new MarketingService(dbClient, artifacts);
  const server = createHttpServer(service, artifacts, validator);

  server.listen(cfg.port, cfg.bindHost, () => {
    console.log(`[marketing-mcp] escuchando en http://${cfg.bindHost}:${cfg.port}/mcp`);
  });

  const shutdown = () => {
    server.close(() => process.exit(0));
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}

main().catch((err) => {
  console.error("[marketing-mcp] fallo al iniciar:", (err as Error).message);
  process.exit(1);
});
