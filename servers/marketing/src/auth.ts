import { SignJWT, jwtVerify } from "jose";
import type { IncomingMessage } from "node:http";
import type { AuthClaims, UserRole } from "./types.js";

const VALID_ROLES = new Set<UserRole>(["cliente", "farmaceutico", "gerente"]);

export class AuthError extends Error {
  constructor(
    public readonly statusCode: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "AuthError";
  }
}

export interface AuthValidatorOptions {
  secret: string;
  issuer: string;
  allowedOrigins: string[];
  requireOrigin: boolean;
}

export class AuthValidator {
  private readonly secretKey: Uint8Array;
  private readonly issuer: string;
  private readonly allowedOrigins: Set<string>;
  private readonly requireOrigin: boolean;

  constructor(opts: AuthValidatorOptions) {
    this.secretKey = new TextEncoder().encode(opts.secret);
    this.issuer = opts.issuer;
    this.allowedOrigins = new Set(opts.allowedOrigins.map((o) => o.trim().replace(/\/+$/, "")).filter(Boolean));
    this.requireOrigin = opts.requireOrigin;
  }

  checkOrigin(originHeader: string | undefined): void {
    const normalized = (originHeader ?? "").trim().replace(/\/+$/, "");
    if (!normalized) {
      if (this.requireOrigin) {
        throw new AuthError(403, "ORIGIN_REQUIRED", "Encabezado Origin requerido.");
      }
      return;
    }
    if (this.allowedOrigins.size > 0 && !this.allowedOrigins.has(normalized)) {
      throw new AuthError(403, "ORIGIN_NOT_ALLOWED", "Origen no autorizado.");
    }
  }

  async verifyBearer(authHeader: string | undefined): Promise<AuthClaims> {
    const header = (authHeader ?? "").trim();
    if (!header.startsWith("Bearer ")) {
      throw new AuthError(401, "UNAUTHORIZED", "Token Bearer requerido.");
    }
    const token = header.slice("Bearer ".length).trim();
    if (!token) {
      throw new AuthError(401, "UNAUTHORIZED", "Token Bearer vacío.");
    }

    let payload: Record<string, unknown>;
    try {
      const verified = await jwtVerify(token, this.secretKey, {
        algorithms: ["HS256"],
        issuer: this.issuer,
      });
      payload = verified.payload as Record<string, unknown>;
    } catch {
      throw new AuthError(401, "UNAUTHORIZED", "Token inválido, alterado o vencido.");
    }

    if (typeof payload.exp !== "number") {
      throw new AuthError(401, "UNAUTHORIZED", "Token sin expiración.");
    }
    const sub = typeof payload.sub === "string" ? payload.sub.trim() : "";
    if (!sub) {
      throw new AuthError(401, "UNAUTHORIZED", "Token sin claim sub.");
    }
    const rol = payload.rol as UserRole;
    if (!VALID_ROLES.has(rol)) {
      throw new AuthError(401, "UNAUTHORIZED", "Rol no reconocido en token.");
    }

    const isService = sub.startsWith("svc-");
    const clienteId = typeof payload.cliente_id === "number" ? payload.cliente_id : undefined;
    const sucursalId = typeof payload.sucursal_id === "number" ? payload.sucursal_id : undefined;

    if (rol === "cliente" && (!Number.isInteger(clienteId) || (clienteId ?? 0) <= 0)) {
      throw new AuthError(401, "UNAUTHORIZED", "Rol cliente requiere cliente_id válido.");
    }
    if (rol === "farmaceutico" && !isService && (!Number.isInteger(sucursalId) || (sucursalId ?? 0) <= 0)) {
      throw new AuthError(401, "UNAUTHORIZED", "Rol farmaceutico requiere sucursal_id válido.");
    }

    return { sub, rol, cliente_id: clienteId, sucursal_id: sucursalId };
  }

  async verifyRequest(req: IncomingMessage): Promise<AuthClaims> {
    const originHeader = typeof req.headers.origin === "string" ? req.headers.origin : undefined;
    const authHeader = typeof req.headers.authorization === "string" ? req.headers.authorization : undefined;
    this.checkOrigin(originHeader);
    return this.verifyBearer(authHeader);
  }
}

export async function mintServiceToken(
  secret: string,
  issuer: string,
  sub: string,
  rol: UserRole,
  ttlSeconds = 300,
): Promise<string> {
  const key = new TextEncoder().encode(secret);
  const now = Math.floor(Date.now() / 1000);
  return new SignJWT({ rol })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuer(issuer)
    .setSubject(sub)
    .setIssuedAt(now)
    .setExpirationTime(now + ttlSeconds)
    .sign(key);
}
