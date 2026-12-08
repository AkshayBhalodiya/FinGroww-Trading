import assert from "node:assert/strict";
import test from "node:test";
import { PaperTradeCostModel, evaluateMtfSetup, type Candle } from "../index.js";

function makeTrendCandles(n: number, start: number, step: number, tfSec: number): Candle[] {
  const out: Candle[] = [];
  let p = start;
  const base = 1700000000;
  for (let i = 0; i < n; i++) {
    const s = i === n - 2 ? -step : step;
    const o = Number(p.toFixed(2));
    const c = Number((p + s).toFixed(2));
    const h = Number((Math.max(o, c) + 2).toFixed(2));
    const l = Number((Math.min(o, c) - 1.5).toFixed(2));
    out.push({ t: base + i * tfSec, o, h, l, c, v: i === n - 1 ? 90000 : 50000 });
    p = c;
  }
  return out;
}

test("PaperTradeCostModel computes slippage and Indian charges", () => {
  const exec = PaperTradeCostModel.applySlippage(1000, "BUY", "EQUITY");
  assert.equal(exec, 1000.5);
  const chg = PaperTradeCostModel.calculateCharges("EQUITY", "SELL", 1000, 100, false);
  assert.ok(chg.total > 0);
  assert.equal(chg.brokerage, 20);
  assert.equal(chg.stt, 25);
});

test("evaluateMtfSetup rejects sideways market", () => {
  const sideways: Candle[] = [];
  for (let i = 0; i < 50; i++) {
    const off = i % 2 === 0 ? 1 : -1;
    sideways.push({
      t: 1700000000 + i * 900,
      o: 1000 - off,
      h: 1001.5,
      l: 998.5,
      c: 1000 + off,
      v: 10000,
    });
  }
  const res = evaluateMtfSetup({
    symbol: "TEST",
    livePrice: 1000,
    candles15m: sideways,
    candles1h: sideways,
    candles5m: sideways,
    nowTsSec: 1700000000 + 60 * 900,
  });
  assert.equal(res.decision, "NO_TRADE");
  assert.ok(res.no_trade_reasons.length > 0);
});

test("evaluateMtfSetup scores trending 1H/15M/5M setup", () => {
  const c15 = makeTrendCandles(65, 1000, 3, 900);
  const c1h = makeTrendCandles(65, 900, 5, 3600);
  const lastT = c15[c15.length - 1].t;
  const c5m = makeTrendCandles(20, c15[c15.length - 1].c - 5, 0.3, 300);
  const res = evaluateMtfSetup({
    symbol: "RELIANCE",
    livePrice: c15[c15.length - 1].c,
    candles15m: c15,
    candles1h: c1h,
    candles5m: c5m,
    nowTsSec: lastT + 1000,
  });
  assert.ok(res.confluence_score >= 70);
});
