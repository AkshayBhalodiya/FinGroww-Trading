import compress from "@fastify/compress";
import cors from "@fastify/cors";
import helmet from "@fastify/helmet";
import rateLimit from "@fastify/rate-limit";
import Fastify from "fastify";
import { env } from "./config/env.js";
import { dbState } from "./db/mongo.js";
import { seedDefaults } from "./db/seed.js";
import { registerAuthRoutes } from "./modules/auth/routes.js";
import { registerMarketRoutes } from "./modules/market/routes.js";
import { paperManager } from "./modules/paper/engine.js";
import { registerPaperRoutes } from "./modules/paper/routes.js";
import { registerPlatformRoutes } from "./modules/platform/routes.js";

export async function buildApp() {
  const app = Fastify({ logger: { level: "info" } });

  await app.register(helmet, { contentSecurityPolicy: false });
  await app.register(cors, {
    origin: true,
    credentials: true,
    methods: ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
  });
  await app.register(compress, { global: true, threshold: 1024 });
  await app.register(rateLimit, { max: 200, timeWindow: "1 minute" });

  await registerAuthRoutes(app);
  await registerMarketRoutes(app);
  await registerPaperRoutes(app);
  await registerPlatformRoutes(app);

  return app;
}

async function start() {
  await dbState.connect();
  if (dbState.mode === "mongodb_atlas") {
    await seedDefaults();
  }

  const app = await buildApp();

  // Autonomous 15-second background worker for active paper sessions
  const bgInterval = setInterval(() => {
    paperManager.tickAllRunning().catch((err) => {
      app.log.warn({ err }, "Background paper tick error");
    });
  }, 15000);

  const shutdown = async () => {
    clearInterval(bgInterval);
    await app.close();
    process.exit(0);
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);

  await app.listen({ port: env.PORT, host: "0.0.0.0" });
}

if (process.argv[1]?.endsWith("server.js") || process.argv[1]?.endsWith("server.ts")) {
  start().catch((err) => {
    console.error("Failed to start FinGroww Node API:", err);
    process.exit(1);
  });
}
