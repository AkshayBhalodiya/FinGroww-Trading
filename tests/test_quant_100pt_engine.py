"""
TDD Suite for Phase 2: 100-Point Multi-Timeframe Quantitative Scoring Engine.
"""

import time


def _make_trending_candles(count: int, start_price: float, step: float, volume: float = 10000.0):
    now = int(time.time() * 1000)
    rows = []
    p = start_price
    for i in range(count):
        o = p
        c = p + step
        h = max(o, c) + abs(step) * 0.4 + 0.5
        l = min(o, c) - abs(step) * 0.2 - 0.3
        rows.append({
            "o": round(o, 2),
            "h": round(h, 2),
            "l": round(l, 2),
            "c": round(c, 2),
            "v": volume * (1.5 if i == count - 1 else 1.0),
            "t": now - (count - i) * 60000,
        })
        p = c
    return rows


def test_indicators_macd_supertrend_fibonacci():
    from agents.mtf_quant_engine import (
        compute_fibonacci_levels,
        compute_macd,
        compute_supertrend,
    )

    candles = _make_trending_candles(45, 2500.0, 4.0)
    closes = [c["c"] for c in candles]

    macd_line, sig_line, hist = compute_macd(closes)
    assert macd_line > sig_line
    assert hist > 0

    st_dir, st_val = compute_supertrend(candles)
    assert st_dir == "BULLISH"
    assert st_val < closes[-1]

    fib = compute_fibonacci_levels(candles, lookback=30)
    assert fib["swing_high"] > fib["swing_low"]
    assert fib["level_0_382"] > fib["level_0_618"]


def test_100pt_mtf_scoring_bullish_and_incomplete_rejection():
    from agents.mtf_quant_engine import evaluate_100pt_mtf_setup

    c1h = _make_trending_candles(40, 2400.0, 5.0)
    c15m = _make_trending_candles(45, 2500.0, 3.0)
    c5m = _make_trending_candles(30, 2600.0, 1.5)
    live_price = c5m[-1]["c"] + 1.0

    res = evaluate_100pt_mtf_setup(
        candles_1h=c1h,
        candles_15m=c15m,
        candles_5m=c5m,
        live_price=live_price,
        options_data={"pcr": 1.35, "oi": 250000},
    )
    sb = res["score_breakdown"]
    assert 0 <= sb.total_score <= 100
    assert sb.total_score == (
        sb.trend_1h
        + sb.structure_15m
        + sb.breakout_volume_fib
        + sb.entry_5m
        + sb.options_oi_pcr
    )
    assert res["decision"] == "BUY"
    assert sb.total_score >= 65

    # Incomplete data must NOT fabricate a trade
    bad = evaluate_100pt_mtf_setup(
        candles_1h=[],
        candles_15m=c15m[:5],
        candles_5m=[],
        live_price=0.0,
    )
    assert bad["decision"] == "NO_TRADE"
    assert bad["score_breakdown"].total_score == 0
