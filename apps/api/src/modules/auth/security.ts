import crypto from "node:crypto";
import jwt from "jsonwebtoken";
import { env } from "../../config/env.js";

/**
 * Hashes password using scrypt in exact format compatible with Python backend:
 * scrypt$16384$8$1$<salt_hex>$<derived_hex>
 */
export function hashPassword(password: string): string {
  if (!password) throw new Error("Password cannot be empty");
  const salt = crypto.randomBytes(16);
  const derived = crypto.scryptSync(password, salt, 32, { N: 16384, r: 8, p: 1 });
  return `scrypt$16384$8$1$${salt.toString("hex")}$${derived.toString("hex")}`;
}

export function verifyPassword(
  password: string,
  storedHash: string
): { valid: boolean; needsRehash: boolean } {
  if (!password || !storedHash) return { valid: false, needsRehash: false };

  if (storedHash.startsWith("scrypt$")) {
    const parts = storedHash.split("$");
    if (parts.length !== 6) return { valid: false, needsRehash: false };
    const n = Number(parts[1]);
    const r = Number(parts[2]);
    const p = Number(parts[3]);
    const salt = Buffer.from(parts[4], "hex");
    const expected = Buffer.from(parts[5], "hex");
    const derived = crypto.scryptSync(password, salt, expected.length, { N: n, r, p });
    const valid =
      derived.length === expected.length && crypto.timingSafeEqual(derived, expected);
    return { valid, needsRehash: false };
  }

  // Legacy SHA-256 fallback
  const sha = crypto.createHash("sha256").update(password).digest("hex");
  const valid =
    sha.length === storedHash.length &&
    crypto.timingSafeEqual(Buffer.from(sha), Buffer.from(storedHash));
  return { valid, needsRehash: valid };
}

export function hashTokenIdentifier(raw: string): string {
  return crypto.createHash("sha256").update(raw).digest("hex");
}

export interface JwtPayload {
  sub: string;
  email: string;
  role: string;
  sid: string;
  username: string;
  type: "access" | "refresh";
  jti?: string;
}

export function createAccessToken(payload: Omit<JwtPayload, "type">): string {
  return jwt.sign({ ...payload, type: "access" }, env.JWT_SECRET_KEY, {
    expiresIn: `${env.ACCESS_TOKEN_EXPIRE_MINUTES}m`,
  });
}

export function createRefreshToken(userId: string, sessionId: string): { token: string; jti: string } {
  const jti = crypto.randomUUID();
  const token = jwt.sign(
    { sub: userId, sid: sessionId, type: "refresh", jti },
    env.JWT_SECRET_KEY,
    { expiresIn: `${env.REFRESH_TOKEN_EXPIRE_DAYS}d` }
  );
  return { token, jti };
}

export function verifyJwtToken(token: string): JwtPayload | null {
  try {
    return jwt.verify(token, env.JWT_SECRET_KEY) as JwtPayload;
  } catch {
    return null;
  }
}

export function encryptSecret(plain: string): string {
  const key = crypto.createHash("sha256").update(env.SECRET_ENCRYPTION_KEY).digest();
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, iv);
  const enc = Buffer.concat([cipher.update(plain, "utf8"), cipher.final()]);
  const tag = cipher.getAuthTag();
  return `${iv.toString("hex")}:${tag.toString("hex")}:${enc.toString("hex")}`;
}

export function decryptSecret(cipherText: string): string {
  const [ivHex, tagHex, dataHex] = cipherText.split(":");
  if (!ivHex || !tagHex || !dataHex) return "";
  const key = crypto.createHash("sha256").update(env.SECRET_ENCRYPTION_KEY).digest();
  const decipher = crypto.createDecipheriv("aes-256-gcm", key, Buffer.from(ivHex, "hex"));
  decipher.setAuthTag(Buffer.from(tagHex, "hex"));
  return Buffer.concat([decipher.update(Buffer.from(dataHex, "hex")), decipher.final()]).toString("utf8");
}
