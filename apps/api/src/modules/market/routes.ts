import type { FastifyInstance } from "fastify";
import {
  calcAtr,
  calcEma,
  calcRsi,
  calcSessionVwap,
  getIstString,
  getNseMarketStatus,
} from "@fingroww/shared";
import { authenticateRequest } from "../../middleware/authGuard.js";
import {
  getMarketTickerItems,
  resolveChart,
  resolveQuote,
  searchUniverseSymbols,
} from "./service.js";

export async function registerMarketRoutes(app: FastifyInstance): Promise<void> {
  app.get("/api/health", async () => ({
    ok: true,
    service: "FinGroww-Trading-Node",
    status: "healthy",
    version: "2.0.0",
    ist_time: getIstString(),
    timestamp: Date.now() / 1000,
  }));

  app.get("/api/market-status", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    return { ok: true, ...getNseMarketStatus() };
  });

  app.get("/api/market/ticker", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const items = await getMarketTickerItems();
    return { ok: true, count: items.length, data: items, rows: items };
  });

  app.get("/api/quote", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const sym = String((request.query as Record<string, string>).symbol || "NIFTY 50");
    const quote = await resolveQuote(sym);
    if (!quote) return reply.code(404).send({ ok: false, error: `Quote unavailable for ${sym}` });
    return { ok: true, ...quote };
  });

  app.get("/api/chart", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const q = request.query as Record<string, string>;
    const sym = q.symbol || "RELIANCE";
    const interval = q.interval || "15m";
    const range = q.range || "5d";
    const candles = await resolveChart(sym, interval, range);
    return { ok: true, symbol: sym, interval, candles };
  });

  app.get("/api/live", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const q = request.query as Record<string, string>;
    const sym = q.symbol || "RELIANCE";
    const interval = q.interval || "15m";
    const [quote, candles] = await Promise.all([
      resolveQuote(sym),
      resolveChart(sym, interval, "5d"),
    ]);
    return { ok: true, symbol: sym, interval, quote, candles };
  });

  app.get("/api/symbols", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const q = String((request.query as Record<string, string>).q || "");
    return { ok: true, items: searchUniverseSymbols(q) };
  });

  app.get("/api/skills/suite", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const sym = String((request.query as Record<string, string>).symbol || "RELIANCE");
    const candles = await resolveChart(sym, "15m", "5d");
    const closes = candles.map((c) => c.c);
    const ema9 = calcEma(closes, 9).slice(-1)[0] ?? null;
    const ema21 = calcEma(closes, 21).slice(-1)[0] ?? null;
    const ema50 = calcEma(closes, Math.min(50, closes.length)).slice(-1)[0] ?? null;
    const rsi14 = calcRsi(closes, 14);
    const atr14 = calcAtr(candles, 14);
    const vwap = calcSessionVwap(candles.slice(-26));
    const lastPrice = closes.slice(-1)[0] ?? 0;

    return {
      ok: true,
      symbol: sym,
      lastPrice,
      indicators: { ema9, ema21, ema50, rsi14, atr14, vwap },
      bias: ema9 && ema21 ? (ema9 > ema21 ? "BULLISH" : "BEARISH") : "NEUTRAL",
    };
  });

  app.get("/api/skills/institutional", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const ticker = await getMarketTickerItems();
    const nifty = ticker.find((t) => t.symbol === "NIFTY 50");
    const pct = Number(nifty?.pChange ?? 0);
    return {
      ok: true,
      outlook: pct >= 0.3 ? "BULLISH_ACCUMULATION" : pct <= -0.3 ? "BEARISH_DISTRIBUTION" : "NEUTRAL_RANGE",
      nifty_pchange: pct,
      timestamp: getIstString(),
    };
  });

  app.get("/api/option-chain", async (request, reply) => {
    if (!(await authenticateRequest(request, reply))) return;
    const sym = String((request.query as Record<string, string>).symbol || "NIFTY 50");
    const q = await resolveQuote(sym);
    const spot = q?.lastPrice || 25000;
    const step = sym.includes("NIFTY") && !sym.includes("BANK") ? 50 : 100;
    const atm = Math.round(spot / step) * step;
    const rows = [];
    for (let i = -5; i <= 5; i++) {
      const strike = atm + i * step;
      const dist = Math.abs(strike - spot);
      const ceLtp = Number(Math.max(5, (spot > strike ? spot - strike : 0) + Math.max(15, 140 - dist * 0.35)).toFixed(2));
      const peLtp = Number(Math.max(5, (strike > spot ? strike - spot : 0) + Math.max(15, 140 - dist * 0.35)).toFixed(2));
      rows.push({
        strike,
        ce: { ltp: ceLtp, oi: 125000 + (5 - Math.abs(i)) * 22000 },
        pe: { ltp: peLtp, oi: 130000 + (5 - Math.abs(i)) * 20000 },
      });
    }
    return { ok: true, symbol: sym, spot, atm, pcr: 1.04, rows };
  });
}
