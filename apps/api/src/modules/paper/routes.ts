import type { FastifyInstance } from "fastify";
import { authenticateRequest } from "../../middleware/authGuard.js";
import { paperManager, sessionStreamHub } from "./engine.js";

export async function registerPaperRoutes(app: FastifyInstance): Promise<void> {
  app.get("/api/paper/session/state", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    return { ok: true, state: sess.getState() };
  });

  app.post("/api/paper/config", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const body = (request.body as Record<string, unknown>) || {};
    Object.assign(sess.config, body);
    sess.logEvent("CONFIG_UPDATE", `Config updated (${sess.config.risk_profile})`);
    await sess.saveToDb();
    return { ok: true, config: sess.config, state: sess.getState() };
  });

  app.post("/api/paper/start", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    sess.status = "RUNNING";
    sess.logEvent("ENGINE_START", `AI Auto Paper Trading started for ${sess.userName}.`);
    const state = await sess.tick();
    return { ok: true, state };
  });

  app.post("/api/paper/session/control", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const action = String((request.body as Record<string, unknown>)?.action || "").toUpperCase();
    if (action === "PAUSE") sess.status = "PAUSED";
    else if (action === "RESUME" || action === "START") sess.status = "RUNNING";
    else if (action === "STOP") sess.status = "IDLE";
    else if (action === "RESET") {
      sess.positions = [];
      sess.closedTrades = [];
      sess.availableBalance = sess.initialCapital;
      sess.realizedPnl = 0;
      sess.status = "IDLE";
    }
    sess.logEvent("ENGINE_CONTROL", `Session status set to ${sess.status}`);
    await sess.saveToDb();
    return { ok: true, state: sess.getState() };
  });

  app.route({
    method: ["GET", "POST"],
    url: "/api/paper/session/scan",
    handler: async (request, reply) => {
      const user = await authenticateRequest(request, reply);
      if (!user) return;
      const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
      const force = Boolean((request.body as Record<string, unknown>)?.force);
      const signals = await sess.scanAndEvaluateSetups(force);
      return {
        ok: true,
        count: signals.length,
        scanned_signals: signals,
        no_trade_decisions: sess.noTradeDecisions,
      };
    },
  });

  app.post("/api/paper/order/execute", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const body = (request.body as Record<string, unknown>) || {};
    const { position, error } = await sess.executeTrade(body, true);
    if (error) return reply.code(400).send({ ok: false, error });
    return { ok: true, position, state: sess.getState() };
  });

  app.post("/api/paper/position/close", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);
    const tradeId = String((request.body as Record<string, unknown>)?.trade_id || "");
    const closed = await sess.closePosition(tradeId, "MANUAL_EXIT");
    if (!closed) return reply.code(404).send({ ok: false, error: "Position not found" });
    return { ok: true, closed_trade: closed, state: sess.getState() };
  });

  // Real-time SSE stream
  app.get("/api/paper/stream", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const sess = paperManager.getSession(user.trading_profile_name, user.user_id);

    reply.raw.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
    });

    const sendTick = (state: unknown) => {
      reply.raw.write(`event: tick\ndata: ${JSON.stringify(state)}\n\n`);
    };
    sendTick(sess.getState());

    const evtName = `tick:${sess.userName}`;
    sessionStreamHub.on(evtName, sendTick);
    const hb = setInterval(() => {
      reply.raw.write(`: heartbeat ${Date.now()}\n\n`);
    }, 15000);

    request.raw.on("close", () => {
      clearInterval(hb);
      sessionStreamHub.off(evtName, sendTick);
    });
  });
}
