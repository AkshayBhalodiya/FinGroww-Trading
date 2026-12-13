"""
FinGroww Trading Intelligence — Intrabar Footprint & Order-Flow Engine.
=====================================================================
Computes per-candle Volume-at-Price (Bid vs Ask proxy from 1m sub-candles),
Candle Delta, Cumulative Volume Delta (CVD), Point of Control (POC),
Stacked Imbalances (3x+), Absorption, and Delta Divergence.
"""

import threading
import time
from typing import Any, Dict, List, Optional


_NICE_STEPS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 2.5, 5.0, 10.0, 20.0, 25.0, 50.0, 100.0)


def _choose_price_step(candles_15m: List[Dict[str, Any]], tick_step: Optional[float] = None) -> float:
    if tick_step and tick_step > 0:
        return float(tick_step)
    ranges = [
        max(0.0, float(c["h"]) - float(c["l"]))
        for c in candles_15m[-15:]
        if float(c.get("h", 0)) > float(c.get("l", 0))
    ]
    avg_range = (sum(ranges) / len(ranges)) if ranges else 1.0
    raw = max(0.05, avg_range / 7.0)
    for step in _NICE_STEPS:
        if step >= raw:
            return step
    return round(raw, 2)


def _snap_price(price: float, step: float) -> float:
    return round(round(price / step) * step, 4)


def _split_subcandle_bid_ask(sub: Dict[str, Any]) -> tuple[float, float]:
    """Splits a 1m sub-candle's volume into estimated Ask (Buy) and Bid (Sell) volume."""
    vol = max(0.0, float(sub.get("v") or 0.0))
    if vol <= 0:
        return 0.0, 0.0
    o = float(sub["o"])
    h = float(sub["h"])
    l = float(sub["l"])
    c = float(sub["c"])
    rng = h - l
    if rng <= 1e-9:
        if c > o:
            return vol * 0.65, vol * 0.35
        if c < o:
            return vol * 0.35, vol * 0.65
        return vol * 0.5, vol * 0.5

    close_pos = max(0.0, min(1.0, (c - l) / rng))
    body_bias = 0.15 if c > o else (-0.15 if c < o else 0.0)
    ask_ratio = max(0.10, min(0.90, 0.25 + 0.50 * close_pos + body_bias))
    ask_vol = vol * ask_ratio
    bid_vol = vol - ask_vol
    return ask_vol, bid_vol


def _count_stacked_imbalances(levels: List[Dict[str, Any]], direction: str) -> int:
    """Counts maximum consecutive price levels with 3x+ imbalance in the given direction."""
    best = 0
    cur = 0
    target = "BUY" if direction == "BUY" else "SELL"
    for lv in levels:
        if lv.get("imbalance") == target:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def build_footprint_bars(
    candles_15m: List[Dict[str, Any]],
    candles_1m: Optional[List[Dict[str, Any]]] = None,
    tick_step: Optional[float] = None,
    max_bars: int = 15,
) -> List[Dict[str, Any]]:
    """Builds 15m Footprint bars using 1m sub-candles when available (or 15m fallback)."""
    if not candles_15m:
        return []

    bars_15m = [dict(c) for c in candles_15m[-max_bars:]]
    step = _choose_price_step(bars_15m, tick_step=tick_step)
    sub_list = sorted(candles_1m or [], key=lambda x: int(x.get("t") or 0))

    # Map 1m sub-candles into 15m buckets (900_000 ms = 15 mins)
    bucket_ms = 900_000
    sub_by_bucket: Dict[int, List[Dict[str, Any]]] = {}
    for s in sub_list:
        ts = int(s.get("t") or 0)
        b_ts = (ts // bucket_ms) * bucket_ms
        sub_by_bucket.setdefault(b_ts, []).append(s)

    footprint_bars: List[Dict[str, Any]] = []
    cvd = 0.0

    for bar in bars_15m:
        b_ts = int(bar.get("t") or 0)
        b_key = (b_ts // bucket_ms) * bucket_ms
        subs = sub_by_bucket.get(b_key)
        if not subs:
            # Fallback: synthesize 1 sub-candle from the 15m bar itself
            subs = [bar]

        level_map: Dict[float, Dict[str, float]] = {}
        total_ask = 0.0
        total_bid = 0.0

        for sub in subs:
            ask_v, bid_v = _split_subcandle_bid_ask(sub)
            total_ask += ask_v
            total_bid += bid_v

            lo = _snap_price(float(sub["l"]), step)
            hi = _snap_price(float(sub["h"]), step)
            n_levels = max(1, int(round((hi - lo) / step)) + 1)
            n_levels = min(n_levels, 40)
            per_ask = ask_v / n_levels
            per_bid = bid_v / n_levels
            for i in range(n_levels):
                lvl_p = round(lo + i * step, 4)
                cell = level_map.setdefault(lvl_p, {"bid": 0.0, "ask": 0.0})
                cell["bid"] += per_bid
                cell["ask"] += per_ask

        sorted_prices = sorted(level_map.keys())
        levels: List[Dict[str, Any]] = []
        poc_price = float(bar["c"])
        poc_vol = -1.0

        for p in sorted_prices:
            b_vol = round(level_map[p]["bid"], 1)
            a_vol = round(level_map[p]["ask"], 1)
            tot = b_vol + a_vol
            if tot > poc_vol:
                poc_vol = tot
                poc_price = p
            imb = None
            if a_vol > 0 and a_vol >= 3.0 * max(b_vol, 1.0):
                imb = "BUY"
            elif b_vol > 0 and b_vol >= 3.0 * max(a_vol, 1.0):
                imb = "SELL"
            levels.append({
                "price": p,
                "bid_vol": b_vol,
                "ask_vol": a_vol,
                "total_vol": round(tot, 1),
                "delta": round(a_vol - b_vol, 1),
                "imbalance": imb,
                "is_poc": False,
            })

        for lv in levels:
            if lv["price"] == poc_price:
                lv["is_poc"] = True
                break

        delta = round(total_ask - total_bid, 1)
        total_vol = round(total_ask + total_bid, 1)
        delta_pct = round((delta / total_vol) * 100.0, 2) if total_vol > 0 else 0.0
        cvd = round(cvd + delta, 1)

        stacked_buy = _count_stacked_imbalances(levels, "BUY")
        stacked_sell = _count_stacked_imbalances(levels, "SELL")

        footprint_bars.append({
            "t": b_ts,
            "o": float(bar["o"]),
            "h": float(bar["h"]),
            "l": float(bar["l"]),
            "c": float(bar["c"]),
            "v": float(bar.get("v") or total_vol),
            "ask_vol": round(total_ask, 1),
            "bid_vol": round(total_bid, 1),
            "delta": delta,
            "delta_pct": delta_pct,
            "cvd": cvd,
            "poc": poc_price,
            "step": step,
            "stacked_buy": stacked_buy,
            "stacked_sell": stacked_sell,
            "levels": levels,
        })

    return footprint_bars


class TickFootprintBuffer:
    """
    Phase 2 Real-Time Tick-Level Bid/Ask Footprint Collector.
    Ingests live ticks from broker WebSockets (KiteTicker, SmartStream, Dhan, Upstox)
    or live quote polling and classifies aggressor side via Lee-Ready Quote/Tick Rule.
    """

    def __init__(self, max_buckets_per_symbol: int = 20):
        self._lock = threading.RLock()
        self._max_buckets = max_buckets_per_symbol
        self._buckets: Dict[str, Dict[int, Dict[str, Any]]] = {}
        self._last_ltp: Dict[str, float] = {}

    def record_tick(
        self,
        symbol: str,
        ltp: float,
        qty: float = 1.0,
        best_bid: Optional[float] = None,
        best_ask: Optional[float] = None,
        ts_ms: Optional[int] = None,
    ) -> None:
        sym = str(symbol or "").upper().strip()
        price = float(ltp or 0.0)
        vol = max(0.0, float(qty or 0.0))
        if not sym or price <= 0 or vol <= 0:
            return

        now_ms = int(ts_ms) if ts_ms else int(time.time() * 1000)
        b_ts = (now_ms // 900_000) * 900_000

        with self._lock:
            prev_ltp = self._last_ltp.get(sym, price)
            self._last_ltp[sym] = price

            bid = float(best_bid or 0.0)
            ask = float(best_ask or 0.0)
            if ask > 0 and price >= ask:
                is_buy_aggressor = True
            elif bid > 0 and price <= bid:
                is_buy_aggressor = False
            elif bid > 0 and ask > bid:
                is_buy_aggressor = price >= ((bid + ask) / 2.0)
            else:
                is_buy_aggressor = price >= prev_ltp

            sym_map = self._buckets.setdefault(sym, {})
            bucket = sym_map.get(b_ts)
            if bucket is None:
                step = _choose_price_step([{"h": price * 1.005, "l": price * 0.995}])
                bucket = {
                    "t": b_ts,
                    "o": price,
                    "h": price,
                    "l": price,
                    "c": price,
                    "v": 0.0,
                    "ask_vol": 0.0,
                    "bid_vol": 0.0,
                    "step": step,
                    "tick_count": 0,
                    "levels": {},
                }
                sym_map[b_ts] = bucket
                if len(sym_map) > self._max_buckets:
                    oldest_key = min(sym_map.keys())
                    sym_map.pop(oldest_key, None)

            bucket["h"] = max(bucket["h"], price)
            bucket["l"] = min(bucket["l"], price)
            bucket["c"] = price
            bucket["v"] += vol
            bucket["tick_count"] += 1

            lvl_p = _snap_price(price, bucket["step"])
            cell = bucket["levels"].setdefault(lvl_p, {"bid": 0.0, "ask": 0.0})
            if is_buy_aggressor:
                bucket["ask_vol"] += vol
                cell["ask"] += vol
            else:
                bucket["bid_vol"] += vol
                cell["bid"] += vol

    def get_tick_bars(self, symbol: str, max_bars: int = 12) -> List[Dict[str, Any]]:
        sym = str(symbol or "").upper().strip()
        if not sym:
            return []
        with self._lock:
            sym_map = self._buckets.get(sym)
            if not sym_map:
                return []
            ordered_keys = sorted(sym_map.keys())[-max_bars:]
            out: List[Dict[str, Any]] = []
            cvd = 0.0
            for k in ordered_keys:
                b = sym_map[k]
                levels: List[Dict[str, Any]] = []
                poc_price = b["c"]
                poc_vol = -1.0
                for p in sorted(b["levels"].keys()):
                    b_vol = round(b["levels"][p]["bid"], 1)
                    a_vol = round(b["levels"][p]["ask"], 1)
                    tot = b_vol + a_vol
                    if tot > poc_vol:
                        poc_vol = tot
                        poc_price = p
                    imb = None
                    if a_vol > 0 and a_vol >= 3.0 * max(b_vol, 1.0):
                        imb = "BUY"
                    elif b_vol > 0 and b_vol >= 3.0 * max(a_vol, 1.0):
                        imb = "SELL"
                    levels.append({
                        "price": p,
                        "bid_vol": b_vol,
                        "ask_vol": a_vol,
                        "total_vol": round(tot, 1),
                        "delta": round(a_vol - b_vol, 1),
                        "imbalance": imb,
                        "is_poc": False,
                    })
                for lv in levels:
                    if lv["price"] == poc_price:
                        lv["is_poc"] = True
                        break

                delta = round(b["ask_vol"] - b["bid_vol"], 1)
                total_vol = round(b["ask_vol"] + b["bid_vol"], 1)
                delta_pct = round((delta / total_vol) * 100.0, 2) if total_vol > 0 else 0.0
                cvd = round(cvd + delta, 1)
                out.append({
                    "t": b["t"],
                    "o": b["o"],
                    "h": b["h"],
                    "l": b["l"],
                    "c": b["c"],
                    "v": round(b["v"], 1),
                    "ask_vol": round(b["ask_vol"], 1),
                    "bid_vol": round(b["bid_vol"], 1),
                    "delta": delta,
                    "delta_pct": delta_pct,
                    "cvd": cvd,
                    "poc": poc_price,
                    "step": b["step"],
                    "stacked_buy": _count_stacked_imbalances(levels, "BUY"),
                    "stacked_sell": _count_stacked_imbalances(levels, "SELL"),
                    "levels": levels,
                    "tick_count": b["tick_count"],
                    "is_live_tick": True,
                })
            return out


tick_footprint_buffer = TickFootprintBuffer()


def evaluate_footprint_signal(
    candles_15m: List[Dict[str, Any]],
    candles_1m: Optional[List[Dict[str, Any]]] = None,
    intended_side: str = "BUY",
    tick_step: Optional[float] = None,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluates order-flow footprint confluence for a trade setup.
    Automatically upgrades bars with true live Bid/Ask tick data from TickFootprintBuffer
    when available, falling back seamlessly to 1m sub-candle proxy bars.
    """
    bars = build_footprint_bars(candles_15m, candles_1m=candles_1m, tick_step=tick_step, max_bars=12)
    fp_source = "1M_SUBCANDLE_PROXY"
    if symbol:
        tick_bars = tick_footprint_buffer.get_tick_bars(symbol, max_bars=12)
        if tick_bars:
            if not bars:
                bars = tick_bars
            else:
                tick_by_ts = {b["t"]: b for b in tick_bars}
                merged = []
                running_cvd = 0.0
                for b in bars:
                    tb = tick_by_ts.get(b["t"])
                    if tb and tb.get("tick_count", 0) >= 3:
                        nb = dict(tb)
                    else:
                        nb = dict(b)
                    running_cvd = round(running_cvd + float(nb["delta"]), 1)
                    nb["cvd"] = running_cvd
                    merged.append(nb)
                # Append any newer live tick bucket not yet in 15m candles
                existing_ts = {b["t"] for b in merged}
                for tb in tick_bars:
                    if tb["t"] not in existing_ts and tb.get("tick_count", 0) >= 3:
                        nb = dict(tb)
                        running_cvd = round(running_cvd + float(nb["delta"]), 1)
                        nb["cvd"] = running_cvd
                        merged.append(nb)
                bars = merged[-12:]
            if any(b.get("is_live_tick") for b in bars):
                fp_source = "LIVE_TICK_BID_ASK"
    if not bars:
        return {
            "available": False,
            "source": fp_source,
            "score_adjustment": 0,
            "veto": False,
            "bias": "NEUTRAL",
            "signal_label": "No Footprint Data",
            "bars": [],
        }

    latest = bars[-1]
    prev = bars[-2] if len(bars) >= 2 else latest
    side = str(intended_side or "BUY").upper()

    # CVD trend over last 3 bars
    cvd_start = bars[-3]["cvd"] if len(bars) >= 3 else prev["cvd"]
    cvd_diff = latest["cvd"] - cvd_start
    cvd_trend = "RISING" if cvd_diff > 0 else ("FALLING" if cvd_diff < 0 else "FLAT")

    # POC migration
    poc_shift = "UP" if latest["poc"] > prev["poc"] else ("DOWN" if latest["poc"] < prev["poc"] else "FLAT")

    # Absorption detection on latest candle
    vols = [b["v"] for b in bars[:-1] if b["v"] > 0]
    avg_vol = (sum(vols) / len(vols)) if vols else latest["v"]
    rng = max(1e-6, latest["h"] - latest["l"])
    body = abs(latest["c"] - latest["o"])
    lower_wick = min(latest["o"], latest["c"]) - latest["l"]
    upper_wick = latest["h"] - max(latest["o"], latest["c"])

    absorption = None
    if avg_vol > 0 and latest["v"] >= avg_vol * 1.15 and body <= rng * 0.40:
        if lower_wick >= rng * 0.40 and latest["delta"] >= 0:
            absorption = "BULLISH_ABSORPTION"
        elif upper_wick >= rng * 0.40 and latest["delta"] <= 0:
            absorption = "BEARISH_ABSORPTION"

    # Delta divergence detection
    divergence = None
    if latest["c"] >= prev["h"] and latest["delta_pct"] <= -10.0:
        divergence = "BEARISH_DIVERGENCE"
    elif latest["c"] <= prev["l"] and latest["delta_pct"] >= 10.0:
        divergence = "BULLISH_DIVERGENCE"

    # Confluence scoring (-20 to +15)
    adj = 0
    veto = False
    reasons: List[str] = []

    if side == "BUY":
        if latest["delta"] > 0 and latest["delta_pct"] >= 5.0:
            adj += 5
            reasons.append(f"Delta +{latest['delta_pct']:.1f}%")
        elif latest["delta"] < 0 and latest["delta_pct"] <= -10.0:
            adj -= 10
            reasons.append(f"Neg Delta {latest['delta_pct']:.1f}%")

        if cvd_trend == "RISING":
            adj += 4
        elif cvd_trend == "FALLING":
            adj -= 5

        if latest["stacked_buy"] >= 3:
            adj += 5
            reasons.append(f"{latest['stacked_buy']}x Buy Imbalance")
        if poc_shift == "UP":
            adj += 3
        if absorption == "BULLISH_ABSORPTION":
            adj += 5
            reasons.append("Bullish Absorption")
        if divergence == "BEARISH_DIVERGENCE":
            adj -= 15
            reasons.append("Bearish Delta Divergence")
            if cvd_trend == "FALLING" and latest["delta_pct"] <= -15.0:
                veto = True
    else:
        if latest["delta"] < 0 and latest["delta_pct"] <= -5.0:
            adj += 5
            reasons.append(f"Delta {latest['delta_pct']:.1f}%")
        elif latest["delta"] > 0 and latest["delta_pct"] >= 10.0:
            adj -= 10
            reasons.append(f"Pos Delta +{latest['delta_pct']:.1f}%")

        if cvd_trend == "FALLING":
            adj += 4
        elif cvd_trend == "RISING":
            adj -= 5

        if latest["stacked_sell"] >= 3:
            adj += 5
            reasons.append(f"{latest['stacked_sell']}x Sell Imbalance")
        if poc_shift == "DOWN":
            adj += 3
        if absorption == "BEARISH_ABSORPTION":
            adj += 5
            reasons.append("Bearish Absorption")
        if divergence == "BULLISH_DIVERGENCE":
            adj -= 15
            reasons.append("Bullish Delta Divergence")
            if cvd_trend == "RISING" and latest["delta_pct"] >= 15.0:
                veto = True

    adj = max(-20, min(15, adj))
    bias = "BULLISH" if (latest["delta"] > 0 and cvd_trend == "RISING") else (
        "BEARISH" if (latest["delta"] < 0 and cvd_trend == "FALLING") else "NEUTRAL"
    )
    if not reasons:
        reasons.append(f"Delta {latest['delta_pct']:+.1f}% | POC ₹{latest['poc']}")

    return {
        "available": True,
        "source": fp_source,
        "delta": latest["delta"],
        "delta_pct": latest["delta_pct"],
        "cvd": latest["cvd"],
        "cvd_trend": cvd_trend,
        "poc": latest["poc"],
        "poc_shift": poc_shift,
        "stacked_buy_imbalances": latest["stacked_buy"],
        "stacked_sell_imbalances": latest["stacked_sell"],
        "absorption": absorption,
        "divergence": divergence,
        "score_adjustment": adj,
        "veto": veto,
        "bias": bias,
        "signal_label": " | ".join(reasons[:3]),
        "bars": bars,
    }
