import dotenv from "dotenv";
import path from "node:path";

dotenv.config();
dotenv.config({ path: path.resolve(process.cwd(), "../../.env") });

function resolveJwtSecret(): string {
  const s = (process.env.JWT_SECRET_KEY || process.env.SECRET_KEY || "").trim();
  if (s.length >= 32) return s;
  return "fingroww-dev-local-fallback-key-fingroww-dev";
}

export const env = {
  PORT: Number(process.env.PORT || 8788),
  NODE_ENV: process.env.NODE_ENV || "development",
  MONGODB_URI: (
    process.env.MONGODB_URI ||
    process.env.MONGO_URL ||
    process.env.mongo_url ||
    process.env.MONGO_URI ||
    ""
  ).trim(),
  MONGODB_DB_NAME: (process.env.MONGODB_DB_NAME || "fingroww_db").trim(),
  JWT_SECRET_KEY: resolveJwtSecret(),
  ACCESS_TOKEN_EXPIRE_MINUTES: Number(process.env.ACCESS_TOKEN_EXPIRE_MINUTES || 15),
  REFRESH_TOKEN_EXPIRE_DAYS: Number(process.env.REFRESH_TOKEN_EXPIRE_DAYS || 7),
  SECRET_ENCRYPTION_KEY: process.env.SECRET_ENCRYPTION_KEY || resolveJwtSecret(),
  DEFAULT_SUPER_ADMIN_EMAIL: (process.env.DEFAULT_SUPER_ADMIN_EMAIL || "admin@fingroww.tech").trim().toLowerCase(),
  DEFAULT_SUPER_ADMIN_PASSWORD: process.env.DEFAULT_SUPER_ADMIN_PASSWORD || "FinGroww@Admin",
  ALLOWED_ORIGINS: [
    "https://fingroww.tech",
    "https://www.fingroww.tech",
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    "http://127.0.0.1:8788",
    "http://localhost:8788",
  ],
};
