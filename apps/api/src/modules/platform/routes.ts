import crypto from "node:crypto";
import type { FastifyInstance } from "fastify";
import { getIstString } from "@fingroww/shared";
import {
  AcademyCourseModel,
  AuditLogModel,
  BrokerConfigModel,
  FeatureFlagModel,
  NotificationModel,
  PaperAccountModel,
  PlanModel,
  SessionModel,
  SupportTicketModel,
  TradingJournalModel,
  UserModel,
  WatchlistModel,
} from "../../db/models/index.js";
import { authenticateRequest, requireRoles } from "../../middleware/authGuard.js";
import { encryptSecret } from "../auth/security.js";
import { paperManager } from "../paper/engine.js";

const INDIAN_BROKERS = [
  { id: "zerodha", name: "Zerodha Kite", status: "ready", auth_type: "OAuth2 / Request Token" },
  { id: "angel", name: "Angel One SmartAPI", status: "ready", auth_type: "API Key + TOTP" },
  { id: "upstox", name: "Upstox API v2", status: "ready", auth_type: "OAuth2" },
  { id: "dhan", name: "Dhan HQ", status: "ready", auth_type: "Client ID + Access Token" },
  { id: "fyers", name: "Fyers API v3", status: "ready", auth_type: "OAuth2" },
  { id: "aliceblue", name: "Alice Blue ANT", status: "ready", auth_type: "API Key" },
  { id: "kotak", name: "Kotak Neo", status: "ready", auth_type: "Consumer Key + MPIN" },
  { id: "groww", name: "Groww Trade", status: "beta", auth_type: "API Token" },
];

const userKillSwitches = new Map<string, { active: boolean; reason: string }>();

export async function registerPlatformRoutes(app: FastifyInstance): Promise<void> {
  // 1. AI Multi-Agent Swarm
  app.get("/api/agents/status", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const ks = userKillSwitches.get(user.trading_profile_name) || { active: false, reason: "" };
    return {
      ok: true,
      kill_switch: ks,
      agents: [
        { name: "Sentinel Scout", status: "ACTIVE", role: "15m/1H/5M Universe Scanner" },
        { name: "Quant Brain", status: "ACTIVE", role: "0-100 Confluence & Regime Scorer" },
        { name: "Execution Sniper", status: "ACTIVE", role: "Paper & Broker Order Router" },
        { name: "Position Guardian", status: "ACTIVE", role: "Dynamic TSL & Theta Monitor" },
        { name: "Risk Supervisor", status: ks.active ? "HALTED" : "ACTIVE", role: "5% Drawdown & Kill Switch" },
      ],
      timestamp: getIstString(),
    };
  });

  app.post("/api/agents/kill-switch", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const body = (request.body as Record<string, unknown>) || {};
    const active = Boolean(body.active);
    const reason = String(body.reason || (active ? "Manual Kill Switch Activated" : ""));
    userKillSwitches.set(user.trading_profile_name, { active, reason });
    return { ok: true, kill_switch: { active, reason } };
  });

  app.post("/api/agents/scan", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const signals = await sess.scanAndEvaluateSetups(true);
    return { ok: true, count: signals.length, signals, no_trade_decisions: sess.noTradeDecisions };
  });

  // 2. Indian Brokers (PAPER vs REAL mode + encrypted keys)
  app.get("/api/broker/list", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    return { ok: true, brokers: INDIAN_BROKERS };
  });

  app.get("/api/broker/status", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const cfg = await BrokerConfigModel.findOne({ user_name: user.trading_profile_name }, { _id: 0, encrypted_secret: 0 }).lean<Record<string, any>>();
    return {
      ok: true,
      mode: cfg?.mode || "PAPER",
      connected_broker: cfg?.broker_id || null,
      brokers: INDIAN_BROKERS,
    };
  });

  app.post("/api/broker/connect", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const body = (request.body as Record<string, unknown>) || {};
    const brokerId = String(body.broker_id || "zerodha").toLowerCase();
    const apiKey = String(body.api_key || "");
    const apiSecret = String(body.api_secret || "");
    if (!apiKey || !apiSecret) {
      return reply.code(400).send({ ok: false, error: "api_key and api_secret are required" });
    }
    await BrokerConfigModel.updateOne(
      { user_name: user.trading_profile_name },
      {
        $set: {
          user_name: user.trading_profile_name,
          user_id: user.user_id,
          broker_id: brokerId,
          api_key_masked: `${apiKey.slice(0, 4)}****`,
          encrypted_secret: encryptSecret(JSON.stringify({ apiKey, apiSecret })),
          mode: String(body.mode || "PAPER").toUpperCase(),
          updated_at: getIstString(),
        },
      },
      { upsert: true }
    );
    return { ok: true, message: `${brokerId} credentials encrypted & saved.` };
  });

  // 3. Dashboard Overview & Watchlists
  app.get("/api/v2/dashboard/overview", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const [watchlists, notifications, accounts] = await Promise.all([
      WatchlistModel.find({ user_id: user.user_id }, { _id: 0 }).lean(),
      NotificationModel.find({ user_id: user.user_id }, { _id: 0 }).sort({ created_at: -1 }).limit(10).lean(),
      PaperAccountModel.find({ user_id: user.user_id }, { _id: 0 }).lean(),
    ]);
    return {
      ok: true,
      user,
      paper: sess.getAccountSummary(),
      active_positions_count: sess.positions.length,
      watchlists,
      notifications,
      accounts,
    };
  });

  app.get("/api/v2/journal", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const entries = await TradingJournalModel.find({ user_id: user.user_id }, { _id: 0 }).sort({ created_at: -1 }).lean();
    return { ok: true, entries };
  });

  app.post("/api/v2/journal", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const body = (request.body as Record<string, unknown>) || {};
    const entry = {
      journal_id: "JRN-" + crypto.randomBytes(4).toString("hex").toUpperCase(),
      user_id: user.user_id,
      symbol: String(body.symbol || "NIFTY 50"),
      side: String(body.side || "BUY"),
      pnl: Number(body.pnl || 0),
      notes: String(body.notes || ""),
      emotion: String(body.emotion || "Disciplined"),
      created_at: new Date().toISOString(),
    };
    await TradingJournalModel.create(entry);
    return reply.code(201).send({ ok: true, entry });
  });

  app.post("/api/v2/watchlists", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sym = String((request.body as Record<string, unknown>)?.symbol || "").trim().toUpperCase();
    if (!sym) return reply.code(400).send({ ok: false, error: "Symbol is required" });
    await WatchlistModel.updateOne(
      { user_id: user.user_id, symbol: sym },
      { $setOnInsert: { user_id: user.user_id, symbol: sym, created_at: new Date().toISOString() } },
      { upsert: true }
    );
    const items = await WatchlistModel.find({ user_id: user.user_id }, { _id: 0 }).lean();
    return reply.code(201).send({ ok: true, watchlists: items });
  });

  app.delete("/api/v2/watchlists/:symbol", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const { symbol } = request.params as { symbol: string };
    await WatchlistModel.deleteOne({ user_id: user.user_id, symbol: symbol.trim().toUpperCase() });
    const items = await WatchlistModel.find({ user_id: user.user_id }, { _id: 0 }).lean();
    return { ok: true, watchlists: items };
  });

  // 4. Plans & Academy LMS (Public catalog)
  app.get("/api/v2/subscriptions/plans", async () => {
    const plans = await PlanModel.find({}, { _id: 0 }).lean();
    return { ok: true, plans };
  });

  app.get("/api/v2/academy/courses", async () => {
    const courses = await AcademyCourseModel.find({}, { _id: 0 }).sort({ stage: 1 }).lean();
    return { ok: true, courses };
  });

  // 4b. Support Ticket Submission
  app.post("/api/v2/support/ticket", async (request, reply) => {
    const user = await authenticateRequest(request, reply).catch(() => null);
    const body = (request.body as Record<string, unknown>) || {};
    const subject = String(body.subject || "").trim();
    const message = String(body.message || "").trim();
    if (!subject || !message) {
      return reply.code(400).send({ ok: false, error: "Subject and message are required" });
    }
    const ticket = {
      ticket_id: "TKT-" + crypto.randomBytes(4).toString("hex").toUpperCase(),
      user_id: user?.user_id || "GUEST",
      email: String(body.email || user?.email || ""),
      subject,
      message,
      status: "open",
      created_at: new Date().toISOString(),
    };
    await SupportTicketModel.create(ticket);
    return reply.code(201).send({ ok: true, ticket });
  });

  // 5. Admin & Super Admin Control Centre
  app.get(
    "/api/v2/admin/users",
    { preHandler: requireRoles("super_admin", "admin", "support", "analyst") },
    async () => {
      const users = await UserModel.find({}, { _id: 0, password_hash: 0 }).sort({ created_at: -1 }).limit(200).lean();
      return { ok: true, count: users.length, users };
    }
  );

  app.patch(
    "/api/v2/admin/users/:userId",
    { preHandler: requireRoles("super_admin", "admin") },
    async (request, reply) => {
      const { userId } = request.params as { userId: string };
      const body = (request.body as Record<string, unknown>) || {};
      const actor = request.authUser!;
      const target = await UserModel.findOne({ user_id: userId }).lean<Record<string, any>>();
      if (!target) return reply.code(404).send({ ok: false, error: "User not found" });

      if (target.role === "super_admin" && actor.role !== "super_admin") {
        return reply.code(403).send({ ok: false, error: "Only super_admin can modify a super_admin" });
      }

      const patch: Record<string, unknown> = { updated_at: new Date().toISOString() };
      for (const k of ["role", "account_status", "subscription_plan", "full_name"]) {
        if (body[k] !== undefined) patch[k] = body[k];
      }
      await UserModel.updateOne({ user_id: userId }, { $set: patch });

      if (patch.account_status && ["suspended", "banned", "deleted"].includes(String(patch.account_status))) {
        await SessionModel.updateMany({ user_id: userId }, { $set: { is_revoked: true } });
      }
      await AuditLogModel.create({
        actor_id: actor.user_id,
        actor_role: actor.role,
        action: "ADMIN_USER_UPDATE",
        target: `users/${userId}`,
        ip_address: request.ip,
        created_at: new Date().toISOString(),
      });

      const updated = await UserModel.findOne({ user_id: userId }, { _id: 0, password_hash: 0 }).lean();
      return { ok: true, user: updated };
    }
  );

  app.get(
    "/api/v2/admin/overview",
    { preHandler: requireRoles("super_admin", "admin", "support", "analyst") },
    async () => {
      const [totalUsers, activeSessions, openTickets, flags, auditLogs] = await Promise.all([
        UserModel.countDocuments({}),
        SessionModel.countDocuments({ is_revoked: false }),
        SupportTicketModel.countDocuments({ status: { $ne: "closed" } }),
        FeatureFlagModel.find({}, { _id: 0 }).lean(),
        AuditLogModel.find({}, { _id: 0 }).sort({ created_at: -1 }).limit(30).lean(),
      ]);
      return {
        ok: true,
        stats: { totalUsers, activeSessions, openTickets },
        feature_flags: flags,
        audit_logs: auditLogs,
      };
    }
  );

  app.patch(
    "/api/v2/admin/flags/:key",
    { preHandler: requireRoles("super_admin", "admin") },
    async (request, reply) => {
      const { key } = request.params as { key: string };
      const enabled = Boolean((request.body as Record<string, unknown>)?.enabled);
      await FeatureFlagModel.updateOne(
        { key },
        { $set: { enabled, updated_at: new Date().toISOString() } }
      );
      const flag = await FeatureFlagModel.findOne({ key }, { _id: 0 }).lean();
      if (!flag) return reply.code(404).send({ ok: false, error: "Flag not found" });
      return { ok: true, flag };
    }
  );
}
