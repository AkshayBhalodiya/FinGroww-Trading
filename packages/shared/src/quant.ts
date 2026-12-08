import crypto from "node:crypto";

export interface Candle {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
}

export interface ProfileConfig {
  profile_id: string;
  name: string;
  min_confluence_score: number;
  require_1h_alignment: boolean;
  allow_neutral_1h: boolean;
  require_5m_confirmation: boolean;
  min_adx: number;
  min_rel_volume: number;
  min_rr: number;
  max_sl_pct: number;
  max_extension_atr: number;
  entry_expiry_5m_candles: number;
  allowed_regimes: string[];
}

export const DEFAULT_PROFILE: ProfileConfig = {
  profile_id: "BALANCED",
  name: "Balanced",
  min_confluence_score: 75,
  require_1h_alignment: true,
  allow_neutral_1h: true,
  require_5m_confirmation: true,
  min_adx: 18,
  min_rel_volume: 1.0,
  min_rr: 1.8,
  max_sl_pct: 3.5,
  max_extension_atr: 2.0,
  entry_expiry_5m_candles: 6,
  allowed_regimes: ["Trending", "Strong Trending", "Volatile"],
};

export function extractCompletedCandles(
  candles: Candle[],
  tfMinutes: number,
  nowTsSec?: number
): { closed: Candle[]; droppedLast: boolean } {
  const valid = (candles || []).filter(
    (c) => c && Number.isFinite(c.c) && c.c > 0 && Number.isFinite(c.t)
  );
  if (!valid.length) return { closed: [], droppedLast: false };
  const refTs = nowTsSec ?? Date.now() / 1000;
  const tfSec = Math.max(60, tfMinutes * 60);
  let lastT = Number(valid[valid.length - 1].t);
  if (lastT > 1e12) lastT /= 1000;
  if (lastT > 0 && lastT + tfSec > refTs && valid.length > 1) {
    return { closed: valid.slice(0, -1), droppedLast: true };
  }
  return { closed: valid, droppedLast: false };
}

export function calcEma(values: number[], period: number): number[] {
  if (!values.length || period <= 0) return [];
  if (values.length < period) {
    const k = 2 / (values.length + 1);
    let ema = values[0];
    const res = [ema];
    for (let i = 1; i < values.length; i++) {
      ema = values[i] * k + ema * (1 - k);
      res.push(ema);
    }
    return res;
  }
  const sma = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
  const k = 2 / (period + 1);
  let ema = sma;
  const res = [sma];
  for (let i = period; i < values.length; i++) {
    ema = values[i] * k + ema * (1 - k);
    res.push(ema);
  }
  return res;
}

export function calcRsi(closes: number[], period = 14): number | null {
  if (closes.length < period + 1) return null;
  const gains: number[] = [];
  const losses: number[] = [];
  for (let i = 1; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    gains.push(Math.max(diff, 0));
    losses.push(Math.max(-diff, 0));
  }
  let avgGain = gains.slice(0, period).reduce((a, b) => a + b, 0) / period;
  let avgLoss = losses.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < gains.length; i++) {
    avgGain = (avgGain * (period - 1) + gains[i]) / period;
    avgLoss = (avgLoss * (period - 1) + losses[i]) / period;
  }
  if (avgLoss === 0) return avgGain > 0 ? 100 : 50;
  const rs = avgGain / avgLoss;
  return Number((100 - 100 / (1 + rs)).toFixed(2));
}

export function calcAtr(candles: Candle[], period = 14): number | null {
  if (candles.length < 2) return null;
  const trs: number[] = [];
  for (let i = 1; i < candles.length; i++) {
    const h = candles[i].h;
    const l = candles[i].l;
    const pc = candles[i - 1].c;
    trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
  }
  if (!trs.length) return null;
  if (trs.length < period) return trs.reduce((a, b) => a + b, 0) / trs.length;
  let atr = trs.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < trs.length; i++) {
    atr = (atr * (period - 1) + trs[i]) / period;
  }
  return atr;
}

export function calcAdx(
  candles: Candle[],
  period = 14
): { adx: number | null; plusDi: number | null; minusDi: number | null } {
  if (candles.length < period * 2 + 1) {
    return { adx: null, plusDi: null, minusDi: null };
  }
  const trs: number[] = [];
  const plusDm: number[] = [];
  const minusDm: number[] = [];

  for (let i = 1; i < candles.length; i++) {
    const h = candles[i].h;
    const l = candles[i].l;
    const ph = candles[i - 1].h;
    const pl = candles[i - 1].l;
    const pc = candles[i - 1].c;
    trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
    const up = h - ph;
    const down = pl - l;
    plusDm.push(up > down && up > 0 ? up : 0);
    minusDm.push(down > up && down > 0 ? down : 0);
  }

  let smTr = trs.slice(0, period).reduce((a, b) => a + b, 0);
  let smPlus = plusDm.slice(0, period).reduce((a, b) => a + b, 0);
  let smMinus = minusDm.slice(0, period).reduce((a, b) => a + b, 0);

  const dxList: number[] = [];
  let lastPdi = 0;
  let lastMdi = 0;

  for (let i = period; i < trs.length; i++) {
    smTr = smTr - smTr / period + trs[i];
    smPlus = smPlus - smPlus / period + plusDm[i];
    smMinus = smMinus - smMinus / period + minusDm[i];
    const pdi = smTr > 0 ? (100 * smPlus) / smTr : 0;
    const mdi = smTr > 0 ? (100 * smMinus) / smTr : 0;
    const denom = pdi + mdi;
    dxList.push(denom > 0 ? (100 * Math.abs(pdi - mdi)) / denom : 0);
    lastPdi = pdi;
    lastMdi = mdi;
  }

  if (dxList.length < period) return { adx: null, plusDi: null, minusDi: null };
  let adxVal = dxList.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < dxList.length; i++) {
    adxVal = (adxVal * (period - 1) + dxList[i]) / period;
  }
  return {
    adx: Number(adxVal.toFixed(2)),
    plusDi: Number(lastPdi.toFixed(2)),
    minusDi: Number(lastMdi.toFixed(2)),
  };
}

export function calcSessionVwap(candles: Candle[]): number | null {
  if (!candles.length) return null;
  let pv = 0;
  let vol = 0;
  for (const c of candles) {
    if (c.v <= 0) continue;
    const tp = (c.h + c.l + c.c) / 3;
    pv += tp * c.v;
    vol += c.v;
  }
  return vol > 0 ? Number((pv / vol).toFixed(4)) : null;
}

export function classifyConfluenceScore(score: number): string {
  if (score >= 90) return "Premium Setup";
  if (score >= 80) return "High-Quality Setup";
  if (score >= 70) return "Watchlist Only";
  return "Reject Setup";
}

export function generateSignalId(
  symbol: string,
  timeframe: string,
  profile: string,
  side: string,
  candleTs: number
): string {
  const raw = `${symbol}|${timeframe}|${profile}|${side}|${Math.floor(candleTs)}`;
  return "SIG-" + crypto.createHash("sha1").update(raw).digest("hex").slice(0, 12).toUpperCase();
}

export function evaluateMtfSetup(params: {
  symbol: string;
  livePrice: number;
  candles15m: Candle[];
  candles1h?: Candle[];
  candles5m?: Candle[];
  profile?: ProfileConfig;
  nowTsSec?: number;
}) {
  const cfg = params.profile ?? DEFAULT_PROFILE;
  const { closed: c15 } = extractCompletedCandles(params.candles15m, 15, params.nowTsSec);
  const { closed: c1h } = extractCompletedCandles(params.candles1h ?? [], 60, params.nowTsSec);
  const { closed: c5m } = extractCompletedCandles(params.candles5m ?? [], 5, params.nowTsSec);

  if (c15.length < 20 || params.livePrice <= 0) {
    return {
      decision: "NO_TRADE" as const,
      status: "Rejected",
      confluence_score: 0,
      no_trade_reasons: ["Insufficient closed 15m candles or invalid live price"],
    };
  }

  const closes15 = c15.map((c) => c.c);
  const lastClose = closes15[closes15.length - 1];
  const ema20 = calcEma(closes15, 20).slice(-1)[0];
  const ema50 = calcEma(closes15, Math.min(50, closes15.length)).slice(-1)[0];
  const ema200 = closes15.length >= 60 ? calcEma(closes15, Math.min(200, closes15.length)).slice(-1)[0] : null;
  const vwap = calcSessionVwap(c15.slice(-26));
  const atr14 = calcAtr(c15, 14) ?? 0;
  const rsi14 = calcRsi(closes15, 14);
  const { adx, plusDi, minusDi } = calcAdx(c15, 14);

  const vols = c15.slice(-21, -1).map((c) => c.v);
  const avgVol = vols.length ? vols.reduce((a, b) => a + b, 0) / vols.length : 0;
  const relVol = avgVol > 0 ? Number((c15[c15.length - 1].v / avgVol).toFixed(3)) : 0;

  // 1H Trend
  let h1Classification = "Neutral";
  let h1Buy = 0;
  let h1Sell = 0;
  if (c1h.length >= 15) {
    const cl1h = c1h.map((c) => c.c);
    const p1h = cl1h[cl1h.length - 1];
    const e50 = calcEma(cl1h, Math.min(50, cl1h.length)).slice(-1)[0];
    const r1h = calcRsi(cl1h, 14);
    if (p1h > e50) h1Buy += 10;
    else if (p1h < e50) h1Sell += 10;
    if (r1h !== null) {
      if (r1h >= 55) h1Buy += 10;
      else if (r1h <= 45) h1Sell += 10;
      else {
        h1Buy += 5;
        h1Sell += 5;
      }
    }
    if (h1Buy >= 16 && h1Buy > h1Sell) h1Classification = "Strong Bullish";
    else if (h1Buy >= 10 && h1Buy > h1Sell) h1Classification = "Bullish";
    else if (h1Sell >= 16 && h1Sell > h1Buy) h1Classification = "Strong Bearish";
    else if (h1Sell >= 10 && h1Sell > h1Buy) h1Classification = "Bearish";
  }

  // Sideways & Regime detection
  const atrPct = params.livePrice > 0 ? (atr14 / params.livePrice) * 100 : 0;
  const emaSpreadPct = params.livePrice > 0 ? (Math.abs(ema20 - ema50) / params.livePrice) * 100 : 0;
  let regime = "Trending";
  const noTradeReasons: string[] = [];

  if (atrPct < 0.12) {
    regime = "Low Volatility";
    noTradeReasons.push(`ATR% (${atrPct.toFixed(2)}%) too low`);
  } else if (atrPct > 2.8) {
    regime = "Volatile";
  } else if (adx !== null && adx < cfg.min_adx && emaSpreadPct < 0.35) {
    regime = "Sideways";
    noTradeReasons.push(`Sideways market (ADX ${adx} < ${cfg.min_adx}, EMA compressed)`);
  } else if (adx !== null && adx >= 28) {
    regime = "Strong Trending";
  }

  const side: "BUY" | "SELL" =
    lastClose >= ema20 && (vwap === null || lastClose >= vwap) ? "BUY" : "SELL";

  if (cfg.require_1h_alignment && c1h.length >= 15) {
    if (side === "BUY" && h1Classification.includes("Bearish")) {
      noTradeReasons.push(`BUY blocked by 1H trend (${h1Classification})`);
    } else if (side === "SELL" && h1Classification.includes("Bullish")) {
      noTradeReasons.push(`SELL blocked by 1H trend (${h1Classification})`);
    }
  }

  if (relVol < cfg.min_rel_volume) {
    noTradeReasons.push(`Relative volume ${relVol}x below ${cfg.min_rel_volume}x`);
  }

  if (atr14 > 0 && Math.abs(params.livePrice - ema20) > cfg.max_extension_atr * atr14) {
    noTradeReasons.push(`Price extended ${(Math.abs(params.livePrice - ema20) / atr14).toFixed(2)}x ATR from EMA20`);
  }

  // Dynamic SL & T1/T2/T3
  const risk = Math.max(0.05, atr14 * 1.5 || params.livePrice * 0.005);
  const sign = side === "BUY" ? 1 : -1;
  const stopLoss = Number(Math.max(0.05, params.livePrice - sign * risk).toFixed(2));
  const t1 = Number(Math.max(0.05, params.livePrice + sign * risk * 1.25).toFixed(2));
  const t2 = Number(Math.max(0.05, params.livePrice + sign * risk * cfg.min_rr).toFixed(2));
  const t3 = Number(Math.max(0.05, params.livePrice + sign * risk * 2.8).toFixed(2));
  const slPct = (risk / params.livePrice) * 100;
  if (slPct > cfg.max_sl_pct) {
    noTradeReasons.push(`SL distance (${slPct.toFixed(2)}%) exceeds limit`);
  }

  // 0-100 Confluence Score (20+15+10+15+10+10+15+5)
  const s1h = c1h.length >= 15 ? (side === "BUY" ? h1Buy : h1Sell) : 0;
  const sEma =
    side === "BUY"
      ? lastClose > ema20 && ema20 > ema50
        ? ema200 && ema50 > ema200
          ? 15
          : 12
        : 6
      : lastClose < ema20 && ema20 < ema50
        ? ema200 && ema50 < ema200
          ? 15
          : 12
        : 6;
  const sVwap =
    vwap !== null && ((side === "BUY" && lastClose > vwap) || (side === "SELL" && lastClose < vwap))
      ? 10
      : 0;
  const sVol = relVol >= 1.5 ? 15 : relVol >= 1.2 ? 12 : relVol >= 0.95 ? 8 : 0;
  const sRsi =
    rsi14 === null
      ? 0
      : side === "BUY"
        ? rsi14 >= 52 && rsi14 <= 68
          ? 10
          : 5
        : rsi14 >= 32 && rsi14 <= 48
          ? 10
          : 5;
  const diOk =
    plusDi !== null && minusDi !== null
      ? side === "BUY"
        ? plusDi > minusDi
        : minusDi > plusDi
      : true;
  const sAdx = adx === null ? 0 : adx >= 25 && diOk ? 10 : adx >= 18 && diOk ? 7 : 3;
  const lastBar = c15[c15.length - 1];
  const sBrk =
    (side === "BUY" && lastBar.c > lastBar.o) || (side === "SELL" && lastBar.c < lastBar.o)
      ? 12
      : 4;
  const sRr = 4;

  const totalScore = Math.min(100, s1h + sEma + sVwap + sVol + sRsi + sAdx + sBrk + sRr);
  if (totalScore < cfg.min_confluence_score) {
    noTradeReasons.push(`Confluence score ${totalScore}/100 < ${cfg.min_confluence_score}`);
  }

  // 5m check
  const m5Confirmed =
    !cfg.require_5m_confirmation ||
    c5m.length < 3 ||
    (side === "BUY" ? c5m[c5m.length - 1].c > c5m[c5m.length - 1].o : c5m[c5m.length - 1].c < c5m[c5m.length - 1].o);

  if (!m5Confirmed) {
    noTradeReasons.push("Waiting for 5m confirmation candle");
  }

  const decision = noTradeReasons.length === 0 ? side : ("NO_TRADE" as const);
  const candleTs = Number(lastBar.t);

  return {
    signal_id: generateSignalId(params.symbol, "15m", cfg.profile_id, side, candleTs),
    symbol: params.symbol,
    decision,
    candidate_side: side,
    status: decision === "NO_TRADE" ? "Rejected" : "Confirmed",
    confluence_score: totalScore,
    confluence_classification: classifyConfluenceScore(totalScore),
    breakdown: {
      h1_trend: { score: s1h, max: 20 },
      ema_alignment: { score: sEma, max: 15 },
      vwap: { score: sVwap, max: 10 },
      volume: { score: sVol, max: 15 },
      rsi: { score: sRsi, max: 10 },
      adx: { score: sAdx, max: 10 },
      breakout_retest: { score: sBrk, max: 15 },
      risk_reward: { score: sRr, max: 5 },
    },
    market_regime: regime,
    h1_trend: h1Classification,
    sl_targets: {
      stop_loss: stopLoss,
      t1,
      t2,
      t3,
      risk_distance: Number(risk.toFixed(4)),
      rr_ratio: cfg.min_rr,
    },
    indicators_15m: { ema20, ema50, ema200, vwap, atr14, rsi14, adx14: adx, rel_volume: relVol },
    no_trade_reasons: noTradeReasons,
  };
}
