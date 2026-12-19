/* Options radar analytics: everything here is computed from real 15-minute candles of the underlying.
 * Candle shape: { t: epoch ms, o, h, l, c, v }.
 *
 * What it produces (per direction):
 *  - checks:   RSI, VWAP, EMA 9/21, volume ratio, Supertrend(7,3), CPR  -> pass / fail / n.a. + score
 *  - leg:      the latest swing leg and its Fibonacci 0.5-0.618 golden zone
 *  - state:    WAIT / BUY / IN_PROCESS / COMPLETED / CANCELLED, replayed bar by bar with real times
 *  - backtest: how often the same rule reached its target before its stop over the candles supplied
 * The backtest is a historical replay, not a forecast. Samples below MIN_SAMPLE are reported as such.
 */
(function (root) {
  'use strict';
  var MIN_SAMPLE = 5, LOOKBACK = 40, MIN_LEG_PCT = 0.004, HORIZON = 26;
  var IST = 5.5 * 3600 * 1000;

  function dayKey(t) { return new Date(t + IST).toISOString().slice(0, 10); }
  function hhmm(t) {
    var d = new Date(t + IST), h = d.getUTCHours(), m = d.getUTCMinutes();
    return ((h % 12) || 12) + ':' + (m < 10 ? '0' : '') + m + (h >= 12 ? ' PM' : ' AM');
  }

  function ema(vals, n) {
    var k = 2 / (n + 1), out = [], prev;
    for (var i = 0; i < vals.length; i++) { prev = i === 0 ? vals[0] : vals[i] * k + prev * (1 - k); out.push(prev); }
    return out;
  }

  function rsi(closes, n) {
    n = n || 14;
    if (closes.length <= n) return null;
    var g = 0, l = 0, i, d;
    for (i = 1; i <= n; i++) { d = closes[i] - closes[i - 1]; if (d >= 0) g += d; else l -= d; }
    g /= n; l /= n;
    for (i = n + 1; i < closes.length; i++) {
      d = closes[i] - closes[i - 1];
      g = (g * (n - 1) + (d > 0 ? d : 0)) / n;
      l = (l * (n - 1) + (d < 0 ? -d : 0)) / n;
    }
    return l === 0 ? 100 : 100 - 100 / (1 + g / l);
  }

  function supertrendDir(c, period, mult) {
    period = period || 7; mult = mult || 3;
    if (c.length < period + 2) return null;
    var tr = [], i;
    for (i = 0; i < c.length; i++) {
      tr.push(i === 0 ? c[i].h - c[i].l : Math.max(c[i].h - c[i].l, Math.abs(c[i].h - c[i - 1].c), Math.abs(c[i].l - c[i - 1].c)));
    }
    var atr = [], s = 0;
    for (i = 0; i < c.length; i++) {
      if (i < period) { s += tr[i]; atr.push(i === period - 1 ? s / period : null); } else atr.push((atr[i - 1] * (period - 1) + tr[i]) / period);
    }
    var fu = null, fl = null, dir = 1;
    for (i = period - 1; i < c.length; i++) {
      var mid = (c[i].h + c[i].l) / 2, bu = mid + mult * atr[i], bl = mid - mult * atr[i];
      var pc = i > 0 ? c[i - 1].c : c[i].c;
      fu = (fu === null || bu < fu || pc > fu) ? bu : fu;
      fl = (fl === null || bl > fl || pc < fl) ? bl : fl;
      if (dir === 1 && c[i].c < fl) dir = -1; else if (dir === -1 && c[i].c > fu) dir = 1;
    }
    return dir;
  }

  function sessionOf(c, key) { return c.filter(function (b) { return dayKey(b.t) === key; }); }

  function checks(c, dir) {
    var long = dir === 'long', out = [], last = c[c.length - 1];
    var key = dayKey(last.t), day = sessionOf(c, key);
    var closes = c.map(function (b) { return b.c; });

    var r = rsi(closes, 14);
    out.push(r == null ? na('RSI (14)') : mk('RSI (14)', long ? r > 55 : r < 45, 'RSI ' + r.toFixed(1), long ? 'Bullish above 55' : 'Bearish below 45'));

    var pv = 0, vv = 0;
    day.forEach(function (b) { var tp = (b.h + b.l + b.c) / 3; pv += tp * (b.v || 0); vv += (b.v || 0); });
    if (vv > 0) { var vw = pv / vv; out.push(mk('VWAP (today)', long ? last.c > vw : last.c < vw, 'VWAP ' + vw.toFixed(2), 'Last close ' + last.c.toFixed(2) + (long ? ', needs to be above' : ', needs to be below'))); } else out.push(na('VWAP (today)'));

    var e9 = ema(closes, 9), e21 = ema(closes, 21), a = e9[e9.length - 1], b = e21[e21.length - 1];
    out.push(closes.length >= 22 ? mk('EMA 9 / 21 trend', long ? a > b : a < b, 'EMA9 ' + a.toFixed(2) + ' / EMA21 ' + b.toFixed(2), long ? 'Fast above slow' : 'Fast below slow') : na('EMA 9 / 21 trend'));

    var vols = c.slice(-21, -1).map(function (x) { return x.v || 0; }), avg = vols.length ? vols.reduce(function (p, q) { return p + q; }, 0) / vols.length : 0;
    var ref = c.length > 1 ? c[c.length - 2].v || 0 : 0; // last completed bar
    out.push(avg > 0 && ref > 0 ? mk('Volume vs 20-bar average', ref / avg >= 1.2, (ref / avg).toFixed(2) + 'x', 'Needs 1.2x or more') : na('Volume vs 20-bar average'));

    var sd = supertrendDir(c, 7, 3);
    out.push(sd == null ? na('Supertrend (7, 3)') : mk('Supertrend (7, 3)', long ? sd === 1 : sd === -1, sd === 1 ? 'Bullish' : 'Bearish', 'Computed from ATR(7) x 3'));

    var keys = []; c.forEach(function (x) { var k = dayKey(x.t); if (keys.indexOf(k) < 0) keys.push(k); });
    var pi = keys.indexOf(key) - 1;
    if (pi >= 0) {
      var pd = sessionOf(c, keys[pi]), H = Math.max.apply(null, pd.map(function (x) { return x.h; })), L = Math.min.apply(null, pd.map(function (x) { return x.l; })), C = pd[pd.length - 1].c;
      var piv = (H + L + C) / 3, bc = (H + L) / 2, tc = 2 * piv - bc, top = Math.max(tc, bc), bot = Math.min(tc, bc);
      out.push(mk('Central Pivot Range', long ? last.c > top : last.c < bot, last.c > top ? 'Above CPR' : (last.c < bot ? 'Below CPR' : 'Inside CPR'), 'CPR ' + bot.toFixed(2) + ' - ' + top.toFixed(2)));
    } else out.push(na('Central Pivot Range'));

    function mk(name, ok, val, detail) { return { name: name, status: ok ? 'PASS' : 'FAIL', val: val, detail: detail }; }
    function na(name) { return { name: name, status: 'N/A', val: 'Not enough data', detail: 'Needs more candles' }; }
    return out;
  }

  function score(list) {
    var used = list.filter(function (x) { return x.status !== 'N/A'; }), pass = used.filter(function (x) { return x.status === 'PASS'; }).length;
    return { passed: pass, total: used.length, pct: used.length ? Math.round(pass / used.length * 1000) / 10 : null };
  }

  // Latest swing leg that ends at or before index `end` (inclusive). long: low then higher high. short: high then lower low.
  function findLeg(c, dir, end) {
    var from = Math.max(0, end - LOOKBACK + 1), i, a = -1, b = -1;
    if (dir === 'long') {
      var lo = Infinity;
      for (i = from; i <= end; i++) if (c[i].l <= lo) { lo = c[i].l; a = i; }
      if (a < 0 || a >= end - 1) return null;
      var hi = -Infinity;
      for (i = a + 1; i <= end; i++) if (c[i].h >= hi) { hi = c[i].h; b = i; }
      if (b < 0 || (hi - lo) / lo < MIN_LEG_PCT) return null;
      return { dir: dir, start: a, end: b, from: lo, to: hi, range: hi - lo, zoneHi: hi - 0.5 * (hi - lo), zoneLo: hi - 0.618 * (hi - lo), stop: lo, target: hi };
    }
    var hh = -Infinity;
    for (i = from; i <= end; i++) if (c[i].h >= hh) { hh = c[i].h; a = i; }
    if (a < 0 || a >= end - 1) return null;
    var ll = Infinity;
    for (i = a + 1; i <= end; i++) if (c[i].l <= ll) { ll = c[i].l; b = i; }
    if (b < 0 || (hh - ll) / ll < MIN_LEG_PCT) return null;
    return { dir: dir, start: a, end: b, from: hh, to: ll, range: hh - ll, zoneLo: ll + 0.5 * (hh - ll), zoneHi: ll + 0.618 * (hh - ll), stop: hh, target: ll };
  }

  function isEntryBar(bar, leg) {
    if (leg.dir === 'long') return bar.l <= leg.zoneHi && bar.c >= leg.zoneLo && bar.c > bar.o;
    return bar.h >= leg.zoneLo && bar.c <= leg.zoneHi && bar.c < bar.o;
  }
  function hitStop(bar, leg) { return leg.dir === 'long' ? bar.l <= leg.stop : bar.h >= leg.stop; }
  function hitTarget(bar, leg) { return leg.dir === 'long' ? bar.h >= leg.target : bar.l <= leg.target; }

  // Resolve a trade opened at bar index i: 'win' | 'loss' | 'open'
  function resolve(c, leg, i) {
    for (var j = i + 1; j < c.length && j <= i + HORIZON; j++) {
      var s = hitStop(c[j], leg), t = hitTarget(c[j], leg);
      if (s) return { r: 'loss', at: j };      // stop first, or both in the same bar: conservative
      if (t) return { r: 'win', at: j };
    }
    return { r: 'open', at: Math.min(c.length - 1, i + HORIZON) };
  }

  // Walk the candles once. Each trade freezes the leg that existed when it was entered.
  function simulate(c, dir) {
    var trades = [], i = LOOKBACK;
    while (i < c.length) {
      var leg = findLeg(c, dir, i - 1);
      if (leg && i > leg.end && isEntryBar(c[i], leg)) {
        var entry = c[i].c, risk = Math.abs(entry - leg.stop), reward = Math.abs(leg.target - entry);
        if (risk > 0 && reward / risk >= 0.5) {
          var res = resolve(c, leg, i);
          trades.push({ i: i, entry: entry, leg: leg, res: res.r, at: res.at, risk: risk, reward: reward });
          i = res.at + 1; continue;
        }
      }
      i++;
    }
    return trades;
  }

  function backtest(c, dir) {
    var wins = 0, losses = 0, rSum = 0;
    simulate(c, dir).forEach(function (t) {
      if (t.res === 'win') { wins++; rSum += t.reward / t.risk; } else if (t.res === 'loss') { losses++; rSum -= 1; }
    });
    var n = wins + losses;
    return { n: n, wins: wins, losses: losses, rate: n >= MIN_SAMPLE ? Math.round(wins / n * 1000) / 10 : null, avgR: n ? Math.round(rSum / n * 100) / 100 : null, enough: n >= MIN_SAMPLE };
  }

  // State in the latest session: the trade entered in that session (if any), else the current leg waiting for a pullback.
  function replay(c, dir) {
    var last = c.length - 1, key = dayKey(c[last].t);
    var today = simulate(c, dir).filter(function (t) { return dayKey(c[t.i].t) === key; });
    var t = today.length ? today[today.length - 1] : null;
    if (t) {
      var res = { leg: t.leg, formed: hhmm(c[t.leg.end].t), entryAt: hhmm(c[t.i].t), entry: t.entry, exitAt: null, reason: null };
      if (t.res === 'win') { res.state = 'COMPLETED'; res.exitAt = hhmm(c[t.at].t); }
      else if (t.res === 'loss') { res.state = 'CANCELLED'; res.exitAt = hhmm(c[t.at].t); res.reason = 'Price broke the swing ' + (dir === 'long' ? 'low' : 'high') + ' (stop level) after entry'; }
      else res.state = t.i === last ? 'BUY' : 'IN_PROCESS';
      return res;
    }
    var leg = findLeg(c, dir, last);
    if (!leg) return null;
    return { leg: leg, state: 'WAIT', formed: hhmm(c[leg.end].t), entryAt: null, entry: null, exitAt: null, reason: null };
  }

  function analyze(c, dir) {
    if (!c || c.length < 30) return { ok: false, reason: 'Not enough candles' };
    var rp = replay(c, dir);
    if (!rp) return { ok: false, reason: 'No valid swing leg in the last ' + LOOKBACK + ' bars' };
    var list = checks(c, dir), bt = backtest(c, dir), last = c[c.length - 1];
    var move = rp.entry ? (dir === 'long' ? (last.c - rp.entry) : (rp.entry - last.c)) : 0;
    return { ok: true, replay: rp, checks: list, score: score(list), backtest: bt, lastClose: last.c, underlyingMovePts: move, underlyingMovePct: rp.entry ? move / rp.entry * 100 : 0, bars: c.length };
  }

  var api = { analyze: analyze, backtest: backtest, checks: checks, rsi: rsi, ema: ema, supertrendDir: supertrendDir, findLeg: findLeg, replay: replay, MIN_SAMPLE: MIN_SAMPLE };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.OptionsAnalytics = api;
})(typeof window !== 'undefined' ? window : globalThis);
