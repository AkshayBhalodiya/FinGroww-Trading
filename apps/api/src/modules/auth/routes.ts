import crypto from "node:crypto";
import type { FastifyInstance } from "fastify";
import { z } from "zod";
import { env } from "../../config/env.js";
import { dbState } from "../../db/mongo.js";
import {
  AuditLogModel,
  LoginHistoryModel,
  NotificationModel,
  PaperAccountModel,
  PreferenceModel,
  SessionModel,
  SubscriptionModel,
  UserModel,
} from "../../db/models/index.js";
import { authenticateRequest } from "../../middleware/authGuard.js";
import {
  createAccessToken,
  createRefreshToken,
  hashPassword,
  hashTokenIdentifier,
  verifyJwtToken,
  verifyPassword,
} from "./security.js";

const registerSchema = z.object({
  email: z.string().email().min(5),
  password: z.string().min(8),
  full_name: z.string().min(2),
  username: z.string().optional(),
  mobile_number: z.string().optional(),
  experience_level: z.string().default("beginner"),
  trading_style: z.string().default("intraday_momentum"),
});

const loginSchema = z.object({
  email: z.string().email(),
  password: z.string().min(1),
});

function sanitizeUser(u: Record<string, unknown>) {
  const copy = { ...u };
  delete copy.password_hash;
  delete copy._id;
  return copy;
}

async function createSessionAndTokens(
  user: Record<string, unknown>,
  ip: string,
  ua: string
) {
  const now = new Date();
  const expiresAt = new Date(now.getTime() + env.REFRESH_TOKEN_EXPIRE_DAYS * 86400 * 1000);
  const sessionId = "SES-" + crypto.randomBytes(6).toString("hex").toUpperCase();
  const userId = String(user.user_id);

  const accessToken = createAccessToken({
    sub: userId,
    email: String(user.email),
    role: String(user.role || "trader"),
    sid: sessionId,
    username: String(user.username),
  });
  const { token: refreshToken, jti } = createRefreshToken(userId, sessionId);

  await SessionModel.create({
    session_id: sessionId,
    user_id: userId,
    refresh_token_hash: hashTokenIdentifier(refreshToken),
    refresh_jti: jti,
    ip_address: ip,
    user_agent: ua.slice(0, 250),
    created_at: now.toISOString(),
    last_used_at: now.toISOString(),
    expires_at: expiresAt,
    is_revoked: false,
  });

  return { accessToken, refreshToken, sessionId };
}

export async function registerAuthRoutes(app: FastifyInstance): Promise<void> {
  app.get("/api/v2/health", async () => ({
    ok: true,
    engine: "FinGroww Node.js + Fastify API",
    db_mode: dbState.mode,
    mongo_configured: Boolean(env.MONGODB_URI && !env.MONGODB_URI.includes("<db_username>")),
    mongo_error: dbState.mode !== "mongodb_atlas" ? dbState.lastError : null,
  }));

  app.post("/api/v2/auth/register", async (request, reply) => {
    const parsed = registerSchema.safeParse(request.body);
    if (!parsed.success) {
      return reply.code(422).send({ ok: false, error: parsed.error.issues[0]?.message || "Invalid input" });
    }
    const body = parsed.data;
    const emailNorm = body.email.trim().toLowerCase();

    if (await UserModel.findOne({ email: emailNorm }).lean()) {
      return reply.code(409).send({ ok: false, error: "An account with this email already exists" });
    }

    const baseUname = (body.username || emailNorm.split("@")[0]).replace(/[^a-z0-9_]/gi, "").toLowerCase() || "trader";
    let username = baseUname;
    if (await UserModel.findOne({ username }).lean()) {
      username = `${baseUname}_${crypto.randomBytes(2).toString("hex")}`;
    }

    const userId = "USR-" + crypto.randomBytes(5).toString("hex").toUpperCase();
    const nowIso = new Date().toISOString();
    const cleanName = body.full_name.trim();

    const userDoc = {
      user_id: userId,
      email: emailNorm,
      username,
      full_name: cleanName,
      name: cleanName,
      trading_profile_name: cleanName,
      mobile_number: body.mobile_number ?? null,
      profile_image: null,
      password_hash: hashPassword(body.password),
      role: "trader",
      account_status: "active",
      is_email_verified: false,
      experience_level: body.experience_level,
      trading_style: body.trading_style,
      preferred_timeframe: "15m",
      risk_profile: "moderate",
      subscription_plan: "free",
      registered_at: nowIso,
      created_at: nowIso,
      last_login_at: nowIso,
    };

    await UserModel.create(userDoc);
    await Promise.all([
      PreferenceModel.updateOne(
        { user_id: userId },
        {
          $set: {
            user_id: userId,
            theme: "dark",
            default_chart_interval: "15m",
            sound_alerts: true,
            daily_loss_limit_pct: 5.0,
            updated_at: nowIso,
          },
        },
        { upsert: true }
      ),
      PaperAccountModel.create({
        account_id: "ACC-" + crypto.randomBytes(4).toString("hex").toUpperCase(),
        user_id: userId,
        name: "Primary AI Paper Account",
        virtual_capital: 100000,
        available_balance: 100000,
        realized_pnl: 0,
        unrealized_pnl: 0,
        is_default: true,
        created_at: nowIso,
      }),
      SubscriptionModel.create({
        subscription_id: "SUB-" + crypto.randomBytes(4).toString("hex").toUpperCase(),
        user_id: userId,
        plan_code: "free",
        status: "active",
        started_at: nowIso,
      }),
      NotificationModel.create({
        notification_id: "NTF-" + crypto.randomBytes(4).toString("hex").toUpperCase(),
        user_id: userId,
        title: "Welcome to FinGroww AI Terminal!",
        message: "Your ₹1,00,000 virtual paper trading account is active.",
        category: "system",
        is_read: false,
        created_at: nowIso,
      }),
      AuditLogModel.create({
        actor_id: userId,
        actor_role: "trader",
        action: "USER_REGISTER",
        target: `users/${userId}`,
        ip_address: request.ip,
        created_at: nowIso,
      }),
    ]);

    const { accessToken, refreshToken } = await createSessionAndTokens(
      userDoc,
      request.ip,
      String(request.headers["user-agent"] || "unknown")
    );

    return reply.code(201).send({
      ok: true,
      access_token: accessToken,
      refresh_token: refreshToken,
      token_type: "Bearer",
      expires_in: env.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
      user: sanitizeUser(userDoc),
    });
  });

  app.post("/api/v2/auth/login", async (request, reply) => {
    const parsed = loginSchema.safeParse(request.body);
    if (!parsed.success) {
      return reply.code(422).send({ ok: false, error: "Valid email and password are required" });
    }
    const emailNorm = parsed.data.email.trim().toLowerCase();
    const user = await UserModel.findOne({ email: emailNorm }).lean<Record<string, any>>();
    if (!user) {
      return reply.code(401).send({ ok: false, error: "Invalid email or password" });
    }
    if (["suspended", "banned", "deleted"].includes(String(user.account_status || ""))) {
      return reply.code(403).send({ ok: false, error: `Account is ${user.account_status}` });
    }

    const { valid, needsRehash } = verifyPassword(parsed.data.password, String(user.password_hash || ""));
    if (!valid) {
      await LoginHistoryModel.create({
        user_id: user.user_id,
        email: emailNorm,
        success: false,
        ip_address: request.ip,
        timestamp: new Date().toISOString(),
      });
      return reply.code(401).send({ ok: false, error: "Invalid email or password" });
    }

    const nowIso = new Date().toISOString();
    const updatePatch: Record<string, unknown> = { last_login_at: nowIso };
    if (needsRehash) updatePatch.password_hash = hashPassword(parsed.data.password);

    await Promise.all([
      UserModel.updateOne({ user_id: user.user_id }, { $set: updatePatch }),
      LoginHistoryModel.create({
        user_id: user.user_id,
        email: emailNorm,
        success: true,
        ip_address: request.ip,
        timestamp: nowIso,
      }),
    ]);

    const { accessToken, refreshToken } = await createSessionAndTokens(
      user as Record<string, unknown>,
      request.ip,
      String(request.headers["user-agent"] || "unknown")
    );

    return reply.send({
      ok: true,
      access_token: accessToken,
      refresh_token: refreshToken,
      token_type: "Bearer",
      expires_in: env.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
      user: sanitizeUser(user as Record<string, unknown>),
    });
  });

  app.post("/api/v2/auth/refresh", async (request, reply) => {
    const token = String((request.body as Record<string, unknown>)?.refresh_token || "").trim();
    const decoded = verifyJwtToken(token);
    if (!decoded || decoded.type !== "refresh") {
      return reply.code(401).send({ ok: false, error: "Invalid or expired refresh token" });
    }
    const existing = await SessionModel.findOne({
      session_id: decoded.sid,
      refresh_token_hash: hashTokenIdentifier(token),
      is_revoked: false,
    });
    if (!existing) {
      return reply.code(401).send({ ok: false, error: "Refresh session revoked" });
    }

    const user = await UserModel.findOne({ user_id: decoded.sub }).lean();
    if (!user) return reply.code(401).send({ ok: false, error: "User not found" });

    await SessionModel.updateOne({ session_id: decoded.sid }, { $set: { is_revoked: true } });
    const { accessToken, refreshToken } = await createSessionAndTokens(
      user as Record<string, unknown>,
      request.ip,
      String(request.headers["user-agent"] || "unknown")
    );

    return reply.send({
      ok: true,
      access_token: accessToken,
      refresh_token: refreshToken,
      token_type: "Bearer",
      expires_in: env.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
      user: sanitizeUser(user as Record<string, unknown>),
    });
  });

  app.post("/api/v2/auth/logout", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    await SessionModel.updateOne({ session_id: user.session_id }, { $set: { is_revoked: true } });
    return reply.send({ ok: true, message: "Logged out cleanly" });
  });

  app.get("/api/v2/users/me", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const doc = await UserModel.findOne({ user_id: user.user_id }, { _id: 0, password_hash: 0 }).lean();
    return reply.send({ ok: true, user: doc || user });
  });
}
