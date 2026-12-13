"""
FinGroww Trading Intelligence — Quantitative Market Regime, HTF, ORB/PDH-PDL & Options OI/IV Filters.
"""

from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional


_IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _ema_series(values: List[float], period: int) -> List[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append((v * k) + (out[-1] * (1.0 - k)))
    return out


def compute_adx(candles: List[Dict[str, Any]], period: int = 14) -> Dict[str, Any]:
    """Computes ADX(14), +DI, -DI and classifies market regime (TRENDING / WEAK_TREND / SIDEWAYS_CHOP)."""
    if len(candles) < period * 2:
        return {"adx": None, "plus_di": None, "minus_di": None, "regime": "UNKNOWN"}

    tr_list: List[float] = []
    plus_dm_list: List[float] = []
    minus_dm_list: List[float] = []

    for i in range(1, len(candles)):
        cur = candles[i]
        prev = candles[i - 1]
        h, l = float(cur["h"]), float(cur["l"])
        ph, pl, pc = float(prev["h"]), float(prev["l"]), float(prev["c"])

        tr = max(h - l, abs(h - pc), abs(l - pc))
        up_move = h - ph
        down_move = pl - l
        plus_dm = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm = down_move if (down_move > up_move and down_move > 0) else 0.0

        tr_list.append(tr)
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)

    if len(tr_list) < period:
        return {"adx": None, "plus_di": None, "minus_di": None, "regime": "UNKNOWN"}

    atr = sum(tr_list[:period])
    adm_p = sum(plus_dm_list[:period])
    adm_m = sum(minus_dm_list[:period])

    dx_list: List[float] = []
    plus_di = 0.0
    minus_di = 0.0

    for i in range(period, len(tr_list)):
        atr = atr - (atr / period) + tr_list[i]
        adm_p = adm_p - (adm_p / period) + plus_dm_list[i]
        adm_m = adm_m - (adm_m / period) + minus_dm_list[i]
        if atr <= 1e-9:
            continue
        plus_di = 100.0 * (adm_p / atr)
        minus_di = 100.0 * (adm_m / atr)
        di_sum = plus_di + minus_di
        dx = (100.0 * abs(plus_di - minus_di) / di_sum) if di_sum > 1e-9 else 0.0
        dx_list.append(dx)

    if not dx_list:
        return {"adx": None, "plus_di": None, "minus_di": None, "regime": "UNKNOWN"}

    adx = sum(dx_list[:period]) / min(period, len(dx_list))
    for dx in dx_list[period:]:
        adx = ((adx * (period - 1)) + dx) / period

    regime = "TRENDING" if adx >= 22.0 else ("WEAK_TREND" if adx >= 16.0 else "SIDEWAYS_CHOP")
    return {
        "adx": round(adx, 2),
        "plus_di": round(plus_di, 2),
        "minus_di": round(minus_di, 2),
        "regime": regime,
    }


def evaluate_htf_alignment(candles_1h: List[Dict[str, Any]], intended_side: str) -> Dict[str, Any]:
    """Checks 1H EMA(21) vs EMA(50) Higher-Timeframe trend alignment."""
    if not candles_1h or len(candles_1h) < 25:
        return {"available": False, "htf_trend": "NEUTRAL", "score_adjustment": 0}

    closes = [float(c["c"]) for c in candles_1h[-100:]]
    ema21 = _ema_series(closes, 21)
    ema50 = _ema_series(closes, 50) if len(closes) >= 50 else ema21
    if not ema21 or not ema50:
        return {"available": False, "htf_trend": "NEUTRAL", "score_adjustment": 0}

    last_c = closes[-1]
    e21 = ema21[-1]
    e50 = ema50[-1]
    if last_c > e21 and e21 >= e50:
        htf_trend = "BULLISH"
    elif last_c < e21 and e21 <= e50:
        htf_trend = "BEARISH"
    else:
        htf_trend = "NEUTRAL"

    side = str(intended_side or "BUY").upper()
    adj = 0
    if htf_trend == "BULLISH":
        adj = 8 if side == "BUY" else -12
    elif htf_trend == "BEARISH":
        adj = 8 if side == "SELL" else -12

    return {"available": True, "htf_trend": htf_trend, "score_adjustment": adj}


def evaluate_pdh_pdl_orb_sweep(
    candles_15m: List[Dict[str, Any]],
    live_price: float,
    intended_side: str,
) -> Dict[str, Any]:
    """Detects Previous Day High/Low (PDH/PDL) liquidity sweeps and 30m Opening Range (ORB) breakouts."""
    if not candles_15m or len(candles_15m) < 4:
        return {"available": False, "signal": None, "score_adjustment": 0}

    by_day: Dict[str, List[Dict[str, Any]]] = {}
    for c in candles_15m:
        dt = datetime.fromtimestamp(int(c["t"]) / 1000.0, tz=timezone.utc).astimezone(_IST_TZ)
        d_key = dt.strftime("%Y-%m-%d")
        by_day.setdefault(d_key, []).append(c)

    days = sorted(by_day.keys())
    if not days:
        return {"available": False, "signal": None, "score_adjustment": 0}

    today_bars = by_day[days[-1]]
    prev_bars = by_day[days[-2]] if len(days) >= 2 else []

    orb_bars = today_bars[:2]  # First 30 mins (2 x 15m candles)
    orb_high = max(float(b["h"]) for b in orb_bars)
    orb_low = min(float(b["l"]) for b in orb_bars)

    pdh = max(float(b["h"]) for b in prev_bars) if prev_bars else None
    pdl = min(float(b["l"]) for b in prev_bars) if prev_bars else None

    latest = today_bars[-1]
    side = str(intended_side or "BUY").upper()
    signal = None
    adj = 0

    if side == "BUY":
        if pdl is not None and float(latest["l"]) < pdl and live_price > pdl:
            signal = "PDL_LIQUIDITY_SWEEP"
            adj = 10
        elif len(today_bars) > 2 and live_price > orb_high and float(latest["c"]) >= orb_high:
            signal = "ORB_BREAKOUT_UP"
            adj = 6
    else:
        if pdh is not None and float(latest["h"]) > pdh and live_price < pdh:
            signal = "PDH_LIQUIDITY_SWEEP"
            adj = 10
        elif len(today_bars) > 2 and live_price < orb_low and float(latest["c"]) <= orb_low:
            signal = "ORB_BREAKDOWN_DOWN"
            adj = 6

    return {
        "available": True,
        "pdh": round(pdh, 2) if pdh is not None else None,
        "pdl": round(pdl, 2) if pdl is not None else None,
        "orb_high": round(orb_high, 2),
        "orb_low": round(orb_low, 2),
        "signal": signal,
        "score_adjustment": adj,
    }


def evaluate_option_oi_iv_guard(opt_q: Optional[Dict[str, Any]], opt_type: str) -> Dict[str, Any]:
    """Evaluates Option OI, PCR alignment, and high-IV crush guard."""
    if not isinstance(opt_q, dict):
        return {"available": False, "score_adjustment": 0, "iv_warning": False}

    iv = float(opt_q.get("iv") or 0.0)
    oi = int(opt_q.get("oi") or 0)
    pcr = opt_q.get("pcr")
    adj = 0
    iv_warning = False

    if iv > 45.0:
        iv_warning = True
        adj -= 8  # High IV crush risk
    elif 10.0 <= iv <= 28.0:
        adj += 3  # Healthy option IV zone

    if oi >= 50000:
        adj += 3  # Liquid option strike

    if pcr is not None:
        try:
            pcr_val = float(pcr)
            if str(opt_type).upper() == "CE" and pcr_val >= 1.15:
                adj += 4
            elif str(opt_type).upper() == "PE" and pcr_val <= 0.85:
                adj += 4
        except (TypeError, ValueError):
            pass

    return {
        "available": True,
        "iv": round(iv, 2),
        "oi": oi,
        "iv_warning": iv_warning,
        "score_adjustment": adj,
    }
