"""
FinGroww 100-Point Multi-Timeframe Quantitative Scoring Engine.

Implements:
- 1H Trend Confirmation (20 pts)
- 15M Primary Structure & Momentum: EMA 9/21, VWAP, RSI, MACD (30 pts)
- Breakout, Relative Volume & Fibonacci Confluence (25 pts)
- 5M Entry Timing & Anti-Extension Confirmation (15 pts)
- Options OI & PCR Confirmation (10 pts)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from agents.schemas import ScoreBreakdown


def compute_ema(values: List[float], period: int) -> List[float]:
    """Compute Exponential Moving Average series."""
    if not values or period <= 0:
        return []
    k = 2.0 / (period + 1.0)
    ema_series = [float(values[0])]
    for price in values[1:]:
        ema_series.append(float(price) * k + ema_series[-1] * (1.0 - k))
    return ema_series


def compute_rsi(closes: List[float], period: int = 14) -> float:
    """Compute Wilder's RSI(period) on closing prices."""
    if len(closes) < period + 1:
        return 50.0
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas[:period]]
    losses = [abs(min(d, 0.0)) for d in deltas[:period]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for d in deltas[period:]:
        avg_gain = ((avg_gain * (period - 1)) + max(d, 0.0)) / period
        avg_loss = ((avg_loss * (period - 1)) + abs(min(d, 0.0))) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def compute_atr(candles: List[Dict[str, Any]], period: int = 14) -> float:
    """Compute Average True Range over OHLCV candles."""
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        prev_c = float(candles[i - 1]["c"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    window = trs[-period:] if len(trs) >= period else trs
    return round(sum(window) / max(len(window), 1), 4)


def compute_vwap(candles: List[Dict[str, Any]]) -> Optional[float]:
    """Compute volume-weighted average price over the provided candle window."""
    pv_sum = 0.0
    v_sum = 0.0
    for c in candles:
        vol = float(c.get("v") or 0.0)
        if vol <= 0:
            continue
        typical = (float(c["h"]) + float(c["l"]) + float(c["c"])) / 3.0
        pv_sum += typical * vol
        v_sum += vol
    if v_sum <= 0:
        return None
    return round(pv_sum / v_sum, 2)


def compute_macd(
    closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> Tuple[float, float, float]:
    """Return (macd_line, signal_line, histogram) for closing prices."""
    if len(closes) < slow:
        return 0.0, 0.0, 0.0
    ema_fast = compute_ema(closes, fast)
    ema_slow = compute_ema(closes, slow)
    macd_series = [f - s for f, s in zip(ema_fast, ema_slow)]
    sig_series = compute_ema(macd_series, signal)
    macd_val = round(macd_series[-1], 4)
    sig_val = round(sig_series[-1], 4)
    return macd_val, sig_val, round(macd_val - sig_val, 4)


def compute_supertrend(
    candles: List[Dict[str, Any]], period: int = 10, multiplier: float = 3.0
) -> Tuple[str, float]:
    """Return ('BULLISH'|'BEARISH', supertrend_level) using ATR bands."""
    if len(candles) < period + 2:
        last_c = float(candles[-1]["c"]) if candles else 0.0
        return "BULLISH", last_c

    atr = max(compute_atr(candles, period), 1e-4)
    in_uptrend = True
    final_upper = float(candles[0]["h"]) + multiplier * atr
    final_lower = float(candles[0]["l"]) - multiplier * atr

    for i in range(1, len(candles)):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        c = float(candles[i]["c"])
        prev_c = float(candles[i - 1]["c"])
        hl2 = (h + l) / 2.0
        basic_upper = hl2 + multiplier * atr
        basic_lower = hl2 - multiplier * atr

        final_upper = basic_upper if (basic_upper < final_upper or prev_c > final_upper) else final_upper
        final_lower = basic_lower if (basic_lower > final_lower or prev_c < final_lower) else final_lower

        if in_uptrend and c < final_lower:
            in_uptrend = False
        elif not in_uptrend and c > final_upper:
            in_uptrend = True

    return ("BULLISH", round(final_lower, 2)) if in_uptrend else ("BEARISH", round(final_upper, 2))


def compute_fibonacci_levels(candles: List[Dict[str, Any]], lookback: int = 30) -> Dict[str, float]:
    """Compute swing high/low and key retracement levels (0.382, 0.5, 0.618)."""
    window = candles[-lookback:] if len(candles) > lookback else candles
    if not window:
        return {"swing_high": 0.0, "swing_low": 0.0, "level_0_382": 0.0, "level_0_5": 0.0, "level_0_618": 0.0}
    swing_high = max(float(c["h"]) for c in window)
    swing_low = min(float(c["l"]) for c in window)
    diff = max(swing_high - swing_low, 0.0)
    return {
        "swing_high": round(swing_high, 2),
        "swing_low": round(swing_low, 2),
        "level_0_382": round(swing_high - 0.382 * diff, 2),
        "level_0_5": round(swing_high - 0.5 * diff, 2),
        "level_0_618": round(swing_high - 0.618 * diff, 2),
    }


def evaluate_100pt_mtf_setup(
    candles_1h: List[Dict[str, Any]],
    candles_15m: List[Dict[str, Any]],
    candles_5m: List[Dict[str, Any]],
    live_price: float,
    options_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate 1H + 15M + 5M + Options OI/PCR into a transparent 100-point ScoreBreakdown.
    Never fabricates scores when primary 15m data or live_price is missing/invalid.
    """
    missing: List[str] = []
    if not live_price or live_price <= 0 or not candles_15m or len(candles_15m) < 20:
        return {
            "decision": "NO_TRADE",
            "score_breakdown": ScoreBreakdown(
                total_score=0,
                missing_confirmations=["Incomplete 15m candles or invalid live_price"],
            ),
            "indicators": {},
        }

    c15_closes = [float(c["c"]) for c in candles_15m] + [float(live_price)]
    ema9 = compute_ema(c15_closes, 9)
    ema21 = compute_ema(c15_closes, 21)
    rsi14 = compute_rsi(c15_closes, 14)
    macd_line, macd_sig, macd_hist = compute_macd(c15_closes)
    st_15_dir, st_15_val = compute_supertrend(candles_15m)
    vwap_15 = compute_vwap(candles_15m[-30:])
    atr14 = compute_atr(candles_15m, 14)
    fib = compute_fibonacci_levels(candles_15m, lookback=30)

    # Determine directional bias from 15m primary structure
    bullish_15m = ema9[-1] > ema21[-1]
    direction = "BUY" if bullish_15m else "SELL"

    # 1. 1H Trend Confirmation (0-20 pts)
    trend_1h_pts = 0
    st_1h_dir = "NEUTRAL"
    if candles_1h and len(candles_1h) >= 20:
        c1h_closes = [float(c["c"]) for c in candles_1h]
        ema9_1h = compute_ema(c1h_closes, 9)
        ema21_1h = compute_ema(c1h_closes, 21)
        st_1h_dir, _ = compute_supertrend(candles_1h)
        if direction == "BUY":
            if ema9_1h[-1] > ema21_1h[-1]:
                trend_1h_pts += 12
            if st_1h_dir == "BULLISH":
                trend_1h_pts += 8
        else:
            if ema9_1h[-1] < ema21_1h[-1]:
                trend_1h_pts += 12
            if st_1h_dir == "BEARISH":
                trend_1h_pts += 8
    else:
        missing.append("1H trend candles unavailable")

    # 2. 15M Structure & Momentum (0-30 pts)
    struct_15_pts = 0
    if (direction == "BUY" and ema9[-1] > ema21[-1]) or (direction == "SELL" and ema9[-1] < ema21[-1]):
        struct_15_pts += 10
    if vwap_15 is not None:
        if (direction == "BUY" and live_price >= vwap_15) or (direction == "SELL" and live_price <= vwap_15):
            struct_15_pts += 8
        else:
            missing.append("15m VWAP alignment")
    if (direction == "BUY" and 45.0 <= rsi14 <= 72.0) or (direction == "SELL" and 28.0 <= rsi14 <= 55.0):
        struct_15_pts += 6
    else:
        missing.append("15m RSI momentum band")
    if (direction == "BUY" and macd_hist > 0) or (direction == "SELL" and macd_hist < 0):
        struct_15_pts += 6
    else:
        missing.append("15m MACD histogram alignment")

    # 3. Breakout, Volume & Fibonacci Confluence (0-25 pts)
    bvf_pts = 0
    recent_vols = [float(c.get("v") or 0.0) for c in candles_15m[-21:-1]]
    avg_vol = sum(recent_vols) / max(len(recent_vols), 1)
    latest_vol = float(candles_15m[-1].get("v") or 0.0)
    rel_vol = round(latest_vol / avg_vol, 2) if avg_vol > 0 else 1.0

    prev_high = max(float(c["h"]) for c in candles_15m[-6:-1])
    prev_low = min(float(c["l"]) for c in candles_15m[-6:-1])
    if (direction == "BUY" and live_price >= prev_high) or (direction == "SELL" and live_price <= prev_low):
        bvf_pts += 10
    elif (direction == "BUY" and st_15_dir == "BULLISH") or (direction == "SELL" and st_15_dir == "BEARISH"):
        bvf_pts += 6

    if rel_vol >= 1.1:
        bvf_pts += 8
    elif rel_vol >= 0.8:
        bvf_pts += 4
    else:
        missing.append("Relative volume >= 1.1x")

    # Fibonacci support/resistance confluence
    if direction == "BUY" and live_price >= fib["level_0_618"]:
        bvf_pts += 7
    elif direction == "SELL" and live_price <= fib["level_0_382"]:
        bvf_pts += 7

    # 4. 5M Entry Timing Confirmation (0-15 pts)
    entry_5m_pts = 0
    if candles_5m and len(candles_5m) >= 10:
        c5_closes = [float(c["c"]) for c in candles_5m] + [float(live_price)]
        ema9_5 = compute_ema(c5_closes, 9)
        ema21_5 = compute_ema(c5_closes, 21)
        last_5 = candles_5m[-1]
        if (direction == "BUY" and ema9_5[-1] > ema21_5[-1] and float(last_5["c"]) >= float(last_5["o"])) or (
            direction == "SELL" and ema9_5[-1] < ema21_5[-1] and float(last_5["c"]) <= float(last_5["o"])
        ):
            entry_5m_pts += 10
        else:
            missing.append("5m trigger candle confirmation")
        # Anti-extension check
        if atr14 <= 0 or abs(live_price - ema21[-1]) <= 2.5 * atr14:
            entry_5m_pts += 5
        else:
            missing.append("Price extended beyond 2.5x ATR")
    else:
        missing.append("5m entry candles unavailable")

    # 5. Options OI & PCR Confirmation (0-10 pts)
    opt_pts = 0
    if options_data and options_data.get("pcr") is not None:
        pcr = float(options_data["pcr"])
        if (direction == "BUY" and pcr >= 1.0) or (direction == "SELL" and pcr <= 0.95):
            opt_pts = 10
        else:
            opt_pts = 4
            missing.append("Options PCR directional alignment")
    else:
        # Neutral 5/10 for cash equities when options chain is N/A
        opt_pts = 5

    total = min(100, trend_1h_pts + struct_15_pts + bvf_pts + entry_5m_pts + opt_pts)
    decision = direction if total >= 55 else "NO_TRADE"

    sb = ScoreBreakdown(
        trend_1h=trend_1h_pts,
        structure_15m=struct_15_pts,
        breakout_volume_fib=bvf_pts,
        entry_5m=entry_5m_pts,
        options_oi_pcr=opt_pts,
        total_score=total,
        missing_confirmations=missing,
    )
    return {
        "decision": decision,
        "score_breakdown": sb,
        "indicators": {
            "ema9_15m": round(ema9[-1], 2),
            "ema21_15m": round(ema21[-1], 2),
            "rsi14_15m": rsi14,
            "macd_line": macd_line,
            "macd_signal": macd_sig,
            "macd_hist": macd_hist,
            "supertrend_15m": st_15_dir,
            "supertrend_level": st_15_val,
            "supertrend_1h": st_1h_dir,
            "vwap_15m": vwap_15,
            "atr14_15m": atr14,
            "rel_volume": rel_vol,
            "fibonacci": fib,
        },
    }
