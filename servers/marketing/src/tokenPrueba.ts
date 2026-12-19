import { mintServiceToken } from "./auth.js";
import { SignJWT } from "jose";
import type { UserRole } from "./types.js";

// Utilidad de desarrollo para emitir un JWT HS256 temporal (5 min) leyendo ROBOTIN_JWT_SECRET del entorno.
async function main(): Promise<void> {
  const args = process.argv.slice(2);
  const getArg = (flag: string, fallback: string) => {
    const idx = args.indexOf(flag);
    return idx >= 0 && args[idx + 1] ? args[idx + 1] : fallback;
  };
  const secret = (process.env.ROBOTIN_JWT_SECRET ?? "").trim();
  if (!secret) {
    throw new Error("Falta ROBOTIN_JWT_SECRET en el entorno.");
  }
  const issuer = (process.env.ROBOTIN_JWT_ISSUER ?? "robotin").trim();
  const sub = getArg("--sub", "gerente");
  const rol = getArg("--rol", "gerente") as UserRole;

  if (sub.startsWith("svc-") || rol === "gerente") {
    console.log(await mintServiceToken(secret, issuer, sub, rol, 300));
    return;
  }

  const key = new TextEncoder().encode(secret);
  const now = Math.floor(Date.now() / 1000);
  const claims: Record<string, unknown> = { rol };
  if (rol === "cliente") claims.cliente_id = Number(getArg("--cliente-id", "15"));
  if (rol === "farmaceutico") claims.sucursal_id = Number(getArg("--sucursal-id", "1"));

  const tok = await new SignJWT(claims)
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer(issuer)
    .setSubject(sub)
    .setIssuedAt(now)
    .setExpirationTime(now + 300)
    .sign(key);
  console.log(tok);
}

main().catch((err) => {
  console.error((err as Error).message);
  process.exit(1);
});
