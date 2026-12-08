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

  // Causal MTF Backtest Endpoint
  app.post("/api/paper/backtest", async (request, reply) => {
    const user = await authenticateRequest(request, reply);
    if (!user) return;
    const body = (request.body as Record<string, unknown>) || {};
    const symbol = String(body.symbol || "NIFTY 50");
    const riskProfile = String(body.risk_profile || "MODERATE").toUpperCase();
    const initialCapital = Number(body.initial_capital || 100000);

    const { resolveChart } = await import("../market/service.js");
    const { evaluateMtfSetup, PaperTradeCostModel } = await import("@fingroww/shared");
    const candles = await resolveChart(symbol, "15m", "1mo");

    let equity = initialCapital;
    let peak = equity;
    let maxDdPct = 0;
    const trades: Record<string, unknown>[] = [];
    const seen = new Set<string>();
    let openPos: { side: "BUY" | "SELL"; entry: number; sl: number; tp: number; qty: number; sigId: string } | null = null;
    const riskPct = riskProfile === "CONSERVATIVE" ? 0.005 : riskProfile === "AGGRESSIVE" ? 0.02 : 0.01;

    for (let i = 25; i < candles.length; i++) {
      const bar = candles[i];
      if (openPos) {
        let exitP: number | null = null;
        let reason = "";
        if (openPos.side === "BUY") {
          if (bar.l <= openPos.sl) { exitP = openPos.sl; reason = "STOP_LOSS_HIT"; }
          else if (bar.h >= openPos.tp) { exitP = openPos.tp; reason = "TARGET_HIT"; }
        } else {
          if (bar.h >= openPos.sl) { exitP = openPos.sl; reason = "STOP_LOSS_HIT"; }
          else if (bar.l <= openPos.tp) { exitP = openPos.tp; reason = "TARGET_HIT"; }
        }
        if (exitP !== null) {
          const execExit = PaperTradeCostModel.applySlippage(exitP, openPos.side === "BUY" ? "SELL" : "BUY", "EQUITY");
          const gross = (openPos.side === "BUY" ? execExit - openPos.entry : openPos.entry - execExit) * openPos.qty;
          const chg = PaperTradeCostModel.calculateCharges("EQUITY", openPos.side === "BUY" ? "SELL" : "BUY", execExit, openPos.qty).total * 2;
          const net = Number((gross - chg).toFixed(2));
          equity = Number((equity + net).toFixed(2));
          peak = Math.max(peak, equity);
          maxDdPct = Math.max(maxDdPct, peak > 0 ? Number((((peak - equity) / peak) * 100).toFixed(2)) : 0);
          trades.push({ signal_id: openPos.sigId, side: openPos.side, entry: openPos.entry, exit: execExit, net_pnl: net, is_win: net > 0, reason });
          openPos = null;
          continue;
        }
      }
      if (!openPos) {
        const res = evaluateMtfSetup({
          symbol,
          livePrice: bar.c,
          candles15m: candles.slice(0, i + 1),
          nowTsSec: bar.t + 901,
        });
        if ((res.decision === "BUY" || res.decision === "SELL") && res.signal_id && !seen.has(res.signal_id) && res.sl_targets) {
          seen.add(res.signal_id);
          const execEntry = PaperTradeCostModel.applySlippage(bar.c, res.decision, "EQUITY");
          const qty = Math.max(1, Math.min(Math.floor(equity / Math.max(execEntry, 1)), Math.floor((equity * riskPct) / Math.max(0.05, res.sl_targets.risk_distance))));
          openPos = { side: res.decision, entry: execEntry, sl: res.sl_targets.stop_loss, tp: res.sl_targets.t2, qty, sigId: res.signal_id };
        }
      }
    }

    const wins = trades.filter((t) => t.is_win);
    return {
      ok: true,
      symbol,
      risk_profile: riskProfile,
      candles_analyzed: candles.length,
      initial_capital: initialCapital,
      final_equity: equity,
      net_pnl: Number((equity - initialCapital).toFixed(2)),
      total_trades: trades.length,
      winning_trades: wins.length,
      win_rate: trades.length ? Number(((wins.length / trades.length) * 100).toFixed(2)) : 0,
      max_drawdown_pct: maxDdPct,
      trades: trades.slice(-25),
    };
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
