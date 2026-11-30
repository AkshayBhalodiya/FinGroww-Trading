"""
FinGroww Multi-Timeframe Quantitative Trading & Confluence Engine.

Implements:
- Completed-candle enforcement (no repainting / no incomplete candle triggers)
- 3-Timeframe Confirmation System (1H Direction + 15M Setup + 5M Entry Timing)
- Sideways-Market & Regime Detection Engine (ADX, EMA compression, VWAP choppiness, Volume, ATR, Structure)
- 0-100 Confluence Scoring Engine with exact factor weights & missing-confirmation audit
- Structured Breakout & Retest Logic with False Breakout Protection
- Late-Entry & Extension Rejection
- Dynamic Stop-Loss, T1/T2/T3 Targets (33%/33%/34% configurable), Breakeven & Trailing Stop Logic
- 6 Independent Trading Profiles (Conservative, Balanced, Momentum, Breakout, Options, Experimental)
- No-Trade Intelligence with explicit rejection reasons
"""

from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Trading Profiles (Section 8)
# ---------------------------------------------------------------------------

TRADING_PROFILES: Dict[str, Dict[str, Any]] = {
    "CONSERVATIVE": {
        "name": "Conservative",
        "description": "Strict 1H/15M/5M confirmation, high confluence, strong sideways filter, capital protection.",
        "min_confluence_score": 82,
        "require_1h_alignment": True,
        "allow_neutral_1h": False,
        "require_5m_confirmation": True,
        "min_adx": 22.0,
        "min_rel_volume": 1.25,
        "min_rr": 2.0,
        "max_sl_pct": 2.5,
        "max_extension_atr": 1.6,
        "entry_expiry_5m_candles": 4,
        "allowed_regimes": ["Trending", "Strong Trending"],
        "risk_per_trade_pct": 0.5,
        "max_open_positions": 3,
        "is_paper_only": False,
        "version": "v2.0.0",
    },
    "BALANCED": {
        "name": "Balanced",
        "description": "Balances trade quality and opportunity frequency across breakout and pullback setups.",
        "min_confluence_score": 68,        # Relaxed from 75 — allows more setups through
        "require_1h_alignment": True,
        "allow_neutral_1h": True,
        "require_5m_confirmation": False,  # Relaxed — 5m confirmation is optional
        "min_adx": 15.0,                   # Relaxed from 18.0 — many stocks trade at 14-17 ADX
        "min_rel_volume": 0.5,             # Relaxed from 1.0 — Yahoo Finance volume is unreliable intraday
        "min_rr": 1.5,                     # Relaxed from 1.8
        "max_sl_pct": 4.0,                 # Slightly wider
        "max_extension_atr": 2.5,
        "entry_expiry_5m_candles": 8,
        "allowed_regimes": ["Trending", "Strong Trending", "Volatile", "Uncertain"],  # Added Uncertain
        "risk_per_trade_pct": 1.0,
        "max_open_positions": 5,
        "is_paper_only": False,
        "version": "v2.1.0",
    },
    "MOMENTUM": {
        "name": "Momentum",
        "description": "Captures strong directional moves with high relative volume, RSI, and ADX.",
        "min_confluence_score": 78,
        "require_1h_alignment": True,
        "allow_neutral_1h": False,
        "require_5m_confirmation": False,
        "min_adx": 24.0,
        "min_rel_volume": 1.4,
        "min_rr": 1.8,
        "max_sl_pct": 3.5,
        "max_extension_atr": 2.2,
        "entry_expiry_5m_candles": 4,
        "allowed_regimes": ["Strong Trending", "Trending", "Volatile"],
        "risk_per_trade_pct": 1.0,
        "max_open_positions": 4,
        "is_paper_only": False,
        "version": "v2.0.0",
    },
    "BREAKOUT": {
        "name": "Breakout",
        "description": "Targets genuine S/R breakouts with completed-candle, volume, and retest confirmation.",
        "min_confluence_score": 80,
        "require_1h_alignment": True,
        "allow_neutral_1h": True,
        "require_5m_confirmation": True,
        "min_adx": 19.0,
        "min_rel_volume": 1.5,
        "min_rr": 2.0,
        "max_sl_pct": 3.0,
        "max_extension_atr": 1.8,
        "entry_expiry_5m_candles": 6,
        "allowed_regimes": ["Trending", "Strong Trending"],
        "risk_per_trade_pct": 0.75,
        "max_open_positions": 4,
        "is_paper_only": False,
        "version": "v2.0.0",
    },
    "OPTIONS": {
        "name": "Options",
        "description": "Underlying 1H/15M/5M alignment plus option liquidity, spread, OI, and PCR checks.",
        "min_confluence_score": 80,
        "require_1h_alignment": True,
        "allow_neutral_1h": False,
        "require_5m_confirmation": True,
        "min_adx": 20.0,
        "min_rel_volume": 1.15,
        "min_rr": 1.8,
        "max_sl_pct": 30.0,  # Option premium SL cap (%)
        "max_extension_atr": 1.8,
        "entry_expiry_5m_candles": 4,
        "allowed_regimes": ["Trending", "Strong Trending"],
        "risk_per_trade_pct": 0.75,
        "max_open_positions": 3,
        "min_option_oi": 1000,
        "max_option_spread_pct": 2.5,
        "is_paper_only": False,
        "version": "v2.0.0",
    },
    "EXPERIMENTAL": {
        "name": "Experimental",
        "description": "Paper-only sandbox for testing lower thresholds and new strategy combinations.",
        "min_confluence_score": 70,
        "require_1h_alignment": False,
        "allow_neutral_1h": True,
        "require_5m_confirmation": False,
        "min_adx": 15.0,
        "min_rel_volume": 0.85,
        "min_rr": 1.5,
        "max_sl_pct": 4.0,
        "max_extension_atr": 2.5,
        "entry_expiry_5m_candles": 8,
        "allowed_regimes": ["Trending", "Strong Trending", "Volatile"],
        "risk_per_trade_pct": 0.5,
        "max_open_positions": 3,
        "is_paper_only": True,
        "version": "v2.0.0-exp",
    },
}

DEFAULT_T_ALLOCATION = (0.33, 0.33, 0.34)

SIGNAL_STATUSES = (
    "Candidate",
    "Confirmed",
    "Entry Pending",
    "Active",
    "Partially Exited",
    "Target Completed",
    "Stop-Loss Hit",
    "Expired",
    "Rejected",
)


def get_profile_config(profile_name: Optional[str]) -> Dict[str, Any]:
    """Return a copy of the requested trading profile config, defaulting to BALANCED."""
    key = (profile_name or "BALANCED").strip().upper()
    cfg = TRADING_PROFILES.get(key) or TRADING_PROFILES["BALANCED"]
    out = dict(cfg)
    out["profile_id"] = key if key in TRADING_PROFILES else "BALANCED"
    return out


# ---------------------------------------------------------------------------
# Completed-Candle Enforcement (No Repainting)
# ---------------------------------------------------------------------------

def extract_completed_candles(
    candles: List[Dict[str, Any]],
    tf_minutes: int,
    now_ts: Optional[float] = None,
    enforce_closed: bool = True,
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Filter candle list so only completed candles are used for signal confirmation.

    Returns (completed_candles, dropped_incomplete_last_candle).
    If `now_ts` is None, uses current epoch time only when the last candle timestamp
    is within the current active bar window. Historical/offline sessions (where the
    last candle is already older than `tf_minutes`) keep all candles intact.
    """
    valid = [
        c for c in (candles or [])
        if isinstance(c, dict)
        and all(k in c for k in ("o", "h", "l", "c", "v", "t"))
        and float(c.get("c") or 0) > 0
    ]
    if not valid or not enforce_closed:
        return valid, False

    ref_ts = float(now_ts if now_ts is not None else time.time())
    tf_sec = max(60, int(tf_minutes) * 60)
    last_t = float(valid[-1].get("t") or 0)
    # Normalize millisecond timestamps if passed
    if last_t > 1e12:
        last_t /= 1000.0

    # A candle starting at `last_t` closes at `last_t + tf_sec`.
    if last_t > 0 and (last_t + tf_sec) > ref_ts and len(valid) > 1:
        return valid[:-1], True
    return valid, False


# ---------------------------------------------------------------------------
# Core Technical Indicators
# ---------------------------------------------------------------------------

def calc_ema(values: List[float], period: int) -> List[float]:
    """Compute Exponential Moving Average series."""
    if not values or period <= 0:
        return []
    if len(values) < period:
        # Return simple running average fallback only if at least 2 points exist
        k = 2.0 / (len(values) + 1)
        ema_val = float(values[0])
        res = [ema_val]
        for v in values[1:]:
            ema_val = float(v) * k + ema_val * (1.0 - k)
            res.append(ema_val)
        return res

    sma = sum(float(v) for v in values[:period]) / period
    k = 2.0 / (period + 1)
    res = [sma]
    ema_val = sma
    for v in values[period:]:
        ema_val = float(v) * k + ema_val * (1.0 - k)
        res.append(ema_val)
    return res


def calc_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    """Compute Wilder's RSI(14). Returns None if insufficient data."""
    if len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, len(closes)):
        diff = float(closes[i]) - float(closes[i - 1])
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def calc_atr(candles: List[Dict[str, Any]], period: int = 14) -> Optional[float]:
    """Compute Wilder's ATR(14). Returns None if insufficient data."""
    if len(candles) < 2:
        return None
    trs: List[float] = []
    for i in range(1, len(candles)):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        prev_c = float(candles[i - 1]["c"])
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    if not trs:
        return None
    if len(trs) < period:
        return sum(trs) / len(trs)
    atr_val = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr_val = (atr_val * (period - 1) + tr) / period
    return atr_val


def calc_adx(candles: List[Dict[str, Any]], period: int = 14) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Compute Wilder's ADX(14), +DI, -DI. Returns (None, None, None) if insufficient candles."""
    if len(candles) < period * 2 + 1:
        return None, None, None

    trs: List[float] = []
    plus_dm: List[float] = []
    minus_dm: List[float] = []

    for i in range(1, len(candles)):
        h = float(candles[i]["h"])
        l = float(candles[i]["l"])
        prev_h = float(candles[i - 1]["h"])
        prev_l = float(candles[i - 1]["l"])
        prev_c = float(candles[i - 1]["c"])

        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
        up_move = h - prev_h
        down_move = prev_l - l
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)

    sm_tr = sum(trs[:period])
    sm_plus = sum(plus_dm[:period])
    sm_minus = sum(minus_dm[:period])

    dx_list: List[float] = []
    last_pdi = 0.0
    last_mdi = 0.0

    for i in range(period, len(trs)):
        sm_tr = sm_tr - (sm_tr / period) + trs[i]
        sm_plus = sm_plus - (sm_plus / period) + plus_dm[i]
        sm_minus = sm_minus - (sm_minus / period) + minus_dm[i]

        pdi = (100.0 * sm_plus / sm_tr) if sm_tr > 0 else 0.0
        mdi = (100.0 * sm_minus / sm_tr) if sm_tr > 0 else 0.0
        denom = pdi + mdi
        dx = (100.0 * abs(pdi - mdi) / denom) if denom > 0 else 0.0
        dx_list.append(dx)
        last_pdi, last_mdi = pdi, mdi

    if len(dx_list) < period:
        return None, None, None

    adx_val = sum(dx_list[:period]) / period
    for dx in dx_list[period:]:
        adx_val = (adx_val * (period - 1) + dx) / period

    return round(adx_val, 2), round(last_pdi, 2), round(last_mdi, 2)


def calc_session_vwap(candles: List[Dict[str, Any]]) -> Optional[float]:
    """Compute VWAP over the latest session (or available intraday candles)."""
    if not candles:
        return None
    # Group by UTC/IST day boundary (~86400s) using last candle's date if timestamps exist
    last_t = float(candles[-1].get("t") or 0)
    if last_t > 1e12:
        last_t /= 1000.0
    # IST offset +19800s
    last_day = int((last_t + 19800) // 86400) if last_t > 0 else None

    pv = 0.0
    vol = 0.0
    for c in candles:
        ct = float(c.get("t") or 0)
        if ct > 1e12:
            ct /= 1000.0
        if last_day is not None and ct > 0:
            if int((ct + 19800) // 86400) != last_day:
                continue
        v = float(c.get("v") or 0)
        if v <= 0:
            continue
        tp = (float(c["h"]) + float(c["l"]) + float(c["c"])) / 3.0
        pv += tp * v
        vol += v

    if vol <= 0:
        # Fallback across all passed candles
        for c in candles:
            v = float(c.get("v") or 0)
            if v <= 0:
                continue
            tp = (float(c["h"]) + float(c["l"]) + float(c["c"])) / 3.0
            pv += tp * v
            vol += v
    return round(pv / vol, 4) if vol > 0 else None


def detect_swing_points(
    candles: List[Dict[str, Any]],
    left: int = 2,
    right: int = 2,
) -> Tuple[List[Tuple[int, float]], List[Tuple[int, float]]]:
    """
    Identify confirmed pivot swing highs and swing lows.
    Returns (swing_highs, swing_lows) as lists of (index, price).
    """
    highs: List[Tuple[int, float]] = []
    lows: List[Tuple[int, float]] = []
    n = len(candles)
    if n < left + right + 1:
        return highs, lows

    for i in range(left, n - right):
        hi = float(candles[i]["h"])
        lo = float(candles[i]["l"])
        if all(hi >= float(candles[j]["h"]) for j in range(i - left, i + right + 1) if j != i):
            highs.append((i, hi))
        if all(lo <= float(candles[j]["l"]) for j in range(i - left, i + right + 1) if j != i):
            lows.append((i, lo))
    return highs, lows


# ---------------------------------------------------------------------------
# 1H Market Direction Confirmation (Section 2A)
# ---------------------------------------------------------------------------

def analyze_1h_direction(candles_1h: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Classify 1-hour market direction into:
    Strong Bullish | Bullish | Neutral | Bearish | Strong Bearish.
    Returns directional scores (0-20) for BUY and SELL.
    """
    if not candles_1h or len(candles_1h) < 15:
        return {
            "available": False,
            "classification": "Neutral",
            "structure": "Insufficient Data",
            "buy_score": 0,
            "sell_score": 0,
            "ema50": None,
            "ema200": None,
            "rsi14": None,
        }

    closes = [float(c["c"]) for c in candles_1h]
    price = closes[-1]
    ema50_series = calc_ema(closes, min(50, len(closes)))
    ema200_series = calc_ema(closes, min(200, len(closes)))
    ema50 = ema50_series[-1]
    ema200 = ema200_series[-1] if len(closes) >= 60 else None
    rsi14 = calc_rsi(closes, 14)

    swing_highs, swing_lows = detect_swing_points(candles_1h[-40:], left=2, right=2)
    hh_hl = False
    lh_ll = False
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        hh = swing_highs[-1][1] > swing_highs[-2][1]
        hl = swing_lows[-1][1] > swing_lows[-2][1]
        lh = swing_highs[-1][1] < swing_highs[-2][1]
        ll = swing_lows[-1][1] < swing_lows[-2][1]
        hh_hl = hh and hl
        lh_ll = lh and ll

    buy_pts = 0
    sell_pts = 0

    # Price vs EMA 50 & EMA 200 (up to 10 pts)
    if price > ema50:
        buy_pts += 5
    elif price < ema50:
        sell_pts += 5

    if ema200 is not None:
        if price > ema200 and ema50 > ema200:
            buy_pts += 5
        elif price < ema200 and ema50 < ema200:
            sell_pts += 5
    else:
        # Slope check when <60 1h bars
        if len(ema50_series) >= 3 and ema50_series[-1] > ema50_series[-3]:
            buy_pts += 3
        elif len(ema50_series) >= 3 and ema50_series[-1] < ema50_series[-3]:
            sell_pts += 3

    # Market structure HH/HL vs LH/LL (up to 5 pts)
    if hh_hl:
        buy_pts += 5
        structure = "HH/HL (Bullish)"
    elif lh_ll:
        sell_pts += 5
        structure = "LH/LL (Bearish)"
    else:
        structure = "Mixed / Range"

    # Momentum RSI (up to 5 pts)
    if rsi14 is not None:
        if rsi14 >= 55.0:
            buy_pts += 5
        elif rsi14 >= 50.0:
            buy_pts += 3
        elif rsi14 <= 45.0:
            sell_pts += 5
        elif rsi14 <= 50.0:
            sell_pts += 3

    net = buy_pts - sell_pts
    if buy_pts >= 16 and net >= 12:
        classification = "Strong Bullish"
    elif buy_pts >= 10 and net >= 5:
        classification = "Bullish"
    elif sell_pts >= 16 and net <= -12:
        classification = "Strong Bearish"
    elif sell_pts >= 10 and net <= -5:
        classification = "Bearish"
    else:
        classification = "Neutral"

    return {
        "available": True,
        "classification": classification,
        "structure": structure,
        "buy_score": min(20, buy_pts),
        "sell_score": min(20, sell_pts),
        "ema50": round(ema50, 4),
        "ema200": round(ema200, 4) if ema200 is not None else None,
        "rsi14": rsi14,
    }


# ---------------------------------------------------------------------------
# Sideways-Market & Regime Detection Engine (Section 4)
# ---------------------------------------------------------------------------

def detect_market_regime(
    candles_15m: List[Dict[str, Any]],
    vwap: Optional[float],
    profile_cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Classify 15m market regime into:
    Strong Trending | Trending | Sideways | Volatile | Low Volatility | Uncertain.
    Evaluates ADX, EMA compression, VWAP choppiness, Relative Volume, ATR volatility,
    and overlapping candle structure.
    """
    reasons: List[str] = []
    if len(candles_15m) < 20:
        return {
            "regime": "Uncertain",
            "adx": None,
            "plus_di": None,
            "minus_di": None,
            "rel_volume": 0.0,
            "atr14": None,
            "atr_pct": 0.0,
            "ema_compressed": False,
            "vwap_choppy": False,
            "is_suitable": False,
            "reasons": ["Insufficient 15m candle history (< 20 closed candles)"],
        }

    closes = [float(c["c"]) for c in candles_15m]
    price = closes[-1]
    atr14 = calc_atr(candles_15m, 14) or 0.0
    atr_pct = (atr14 / price * 100.0) if price > 0 else 0.0
    adx, pdi, mdi = calc_adx(candles_15m, 14)

    ema20 = calc_ema(closes, 20)[-1]
    ema50 = calc_ema(closes, min(50, len(closes)))[-1]
    ema200 = calc_ema(closes, min(200, len(closes)))[-1] if len(closes) >= 60 else ema50

    # B. EMA Compression check
    ema_vals = [ema20, ema50, ema200]
    ema_spread_pct = ((max(ema_vals) - min(ema_vals)) / price * 100.0) if price > 0 else 0.0
    # Count recent 20 vs 50 crossovers in last 12 bars
    e20_s = calc_ema(closes, 20)
    e50_s = calc_ema(closes, min(50, len(closes)))
    crossovers = 0
    look = min(12, len(e20_s), len(e50_s))
    for i in range(1, look):
        prev_diff = e20_s[-i - 1] - e50_s[-i - 1]
        curr_diff = e20_s[-i] - e50_s[-i]
        if (prev_diff <= 0 < curr_diff) or (prev_diff >= 0 > curr_diff):
            crossovers += 1
    ema_compressed = (ema_spread_pct < 0.35) or (crossovers >= 2)

    # C. VWAP Choppiness (repeated crosses in last 10 candles)
    vwap_crosses = 0
    if vwap and vwap > 0:
        recent_c = candles_15m[-10:]
        for i in range(1, len(recent_c)):
            c_prev = float(recent_c[i - 1]["c"]) - vwap
            c_curr = float(recent_c[i]["c"]) - vwap
            if (c_prev <= 0 < c_curr) or (c_prev >= 0 > c_curr):
                vwap_crosses += 1
    vwap_choppy = vwap_crosses >= 3

    # D. Relative Volume
    # NOTE: Yahoo Finance 15m intraday volume is unreliable (often 0 or very low).
    # If avg_vol is 0 or the computed ratio is suspiciously low (< 0.05), treat as neutral (1.0)
    # so volume alone does not block valid setups when data is missing.
    vols = [float(c.get("v") or 0) for c in candles_15m[-21:-1]]
    # Filter out zero-volume candles before computing average (index candles often have no volume)
    non_zero_vols = [v for v in vols if v > 0]
    avg_vol = (sum(non_zero_vols) / len(non_zero_vols)) if non_zero_vols else 0.0
    curr_vol = float(candles_15m[-1].get("v") or 0)
    if avg_vol > 0 and curr_vol > 0:
        rel_vol = round(curr_vol / avg_vol, 3)
    elif avg_vol == 0 and curr_vol == 0:
        # Both zero → index or data unavailable → treat as neutral
        rel_vol = 1.0
    else:
        rel_vol = round(curr_vol / avg_vol, 3) if avg_vol > 0 else 1.0

    # F. Overlapping candles / narrow range check (last 8 candles)
    last8 = candles_15m[-8:]
    range_high = max(float(c["h"]) for c in last8)
    range_low = min(float(c["l"]) for c in last8)
    range_pct = ((range_high - range_low) / price * 100.0) if price > 0 else 0.0
    narrow_overlap = (atr14 > 0) and ((range_high - range_low) < 2.2 * atr14)

    min_adx = float(profile_cfg.get("min_adx", 18.0))

    # Regime Classification
    if atr_pct < 0.12:
        regime = "Low Volatility"
        reasons.append(f"ATR% ({atr_pct:.2f}%) too low to cover stop-loss & transaction costs")
    elif atr_pct > 2.8:
        regime = "Volatile"
        reasons.append(f"Excessive volatility (ATR% {atr_pct:.2f}%)")
    elif (adx is not None and adx < min_adx) and (ema_compressed or vwap_choppy or narrow_overlap):
        regime = "Sideways"
        if adx is not None:
            reasons.append(f"Weak ADX ({adx:.1f} < {min_adx:.1f})")
        if ema_compressed:
            reasons.append(f"EMA compression (spread {ema_spread_pct:.2f}%, {crossovers} crossovers)")
        if vwap_choppy:
            reasons.append(f"VWAP choppiness ({vwap_crosses} crosses in 10 bars)")
        if narrow_overlap:
            reasons.append(f"Narrow overlapping range ({range_pct:.2f}%)")
    elif vwap_choppy and ema_compressed:
        regime = "Sideways"
        reasons.append("EMA compression + repeated VWAP crosses indicate sideways chop")
    elif adx is not None and adx >= 28.0 and not ema_compressed:
        regime = "Strong Trending"
    elif (adx is None or adx >= min_adx) and not narrow_overlap:
        regime = "Trending"
    else:
        regime = "Uncertain"
        reasons.append("Mixed trend and structure signals")

    allowed_regimes = profile_cfg.get("allowed_regimes", ["Trending", "Strong Trending"])
    is_suitable = regime in allowed_regimes
    if not is_suitable and not reasons:
        reasons.append(f"Regime '{regime}' not allowed for {profile_cfg.get('name', 'selected')} profile")

    return {
        "regime": regime,
        "adx": adx,
        "plus_di": pdi,
        "minus_di": mdi,
        "rel_volume": rel_vol,
        "atr14": round(atr14, 4),
        "atr_pct": round(atr_pct, 3),
        "ema_compressed": ema_compressed,
        "ema_spread_pct": round(ema_spread_pct, 3),
        "vwap_choppy": vwap_choppy,
        "vwap_crosses": vwap_crosses,
        "narrow_overlap": narrow_overlap,
        "is_suitable": is_suitable,
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# Breakout, Retest & False-Breakout Protection (Section 5)
# ---------------------------------------------------------------------------

def evaluate_breakout_retest(
    candles_15m: List[Dict[str, Any]],
    side: str,
    atr14: float,
    rel_volume: float,
    regime_info: Dict[str, Any],
    h1_info: Dict[str, Any],
    min_rel_volume: float = 1.1,
) -> Dict[str, Any]:
    """
    Evaluate structured breakout/retest or pullback continuation on closed 15m candles.
    Separates BREAKOUT_RETEST, MOMENTUM_BREAKOUT, and EMA_VWAP_PULLBACK.
    """
    if len(candles_15m) < 12 or atr14 <= 0:
        return {"passed": False, "score": 0, "setup_type": "NONE", "level": None, "reasons": ["Insufficient data"]}

    prior = candles_15m[:-1]
    latest = candles_15m[-1]
    prev = candles_15m[-2]
    c_close = float(latest["c"])
    c_open = float(latest["o"])
    c_high = float(latest["h"])
    c_low = float(latest["l"])

    swing_highs, swing_lows = detect_swing_points(prior[-30:], left=2, right=2)
    resistance = max([p for _, p in swing_highs[-3:]], default=max(float(c["h"]) for c in prior[-15:]))
    support = min([p for _, p in swing_lows[-3:]], default=min(float(c["l"]) for c in prior[-15:]))

    reasons: List[str] = []
    score = 0
    setup_type = "TREND_CONTINUATION"
    level = resistance if side == "BUY" else support

    if side == "BUY":
        margin = c_close - resistance
        prev_broke = float(prev["c"]) > resistance
        retest_hold = prev_broke and (c_low <= resistance + 0.35 * atr14) and (c_close > resistance) and (c_close >= c_open)
        fresh_break = (float(prev["c"]) <= resistance) and (margin > 0.1 * atr14)

        if retest_hold:
            setup_type = "BREAKOUT_RETEST"
            score = 15
        elif fresh_break:
            # False breakout protection
            if margin < 0.08 * atr14:
                reasons.append("Marginal 15m close above resistance (false breakout risk)")
            elif rel_volume < min_rel_volume and rel_volume > 0.0:
                # Only reject on volume if we have reliable volume data (rel_vol > 0)
                # rel_vol == 1.0 with no data means we skip this check
                reasons.append(f"Low breakout volume ({rel_volume:.2f}x < {min_rel_volume:.2f}x)")
            elif rel_volume < min_rel_volume and rel_volume <= 0.0:
                pass  # No volume data — do not block the setup
            elif c_close < c_open or (c_high - c_close) > (c_close - c_open) * 1.5:
                reasons.append("Upper-wick rejection on breakout candle")
            else:
                setup_type = "MOMENTUM_BREAKOUT"
                score = 12
        else:
            # Pullback continuation in trend
            if c_close > c_open and c_close > float(prev["h"]) * 0.998:
                setup_type = "EMA_VWAP_PULLBACK"
                score = 10
            else:
                reasons.append("No confirmed breakout, retest, or bullish continuation candle")
    else:
        margin = support - c_close
        prev_broke = float(prev["c"]) < support
        retest_hold = prev_broke and (c_high >= support - 0.35 * atr14) and (c_close < support) and (c_close <= c_open)
        fresh_break = (float(prev["c"]) >= support) and (margin > 0.1 * atr14)

        if retest_hold:
            setup_type = "BREAKOUT_RETEST"
            score = 15
        elif fresh_break:
            if margin < 0.08 * atr14:
                reasons.append("Marginal 15m close below support (false breakdown risk)")
            elif rel_volume < min_rel_volume and rel_volume > 0.0:
                reasons.append(f"Low breakdown volume ({rel_volume:.2f}x < {min_rel_volume:.2f}x)")
            elif rel_volume < min_rel_volume and rel_volume <= 0.0:
                pass  # No volume data — do not block the setup
            elif c_close > c_open or (c_close - c_low) > (c_open - c_close) * 1.5:
                reasons.append("Lower-wick rejection on breakdown candle")
            else:
                setup_type = "MOMENTUM_BREAKOUT"
                score = 12
        else:
            if c_close < c_open and c_close < float(prev["l"]) * 1.002:
                setup_type = "EMA_VWAP_PULLBACK"
                score = 10
            else:
                reasons.append("No confirmed breakdown, retest, or bearish continuation candle")

    # Reject breakout against strong 1H trend or sideways regime
    h1_cls = h1_info.get("classification", "Neutral")
    if side == "BUY" and h1_cls == "Strong Bearish":
        score = 0
        reasons.append("Breakout rejected: 1H trend is Strong Bearish")
    elif side == "SELL" and h1_cls == "Strong Bullish":
        score = 0
        reasons.append("Breakdown rejected: 1H trend is Strong Bullish")

    if regime_info.get("regime") == "Sideways" and setup_type in ("MOMENTUM_BREAKOUT", "BREAKOUT_RETEST"):
        score = max(0, score - 8)
        reasons.append("Breakout downgraded in Sideways regime")

    return {
        "passed": score >= 8 and not reasons,
        "score": score,
        "setup_type": setup_type,
        "level": round(level, 4),
        "resistance": round(resistance, 4),
        "support": round(support, 4),
        "reasons": reasons,
    }


# ---------------------------------------------------------------------------
# 5M Entry Timing & Late-Entry Rejection (Section 2C & Section 6)
# ---------------------------------------------------------------------------

def evaluate_5m_entry_timing(
    candles_5m: List[Dict[str, Any]],
    side: str,
    live_price: float,
    key_level: Optional[float],
    atr_15m: float,
    setup_candle_ts: float,
    expiry_candles: int = 6,
) -> Dict[str, Any]:
    """
    Validate 5-minute entry timing:
    - Wait for pullback/retest + directional price-action confirmation
    - Confirm key level holds
    - Reject extended candles and expired setups
    """
    if not candles_5m or len(candles_5m) < 5:
        return {
            "confirmed": False,
            "status": "Entry Pending",
            "reason": "Insufficient 5m candles for entry timing",
            "is_extended": False,
            "is_expired": False,
        }

    last = candles_5m[-1]
    prev = candles_5m[-2]
    atr_5m = calc_atr(candles_5m, 14) or (atr_15m * 0.5)
    ema20_5m = calc_ema([float(c["c"]) for c in candles_5m], min(20, len(candles_5m)))[-1]

    # Check expiry by counting 5m candles elapsed since setup_candle_ts
    candles_since = 0
    if setup_candle_ts > 0:
        for c in candles_5m:
            ct = float(c.get("t") or 0)
            if ct > 1e12:
                ct /= 1000.0
            if ct > setup_candle_ts:
                candles_since += 1
    if candles_since > expiry_candles:
        return {
            "confirmed": False,
            "status": "Expired",
            "reason": f"5m entry window expired ({candles_since} > {expiry_candles} candles)",
            "is_extended": False,
            "is_expired": True,
        }

    c_open = float(last["o"])
    c_close = float(last["c"])
    c_high = float(last["h"])
    c_low = float(last["l"])
    body = abs(c_close - c_open)

    # Extended candle check: avoid chasing an already extended 5m bar or > 1.8*ATR_15m from 5m EMA20
    is_extended = (atr_5m > 0 and body > 2.2 * atr_5m) or (
        atr_15m > 0 and abs(live_price - ema20_5m) > 1.8 * atr_15m
    )
    if is_extended:
        return {
            "confirmed": False,
            "status": "Entry Pending",
            "reason": "5m price is extended; waiting for pullback to avoid chasing",
            "is_extended": True,
            "is_expired": False,
        }

    if side == "BUY":
        level_holds = (key_level is None) or (c_close >= key_level * 0.997)
        bullish_pa = (c_close > c_open) and (c_close >= float(prev["c"]) or c_high > float(prev["h"]))
        if level_holds and bullish_pa:
            return {
                "confirmed": True,
                "status": "Confirmed",
                "reason": "5m bullish pullback/retest confirmation",
                "is_extended": False,
                "is_expired": False,
            }
        return {
            "confirmed": False,
            "status": "Entry Pending",
            "reason": "Waiting for 5m bullish confirmation candle holding support",
            "is_extended": False,
            "is_expired": False,
        }
    else:
        level_holds = (key_level is None) or (c_close <= key_level * 1.003)
        bearish_pa = (c_close < c_open) and (c_close <= float(prev["c"]) or c_low < float(prev["l"]))
        if level_holds and bearish_pa:
            return {
                "confirmed": True,
                "status": "Confirmed",
                "reason": "5m bearish pullback/retest confirmation",
                "is_extended": False,
                "is_expired": False,
            }
        return {
            "confirmed": False,
            "status": "Entry Pending",
            "reason": "Waiting for 5m bearish confirmation candle holding resistance",
            "is_extended": False,
            "is_expired": False,
        }


# ---------------------------------------------------------------------------
# Dynamic SL & T1/T2/T3 Target Management (Section 7)
# ---------------------------------------------------------------------------

def compute_dynamic_sl_targets(
    candles_15m: List[Dict[str, Any]],
    side: str,
    entry_price: float,
    atr14: float,
    min_rr: float = 1.8,
    max_sl_pct: float = 3.5,
    t_alloc: Tuple[float, float, float] = DEFAULT_T_ALLOCATION,
) -> Dict[str, Any]:
    """
    Calculate swing-structure + ATR-buffered stop-loss and 3 targets (T1, T2, T3).
    Rejects setups where SL distance is excessively large.
    """
    swing_highs, swing_lows = detect_swing_points(candles_15m[-30:], left=2, right=2)
    buf = 0.35 * atr14

    if side == "BUY":
        recent_low = min([p for _, p in swing_lows[-2:]], default=min(float(c["l"]) for c in candles_15m[-6:]))
        struct_sl = recent_low - buf
        atr_sl = entry_price - (1.5 * atr14)
        stop_loss = round(max(0.05, min(struct_sl, atr_sl) if struct_sl < entry_price else atr_sl), 2)
        risk = max(0.05, entry_price - stop_loss)
    else:
        recent_high = max([p for _, p in swing_highs[-2:]], default=max(float(c["h"]) for c in candles_15m[-6:]))
        struct_sl = recent_high + buf
        atr_sl = entry_price + (1.5 * atr14)
        stop_loss = round(max(struct_sl, atr_sl) if struct_sl > entry_price else atr_sl, 2)
        risk = max(0.05, stop_loss - entry_price)

    sl_pct = (risk / entry_price * 100.0) if entry_price > 0 else 0.0
    sl_too_large = sl_pct > max_sl_pct or (atr14 > 0 and risk > 3.0 * atr14)

    sign = 1.0 if side == "BUY" else -1.0
    t1 = round(max(0.05, entry_price + sign * risk * max(1.2, min_rr * 0.65)), 2)
    t2 = round(max(0.05, entry_price + sign * risk * min_rr), 2)
    t3 = round(max(0.05, entry_price + sign * risk * max(min_rr * 1.5, 2.8)), 2)

    return {
        "stop_loss": stop_loss,
        "risk_distance": round(risk, 4),
        "sl_pct": round(sl_pct, 2),
        "sl_too_large": sl_too_large,
        "t1": t1,
        "t2": t2,
        "t3": t3,
        "target_price": t2,
        "rr_ratio": round(abs(t2 - entry_price) / risk, 2) if risk > 0 else 0.0,
        "allocation": list(t_alloc),
    }


# ---------------------------------------------------------------------------
# 0-100 Confluence Scoring Engine (Section 3)
# ---------------------------------------------------------------------------

def classify_confluence_score(score: int) -> str:
    """Map 0-100 confluence score to quality tier."""
    if score >= 90:
        return "Premium Setup"
    if score >= 80:
        return "High-Quality Setup"
    if score >= 70:
        return "Watchlist Only"
    return "Reject Setup"


def compute_confluence_score(
    side: str,
    h1_info: Dict[str, Any],
    ema20: float,
    ema50: float,
    ema200: Optional[float],
    price: float,
    vwap: Optional[float],
    rel_volume: float,
    rsi14: Optional[float],
    adx: Optional[float],
    plus_di: Optional[float],
    minus_di: Optional[float],
    breakout_info: Dict[str, Any],
    rr_ratio: float,
    min_rr: float,
) -> Dict[str, Any]:
    """
    Compute exact 0-100 Confluence Score across 8 independent factors:
      1H Trend Direction:   20
      EMA Alignment:        15
      VWAP Confirmation:    10
      Volume Confirmation:  15
      RSI Momentum:         10
      ADX Trend Strength:   10
      Breakout & Retest:    15
      Risk/Reward Quality:   5
      Total:               100
    Missing data receives 0 (never auto-rewarded).
    """
    missing: List[str] = []

    # 1. 1H Trend Direction (20)
    if not h1_info.get("available"):
        s_1h = 0
        missing.append("1H Trend data unavailable")
    else:
        s_1h = int(h1_info["buy_score"] if side == "BUY" else h1_info["sell_score"])
        if s_1h < 12:
            missing.append(f"1H Trend weak/opposed ({h1_info.get('classification')})")

    # 2. EMA Alignment on 15M (15)
    s_ema = 0
    if side == "BUY":
        if price > ema20 > ema50:
            s_ema = 12
            if ema200 is not None and ema50 > ema200:
                s_ema = 15
        elif price > ema20 and ema20 >= ema50 * 0.998:
            s_ema = 8
        else:
            missing.append("15M EMA bullish alignment")
    else:
        if price < ema20 < ema50:
            s_ema = 12
            if ema200 is not None and ema50 < ema200:
                s_ema = 15
        elif price < ema20 and ema20 <= ema50 * 1.002:
            s_ema = 8
        else:
            missing.append("15M EMA bearish alignment")

    # 3. VWAP Confirmation (10)
    s_vwap = 0
    if vwap is None or vwap <= 0:
        missing.append("Session VWAP unavailable")
    elif (side == "BUY" and price > vwap) or (side == "SELL" and price < vwap):
        s_vwap = 10
    elif abs(price - vwap) / vwap <= 0.002:
        s_vwap = 5
    else:
        missing.append("Price on wrong side of VWAP")

    # 4. Volume Confirmation (15)
    s_vol = 0
    if rel_volume <= 0:
        missing.append("Volume data missing")
    elif rel_volume >= 1.5:
        s_vol = 15
    elif rel_volume >= 1.2:
        s_vol = 12
    elif rel_volume >= 0.95:
        s_vol = 8
    else:
        missing.append(f"Low relative volume ({rel_volume:.2f}x)")

    # 5. RSI Momentum (10)
    s_rsi = 0
    if rsi14 is None:
        missing.append("RSI(14) unavailable")
    elif side == "BUY":
        if 52.0 <= rsi14 <= 68.0:
            s_rsi = 10
        elif 45.0 <= rsi14 < 52.0:
            s_rsi = 6
        elif rsi14 > 75.0:
            s_rsi = 2
            missing.append(f"RSI overbought ({rsi14:.1f})")
        else:
            missing.append(f"Weak bullish RSI ({rsi14:.1f})")
    else:
        if 32.0 <= rsi14 <= 48.0:
            s_rsi = 10
        elif 48.0 < rsi14 <= 55.0:
            s_rsi = 6
        elif rsi14 < 25.0:
            s_rsi = 2
            missing.append(f"RSI oversold ({rsi14:.1f})")
        else:
            missing.append(f"Weak bearish RSI ({rsi14:.1f})")

    # 6. ADX Trend Strength (10)
    s_adx = 0
    if adx is None:
        missing.append("ADX(14) unavailable")
    else:
        di_ok = True
        if plus_di is not None and minus_di is not None:
            di_ok = (plus_di > minus_di) if side == "BUY" else (minus_di > plus_di)
        if adx >= 25.0 and di_ok:
            s_adx = 10
        elif adx >= 18.0 and di_ok:
            s_adx = 7
        elif adx >= 18.0:
            s_adx = 4
            missing.append("DI direction opposed")
        else:
            missing.append(f"Weak trend ADX ({adx:.1f})")

    # 7. Breakout & Retest Confirmation (15)
    s_brk = int(breakout_info.get("score") or 0)
    if s_brk < 10:
        missing.extend(breakout_info.get("reasons") or ["Breakout/retest not confirmed"])

    # 8. Risk/Reward Quality (5)
    s_rr = 0
    if rr_ratio >= max(min_rr + 0.4, 2.2):
        s_rr = 5
    elif rr_ratio >= min_rr:
        s_rr = 4
    elif rr_ratio >= 1.5:
        s_rr = 2
    else:
        missing.append(f"Insufficient R:R ({rr_ratio:.2f} < {min_rr:.2f})")

    total = min(100, s_1h + s_ema + s_vwap + s_vol + s_rsi + s_adx + s_brk + s_rr)
    return {
        "total_score": total,
        "classification": classify_confluence_score(total),
        "breakdown": {
            "h1_trend": {"score": s_1h, "max": 20},
            "ema_alignment": {"score": s_ema, "max": 15},
            "vwap": {"score": s_vwap, "max": 10},
            "volume": {"score": s_vol, "max": 15},
            "rsi": {"score": s_rsi, "max": 10},
            "adx": {"score": s_adx, "max": 10},
            "breakout_retest": {"score": s_brk, "max": 15},
            "risk_reward": {"score": s_rr, "max": 5},
        },
        "missing_confirmations": missing,
    }


def generate_signal_id(symbol: str, timeframe: str, profile: str, side: str, candle_ts: float) -> str:
    """Deterministic unique signal ID per (symbol, timeframe, profile, side, candle_ts) to prevent duplicates."""
    raw = f"{symbol}|{timeframe}|{profile}|{side}|{int(candle_ts)}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"SIG-{digest.upper()}"


# ---------------------------------------------------------------------------
# Unified Setup Evaluator (Orchestrates 1H + 15M + 5M + Regime + Score + No-Trade)
# ---------------------------------------------------------------------------

def evaluate_mtf_setup(
    symbol: str,
    live_price: float,
    candles_15m_raw: List[Dict[str, Any]],
    candles_1h_raw: Optional[List[Dict[str, Any]]] = None,
    candles_5m_raw: Optional[List[Dict[str, Any]]] = None,
    profile_name: str = "BALANCED",
    now_ts: Optional[float] = None,
    enforce_closed_candles: bool = True,
) -> Dict[str, Any]:
    """
    Evaluate a symbol across 1H + 15M + 5M with sideways filtering, 0-100 confluence scoring,
    late-entry rejection, and explicit NO TRADE reasoning.

    Returns a structured dict with `decision` ("BUY" | "SELL" | "NO_TRADE"), `status`,
    `confluence`, `regime`, `h1`, `m5`, `sl_targets`, `no_trade_reasons`, and `signal_id`.
    """
    profile_cfg = get_profile_config(profile_name)
    candles_15m, dropped_15m = extract_completed_candles(
        candles_15m_raw, 15, now_ts=now_ts, enforce_closed=enforce_closed_candles
    )
    candles_1h, _ = extract_completed_candles(
        candles_1h_raw or [], 60, now_ts=now_ts, enforce_closed=enforce_closed_candles
    )
    candles_5m, _ = extract_completed_candles(
        candles_5m_raw or [], 5, now_ts=now_ts, enforce_closed=enforce_closed_candles
    )

    if len(candles_15m) < 20 or live_price <= 0:
        return {
            "decision": "NO_TRADE",
            "status": "Rejected",
            "symbol": symbol,
            "profile": profile_cfg["profile_id"],
            "no_trade_reasons": ["Insufficient closed 15m candles or invalid live price"],
        }

    closes_15m = [float(c["c"]) for c in candles_15m]
    last_15m = candles_15m[-1]
    candle_ts = float(last_15m.get("t") or 0)
    if candle_ts > 1e12:
        candle_ts /= 1000.0

    ema20 = calc_ema(closes_15m, 20)[-1]
    ema50 = calc_ema(closes_15m, min(50, len(closes_15m)))[-1]
    ema200 = calc_ema(closes_15m, min(200, len(closes_15m)))[-1] if len(closes_15m) >= 60 else None
    vwap = calc_session_vwap(candles_15m)
    atr14 = calc_atr(candles_15m, 14) or 0.0
    rsi14 = calc_rsi(closes_15m, 14)

    h1_info = analyze_1h_direction(candles_1h)
    regime_info = detect_market_regime(candles_15m, vwap, profile_cfg)

    no_trade_reasons: List[str] = []
    if not regime_info["is_suitable"]:
        no_trade_reasons.extend(regime_info["reasons"])

    # Determine candidate side from closed 15m candle + EMA/VWAP
    last_close = closes_15m[-1]
    bull_bias = (last_close > ema20) and (vwap is None or last_close >= vwap)
    bear_bias = (last_close < ema20) and (vwap is None or last_close <= vwap)

    if bull_bias and not bear_bias:
        side = "BUY"
    elif bear_bias and not bull_bias:
        side = "SELL"
    else:
        side = "BUY" if h1_info.get("buy_score", 0) >= h1_info.get("sell_score", 0) else "SELL"
        no_trade_reasons.append("15m price action is conflicted around EMA20/VWAP")

    # 1H Directional Filter
    h1_cls = h1_info.get("classification", "Neutral")
    if profile_cfg["require_1h_alignment"] and h1_info.get("available"):
        if side == "BUY" and h1_cls in ("Bearish", "Strong Bearish"):
            no_trade_reasons.append(f"BUY blocked by 1H trend ({h1_cls})")
        elif side == "SELL" and h1_cls in ("Bullish", "Strong Bullish"):
            no_trade_reasons.append(f"SELL blocked by 1H trend ({h1_cls})")
        elif not profile_cfg["allow_neutral_1h"] and h1_cls == "Neutral":
            no_trade_reasons.append(f"{profile_cfg['name']} profile requires clear 1H trend (currently Neutral)")

    # Volume check
    min_rel_vol = float(profile_cfg["min_rel_volume"])
    if regime_info["rel_volume"] < min_rel_vol:
        no_trade_reasons.append(
            f"Relative volume {regime_info['rel_volume']:.2f}x below {profile_cfg['name']} minimum {min_rel_vol:.2f}x"
        )

    # Breakout & Retest
    breakout_info = evaluate_breakout_retest(
        candles_15m,
        side=side,
        atr14=atr14,
        rel_volume=regime_info["rel_volume"],
        regime_info=regime_info,
        h1_info=h1_info,
        min_rel_volume=min_rel_vol,
    )

    # Late-entry / Extension check on 15m
    max_ext_atr = float(profile_cfg.get("max_extension_atr", 2.0))
    if atr14 > 0 and abs(live_price - ema20) > max_ext_atr * atr14:
        no_trade_reasons.append(
            f"Price extended {abs(live_price - ema20) / atr14:.2f}x ATR from EMA20 (max {max_ext_atr:.1f}x)"
        )

    # Dynamic SL & Targets
    sl_targets = compute_dynamic_sl_targets(
        candles_15m,
        side=side,
        entry_price=live_price,
        atr14=atr14,
        min_rr=float(profile_cfg["min_rr"]),
        max_sl_pct=float(profile_cfg["max_sl_pct"]),
    )
    if sl_targets["sl_too_large"]:
        no_trade_reasons.append(f"Stop-loss distance ({sl_targets['sl_pct']:.2f}%) exceeds profile limit")

    # 0-100 Confluence Score
    confluence = compute_confluence_score(
        side=side,
        h1_info=h1_info,
        ema20=ema20,
        ema50=ema50,
        ema200=ema200,
        price=last_close,
        vwap=vwap,
        rel_volume=regime_info["rel_volume"],
        rsi14=rsi14,
        adx=regime_info["adx"],
        plus_di=regime_info["plus_di"],
        minus_di=regime_info["minus_di"],
        breakout_info=breakout_info,
        rr_ratio=sl_targets["rr_ratio"],
        min_rr=float(profile_cfg["min_rr"]),
    )

    min_score = int(profile_cfg["min_confluence_score"])
    if confluence["total_score"] < min_score:
        no_trade_reasons.append(
            f"Confluence score {confluence['total_score']}/100 below {profile_cfg['name']} threshold ({min_score})"
        )

    # 5M Entry Timing
    m5_info = evaluate_5m_entry_timing(
        candles_5m,
        side=side,
        live_price=live_price,
        key_level=breakout_info.get("level"),
        atr_15m=atr14,
        setup_candle_ts=candle_ts,
        expiry_candles=int(profile_cfg.get("entry_expiry_5m_candles", 6)),
    )
    if profile_cfg["require_5m_confirmation"] and candles_5m and not m5_info["confirmed"]:
        no_trade_reasons.append(m5_info["reason"])

    if m5_info.get("is_expired"):
        status = "Expired"
        decision = "NO_TRADE"
    elif no_trade_reasons:
        status = "Entry Pending" if (len(no_trade_reasons) == 1 and m5_info.get("status") == "Entry Pending" and confluence["total_score"] >= min_score) else "Rejected"
        decision = "NO_TRADE"
    else:
        status = "Confirmed"
        decision = side

    signal_id = generate_signal_id(symbol, "15m", profile_cfg["profile_id"], side, candle_ts)

    return {
        "signal_id": signal_id,
        "symbol": symbol,
        "profile": profile_cfg["profile_id"],
        "profile_version": profile_cfg["version"],
        "decision": decision,
        "candidate_side": side,
        "status": status,
        "setup_type": breakout_info.get("setup_type", "TREND_CONTINUATION"),
        "candle_timestamp": candle_ts,
        "dropped_incomplete_candle": dropped_15m,
        "entry_price": round(live_price, 2),
        "sl_targets": sl_targets,
        "confluence": confluence,
        "regime": regime_info,
        "h1": h1_info,
        "m5": m5_info,
        "breakout": breakout_info,
        "indicators_15m": {
            "ema20": round(ema20, 4),
            "ema50": round(ema50, 4),
            "ema200": round(ema200, 4) if ema200 is not None else None,
            "vwap": vwap,
            "atr14": round(atr14, 4),
            "rsi14": rsi14,
            "adx14": regime_info["adx"],
            "rel_volume": regime_info["rel_volume"],
        },
        "no_trade_reasons": no_trade_reasons,
    }
