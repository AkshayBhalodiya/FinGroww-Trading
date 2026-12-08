import crypto from "node:crypto";
import { EventEmitter } from "node:events";
import {
  DEFAULT_PROFILE,
  LOT_SIZES,
  PaperTradeCostModel,
  UNIVERSE,
  evaluateMtfSetup,
  getIstString,
  getNseMarketStatus,
} from "@fingroww/shared";
import { dbState } from "../../db/mongo.js";
import {
  PaperProfileModel,
  PaperSessionModel,
  PaperTradeModel,
} from "../../db/models/index.js";
import { resolveChart, resolveQuote } from "../market/service.js";

export interface PaperConfig {
  initial_capital: number;
  instruments: string[];
  market_caps: string[];
  trading_style: string;
  holding_duration_mins: number;
  risk_profile: "CONSERVATIVE" | "MODERATE" | "AGGRESSIVE";
  max_risk_per_trade_pct: number;
  max_daily_drawdown_pct: number;
  max_open_positions: number;
  tsl_mode: "TIERED" | "DYNAMIC";
  tsl_trail_pct: number;
}

export interface PaperPosition {
  trade_id: string;
  signal_id?: string;
  symbol: string;
  base_symbol: string;
  instrument_type: string;
  side: "BUY" | "SELL";
  entry_price: number;
  current_price: number;
  quantity: number;
  allocated_margin: number;
  stop_loss: number;
  target_price: number;
  t1?: number;
  t2?: number;
  t3?: number;
  trailing_state: string;
  trailing_label: string;
  strategy: string;
  confluence_score: number;
  entry_charges: number;
  unrealized_pnl: number;
  pnl_pct: number;
  entry_time: string;
  entry_timestamp: number;
  target_exit_timestamp: number;
  execution_type: "AUTO" | "MANUAL";
}

class StreamHub extends EventEmitter {
  broadcast(userName: string, state: unknown) {
    this.emit(`tick:${userName}`, state);
  }
}

export const sessionStreamHub = new StreamHub();
sessionStreamHub.setMaxListeners(200);

export class PaperTradingSession {
  userName: string;
  userId: string;
  sessionId: string;
  status: "IDLE" | "RUNNING" | "PAUSED" | "STOPPED_NEW_TRADES" | "COMPLETED" = "IDLE";
  config: PaperConfig;
  initialCapital: number;
  availableBalance: number;
  allocatedMargin = 0;
  realizedPnl = 0;
  unrealizedPnl = 0;
  totalPnl = 0;
  totalCharges = 0;
  accountEquity: number;
  peakEquity: number;
  maxDrawdownInr = 0;
  maxDrawdownPct = 0;
  isCircuitBreakerTriggered = false;
  circuitBreakerReason = "";
  positions: PaperPosition[] = [];
  closedTrades: Record<string, unknown>[] = [];
  scannedSignals: Record<string, unknown>[] = [];
  noTradeDecisions: Record<string, unknown>[] = [];
  seenSignalIds = new Set<string>();
  logs: Record<string, unknown>[] = [];
  private scanInFlight = false;
  private lastScanAt = 0;

  constructor(userName: string, userId?: string) {
    this.userName = (userName || "Trader").trim();
    this.userId =
      userId ||
      "USR-" +
        crypto.createHash("sha1").update(`paper:${this.userName.toLowerCase()}`).digest("hex").slice(0, 12).toUpperCase();
    this.sessionId = `PTS-${this.userName.slice(0, 4).toUpperCase()}-${Date.now()}`;
    this.config = {
      initial_capital: 100000,
      instruments: ["EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_OPTIONS"],
      market_caps: ["LARGE_CAP", "MID_CAP", "SMALL_CAP"],
      trading_style: "HIGH_WINRATE",
      holding_duration_mins: 1440,
      risk_profile: "MODERATE",
      max_risk_per_trade_pct: 1.0,
      max_daily_drawdown_pct: 5.0,
      max_open_positions: 10,
      tsl_mode: "TIERED",
      tsl_trail_pct: 1.5,
    };
    this.initialCapital = 100000;
    this.availableBalance = 100000;
    this.accountEquity = 100000;
    this.peakEquity = 100000;
    this.logEvent("SESSION_INIT", `Paper profile [${this.userName}] initialized with ₹1,00,000.00.`);
  }

  logEvent(type: string, message: string) {
    this.logs.unshift({
      id: `LOG-${Date.now() % 1000000}`,
      timestamp: getIstString(),
      type,
      message,
    });
    if (this.logs.length > 100) this.logs.pop();
  }

  recalculateEquity() {
    let unreal = 0;
    let margin = 0;
    for (const p of this.positions) {
      const diff = p.side === "BUY" ? p.current_price - p.entry_price : p.entry_price - p.current_price;
      p.unrealized_pnl = Number((diff * p.quantity).toFixed(2));
      p.pnl_pct = p.allocated_margin > 0 ? Number(((p.unrealized_pnl / p.allocated_margin) * 100).toFixed(2)) : 0;
      unreal += p.unrealized_pnl;
      margin += p.allocated_margin;
    }
    this.unrealizedPnl = Number(unreal.toFixed(2));
    this.allocatedMargin = Number(margin.toFixed(2));
    this.totalPnl = Number((this.realizedPnl + this.unrealizedPnl).toFixed(2));
    this.accountEquity = Number((this.availableBalance + this.allocatedMargin + this.unrealizedPnl).toFixed(2));
    if (this.accountEquity > this.peakEquity) this.peakEquity = this.accountEquity;
    const ddInr = Math.max(0, this.peakEquity - this.accountEquity);
    const ddPct = this.peakEquity > 0 ? Number(((ddInr / this.peakEquity) * 100).toFixed(2)) : 0;
    if (ddInr > this.maxDrawdownInr) this.maxDrawdownInr = Number(ddInr.toFixed(2));
    if (ddPct > this.maxDrawdownPct) this.maxDrawdownPct = ddPct;
  }

  canOpenNewTrade(isManual: boolean, marketOpen: boolean): { ok: boolean; reason: string } {
    if (this.isCircuitBreakerTriggered) {
      return { ok: false, reason: `CIRCUIT_BREAKER_ACTIVE: ${this.circuitBreakerReason}` };
    }
    if (!isManual && !marketOpen) {
      return { ok: false, reason: "NSE market is closed (09:15 - 15:15 IST)." };
    }
    if (!isManual && this.status !== "RUNNING") {
      return { ok: false, reason: `Session is in ${this.status} state.` };
    }
    if (this.positions.length >= this.config.max_open_positions) {
      return { ok: false, reason: `Max concurrent positions reached (${this.positions.length}).` };
    }
    if (this.availableBalance < 3000) {
      return { ok: false, reason: "Insufficient virtual balance for required margin." };
    }
    return { ok: true, reason: "OK" };
  }

  async executeTrade(setup: Record<string, unknown>, isManual = false): Promise<{ position?: PaperPosition; error?: string }> {
    const mkt = getNseMarketStatus();
    const check = this.canOpenNewTrade(isManual, mkt.is_trading_hours);
    if (!check.ok) return { error: check.reason };

    const sigId = setup.signal_id ? String(setup.signal_id) : undefined;
    if (sigId && !isManual && this.seenSignalIds.has(sigId)) {
      return { error: `Duplicate signal ${sigId} skipped.` };
    }

    const sym = String(setup.symbol || "RELIANCE");
    const baseSym = String(setup.base_symbol || sym);
    const instType = String(setup.instrument_type || "EQUITY");
    const side = (String(setup.side || "BUY").toUpperCase() === "SELL" ? "SELL" : "BUY") as "BUY" | "SELL";
    const rawPrice = Number(setup.entry_price || 0);
    if (rawPrice <= 0) return { error: "Invalid entry price" };

    const execPrice = PaperTradeCostModel.applySlippage(rawPrice, side, instType);
    const sl = Number(setup.stop_loss || (side === "BUY" ? execPrice * 0.98 : execPrice * 1.02));
    const tp = Number(setup.target_price || (side === "BUY" ? execPrice * 1.035 : execPrice * 0.965));
    const riskUnit = Math.max(0.05, Math.abs(execPrice - sl));
    const maxRiskInr = this.accountEquity * (this.config.max_risk_per_trade_pct / 100);
    const lotSz = LOT_SIZES[baseSym.toUpperCase()] || 1;
    let qty = Math.max(1, Math.floor(maxRiskInr / riskUnit));
    if (instType.includes("OPTION") || instType.includes("FUTURE")) {
      qty = Math.max(lotSz, Math.floor(qty / lotSz) * lotSz);
    }

    const marginReq = Number((execPrice * qty * (instType.includes("FUTURE") ? 0.15 : 1)).toFixed(2));
    if (marginReq > this.availableBalance * 0.9) {
      qty = Math.max(1, Math.floor((this.availableBalance * 0.4) / execPrice));
    }
    const finalMargin = Number((execPrice * qty * (instType.includes("FUTURE") ? 0.15 : 1)).toFixed(2));
    if (finalMargin > this.availableBalance) {
      return { error: "Insufficient virtual margin" };
    }

    const costs = PaperTradeCostModel.calculateCharges(instType, side, execPrice, qty, false);
    this.availableBalance = Number((this.availableBalance - finalMargin - costs.total).toFixed(2));
    this.totalCharges = Number((this.totalCharges + costs.total).toFixed(2));

    const nowSec = Date.now() / 1000;
    const durMins = this.config.holding_duration_mins;
    const pos: PaperPosition = {
      trade_id: `PT-${Date.now()}-${crypto.randomBytes(2).toString("hex").toUpperCase()}`,
      signal_id: sigId,
      symbol: sym,
      base_symbol: baseSym,
      instrument_type: instType,
      side,
      entry_price: execPrice,
      current_price: execPrice,
      quantity: qty,
      allocated_margin: finalMargin,
      stop_loss: Number(sl.toFixed(2)),
      target_price: Number(tp.toFixed(2)),
      t1: setup.t1 ? Number(setup.t1) : undefined,
      t2: setup.t2 ? Number(setup.t2) : undefined,
      t3: setup.t3 ? Number(setup.t3) : undefined,
      trailing_state: "INITIAL",
      trailing_label: "Standard SL Active",
      strategy: String(setup.strategy || "Multi-Timeframe Confluence"),
      confluence_score: Number(setup.confluence_score || 80),
      entry_charges: costs.total,
      unrealized_pnl: 0,
      pnl_pct: 0,
      entry_time: getIstString(),
      entry_timestamp: nowSec,
      target_exit_timestamp: durMins > 0 ? nowSec + durMins * 60 : -1,
      execution_type: isManual ? "MANUAL" : "AUTO",
    };

    this.positions.push(pos);
    if (sigId) this.seenSignalIds.add(sigId);
    this.recalculateEquity();
    this.logEvent("ORDER_FILLED", `Filled ${side} ${qty} ${sym} @ ₹${execPrice.toFixed(2)} | SL ₹${pos.stop_loss} | TP ₹${pos.target_price}`);
    await this.saveToDb();
    sessionStreamHub.broadcast(this.userName, this.getState());
    return { position: pos };
  }

  async closePosition(tradeId: string, reason: string, exitPriceOverride?: number) {
    const idx = this.positions.findIndex((p) => p.trade_id === tradeId);
    if (idx === -1) return null;
    const pos = this.positions[idx];
    const exitRaw = exitPriceOverride ?? pos.current_price;
    const exitSide = pos.side === "BUY" ? "SELL" : "BUY";
    const execExit = PaperTradeCostModel.applySlippage(exitRaw, exitSide, pos.instrument_type);
    const gross = Number(
      ((pos.side === "BUY" ? execExit - pos.entry_price : pos.entry_price - execExit) * pos.quantity).toFixed(2)
    );
    const exitCosts = PaperTradeCostModel.calculateCharges(pos.instrument_type, exitSide, execExit, pos.quantity, false);
    const totalCharges = Number((pos.entry_charges + exitCosts.total).toFixed(2));
    const netPnl = Number((gross - totalCharges).toFixed(2));

    this.positions.splice(idx, 1);
    this.availableBalance = Number((this.availableBalance + pos.allocated_margin + gross - exitCosts.total).toFixed(2));
    this.realizedPnl = Number((this.realizedPnl + netPnl).toFixed(2));
    this.totalCharges = Number((this.totalCharges + exitCosts.total).toFixed(2));

    const closed = {
      ...pos,
      exit_price: execExit,
      exit_time: getIstString(),
      exit_reason: reason,
      gross_pnl: gross,
      charges: totalCharges,
      net_pnl: netPnl,
      is_win: netPnl > 0,
      closed_at: getIstString(),
    };
    this.closedTrades.unshift(closed);
    this.recalculateEquity();
    this.logEvent("POSITION_CLOSED", `Closed ${pos.symbol} (${reason}) @ ₹${execExit.toFixed(2)} | Net P&L: ₹${netPnl.toFixed(2)}`);

    if (dbState.mode === "mongodb_atlas") {
      PaperTradeModel.create({ user_name: this.userName, ...closed }).catch(() => {});
    }
    await this.saveToDb();
    sessionStreamHub.broadcast(this.userName, this.getState());
    return closed;
  }

  async scanAndEvaluateSetups(force = false) {
    if (this.scanInFlight) return this.scannedSignals;
    if (!force && Date.now() - this.lastScanAt < 15000 && this.scannedSignals.length) {
      return this.scannedSignals;
    }
    this.scanInFlight = true;
    this.lastScanAt = Date.now();
    try {
      const batch = UNIVERSE.filter((u) => this.config.market_caps.includes(u.market_cap)).slice(0, 12);
      const setups: Record<string, unknown>[] = [];
      const noTrades: Record<string, unknown>[] = [];

      await Promise.all(
        batch.map(async (item) => {
          const [q, c15, c1h, c5m] = await Promise.all([
            resolveQuote(item.symbol),
            resolveChart(item.symbol, "15m", "5d"),
            resolveChart(item.symbol, "1h", "1mo"),
            resolveChart(item.symbol, "5m", "1d"),
          ]);
          if (!q || !c15.length) return;
          const res = evaluateMtfSetup({
            symbol: item.symbol,
            livePrice: q.lastPrice,
            candles15m: c15,
            candles1h: c1h,
            candles5m: c5m,
            profile: DEFAULT_PROFILE,
          });
          if (res.decision === "BUY" || res.decision === "SELL") {
            setups.push({
              signal_id: res.signal_id,
              symbol: item.symbol,
              base_symbol: item.symbol,
              name: item.name,
              instrument_type: item.type === "INDEX" ? "INDEX_OPTIONS" : "EQUITY",
              market_cap: item.market_cap,
              side: res.decision,
              entry_price: q.lastPrice,
              stop_loss: res.sl_targets?.stop_loss,
              target_price: res.sl_targets?.t2,
              t1: res.sl_targets?.t1,
              t2: res.sl_targets?.t2,
              t3: res.sl_targets?.t3,
              reward_risk: res.sl_targets?.rr_ratio,
              confluence_score: res.confluence_score,
              confidence_score: res.confluence_score,
              confluence_classification: res.confluence_classification,
              confluence_breakdown: res.breakdown,
              market_regime: res.market_regime,
              h1_trend: res.h1_trend,
              strategy: "15m Multi-Timeframe Confluence",
              status: "VALIDATED",
              scanned_at: Date.now() / 1000,
              timestamp: getIstString(),
            });
          } else {
            noTrades.push({
              symbol: item.symbol,
              market_regime: (res as any).market_regime || "Uncertain",
              confluence_score: res.confluence_score || 0,
              reasons: res.no_trade_reasons || [],
            });
          }
        })
      );

      setups.sort((a, b) => Number(b.confluence_score ?? 0) - Number(a.confluence_score ?? 0));
      this.scannedSignals = setups;
      this.noTradeDecisions = noTrades.slice(0, 25);
      return setups;
    } finally {
      this.scanInFlight = false;
    }
  }

  async tick() {
    const mkt = getNseMarketStatus();
    const toClose: Array<{ id: string; reason: string; price: number }> = [];
    const nowSec = Date.now() / 1000;

    for (const pos of this.positions) {
      const q = await resolveQuote(pos.base_symbol);
      if (q && q.lastPrice > 0) pos.current_price = q.lastPrice;
      const cp = pos.current_price;

      if (pos.side === "BUY") {
        if (cp >= pos.target_price) toClose.push({ id: pos.trade_id, reason: "TARGET_HIT", price: cp });
        else if (cp <= pos.stop_loss) toClose.push({ id: pos.trade_id, reason: "STOP_LOSS_HIT", price: cp });
      } else {
        if (cp <= pos.target_price) toClose.push({ id: pos.trade_id, reason: "TARGET_HIT", price: cp });
        else if (cp >= pos.stop_loss) toClose.push({ id: pos.trade_id, reason: "STOP_LOSS_HIT", price: cp });
      }

      if (pos.target_exit_timestamp > 0 && nowSec >= pos.target_exit_timestamp) {
        toClose.push({ id: pos.trade_id, reason: "TIME_EXPIRED", price: cp });
      }
    }

    for (const item of toClose) {
      await this.closePosition(item.id, item.reason, item.price);
    }

    if (mkt.is_trading_hours && this.status === "RUNNING") {
      if (!this.scannedSignals.length) await this.scanAndEvaluateSetups(false);
      const openSyms = new Set(this.positions.map((p) => p.symbol));
      const candidate = this.scannedSignals.find(
        (s) => s.status === "VALIDATED" && !openSyms.has(String(s.symbol))
      );
      if (candidate) {
        await this.executeTrade(candidate, false);
      }
    }

    this.recalculateEquity();
    sessionStreamHub.broadcast(this.userName, this.getState());
    return this.getState();
  }

  async saveToDb() {
    if (dbState.mode !== "mongodb_atlas") return;
    try {
      await PaperSessionModel.updateOne(
        { user_name: this.userName },
        {
          $set: {
            user_name: this.userName,
            user_id: this.userId,
            session_id: this.sessionId,
            status: this.status,
            config: this.config,
            account: this.getAccountSummary(),
            positions: this.positions,
            closed_trades: this.closedTrades.slice(0, 100),
            updated_at: getIstString(),
          },
        },
        { upsert: true }
      );
      await PaperProfileModel.updateOne(
        { user_name: this.userName },
        {
          $set: {
            user_name: this.userName,
            user_id: this.userId,
            net_pnl: this.totalPnl,
            total_trades: this.closedTrades.length,
            updated_at: getIstString(),
          },
        },
        { upsert: true }
      );
    } catch {
      // Non-fatal persistence guard
    }
  }

  getAccountSummary() {
    return {
      initial_capital: this.initialCapital,
      available_balance: this.availableBalance,
      allocated_margin: this.allocatedMargin,
      realized_pnl: this.realizedPnl,
      unrealized_pnl: this.unrealizedPnl,
      total_pnl: this.totalPnl,
      total_charges: this.totalCharges,
      account_equity: this.accountEquity,
      overall_return_pct: this.initialCapital > 0 ? Number(((this.totalPnl / this.initialCapital) * 100).toFixed(2)) : 0,
      peak_equity: this.peakEquity,
      max_drawdown_inr: this.maxDrawdownInr,
      max_drawdown_pct: this.maxDrawdownPct,
      is_circuit_breaker_triggered: this.isCircuitBreakerTriggered,
    };
  }

  getState() {
    this.recalculateEquity();
    return {
      user_name: this.userName,
      user_id: this.userId,
      session_id: this.sessionId,
      status: this.status,
      config: this.config,
      account: this.getAccountSummary(),
      active_positions_count: this.positions.length,
      active_positions: this.positions,
      closed_trades: this.closedTrades,
      scanned_signals: this.scannedSignals,
      no_trade_decisions: this.noTradeDecisions,
      logs: this.logs.slice(0, 30),
      last_updated: getIstString(),
    };
  }
}

class MultiUserPaperManager {
  sessions = new Map<string, PaperTradingSession>();

  getSession(userName: string, userId?: string): PaperTradingSession {
    const key = (userName || "Akshay").trim();
    let sess = this.sessions.get(key);
    if (!sess) {
      sess = new PaperTradingSession(key, userId);
      this.sessions.set(key, sess);
    }
    return sess;
  }

  async tickAllRunning() {
    for (const sess of this.sessions.values()) {
      if (sess.status === "RUNNING" || sess.status === "STOPPED_NEW_TRADES") {
        await sess.tick();
      }
    }
  }
}

export const paperManager = new MultiUserPaperManager();
