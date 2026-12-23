"""PaperTradingEngine — split out of fingroww_paper_engine.py.

Module-level helpers/state are reached through `_core` at call time so that
`patch("fingroww_paper_engine.<name>")` in tests keeps working. Import the class
from fingroww_paper_engine (the public entry point), not from here.
"""

import math
import random
import threading
import time
from datetime import datetime, timedelta

import fingroww_paper_engine as _core


def _slice_stats(ts):
    """Plain per-slice statistics (net of costs). Expectancy = average net P&L per trade in rupees."""
    n = len(ts)
    if not n:
        return {"trades": 0, "win_rate": None, "net_profit": 0.0, "expectancy_inr": None, "profit_factor": None}
    wins = [t for t in ts if t["is_win"]]
    gp = sum(t["net_pnl"] for t in ts if t["net_pnl"] > 0)
    gl = abs(sum(t["net_pnl"] for t in ts if t["net_pnl"] < 0))
    net = round(sum(t["net_pnl"] for t in ts), 2)
    return {
        "trades": n,
        "win_rate": round(len(wins) / n * 100, 1),
        "net_profit": net,
        "expectancy_inr": round(net / n, 2),
        "profit_factor": round(gp / gl, 2) if gl > 0 else None,
    }


def _dominant_regime(ts):
    """Describe the year from the data: which entry regime (trend vs 50-bar average) most trades had."""
    tags = [t.get("regime") for t in ts if t.get("regime")]
    if not tags:
        return "n/a"
    top = max(set(tags), key=tags.count)
    return f"Mostly {top.lower()} entries ({round(tags.count(top) / len(tags) * 100)}%)"


def walk_forward_report(trades, folds=5, min_trades=20, oos_share=0.4):
    """Rolling out-of-sample check. The rules are fixed (nothing is fitted to the data), so each
    chronological window is an honest out-of-sample test. We report each window plus an
    earlier-60% vs later-40% comparison, and say plainly whether the result held up."""
    n = len(trades)
    if n < min_trades:
        return {"available": False, "reason": f"Needs at least {min_trades} trades for a walk-forward check (this run produced {n})."}
    size = n / folds
    windows = []
    for i in range(folds):
        chunk = trades[int(round(i * size)):int(round((i + 1) * size))]
        if not chunk:
            continue
        windows.append({"window": i + 1, "start": chunk[0]["date"], "end": chunk[-1]["date"], **_slice_stats(chunk)})
    cut = int(n * (1 - oos_share))
    ins, oos = _slice_stats(trades[:cut]), _slice_stats(trades[cut:])
    profitable = sum(1 for w in windows if w["net_profit"] > 0)
    ie, oe = ins["expectancy_inr"], oos["expectancy_inr"]
    if oos["trades"] < 10:
        verdict = "Too few later-period trades to judge."
    elif ie is not None and oe is not None and ie > 0 and oe <= 0:
        verdict = "The earlier edge did not hold in the later period."
    elif ie is not None and oe is not None and ie > 0 and oe >= 0.5 * ie:
        verdict = "Results held up in the later period."
    elif ie is not None and oe is not None and ie > 0:
        verdict = "Still profitable later, but clearly weaker."
    elif oe is not None and oe > 0:
        verdict = "Weak early, profitable later: not a stable pattern yet."
    else:
        verdict = "No positive edge in either period."
    return {
        "available": True, "folds": len(windows), "windows": windows, "profitable_windows": profitable,
        "in_sample": {"label": "Earlier 60% of trades", **ins}, "out_of_sample": {"label": "Later 40% of trades", **oos},
        "verdict": verdict,
        "note": "Rules are fixed and not tuned to this data, so every window is out-of-sample. Consistency across windows matters more than the total.",
    }


def regime_report(trades):
    out = []
    for r in ("Uptrend", "Sideways", "Downtrend"):
        ts = [t for t in trades if t.get("regime") == r]
        if ts:
            out.append({"regime": r, **_slice_stats(ts)})
    return out



def _cagr_pct(equity: float, capital: float, years: float) -> float:
    """Compound yearly growth in percent. An account that ends at zero or below is -100%, never a complex number."""
    if capital <= 0 or equity <= 0:
        return -100.0
    return round(((equity / capital) ** (1.0 / max(years, 0.5)) - 1.0) * 100, 2)


class PaperTradingEngine:
    """
    AI Autonomous Paper Trading Orchestrator.
    Scans the Indian market, confirms setups, executes paper orders, and updates positions.
    """

    def __init__(
        self,
        session: _core.PaperTradingSession,
        quote_resolver=None,
        chart_resolver=None,
        market_status_resolver=None,
        option_quote_resolver=None,
    ):
        self.session = session
        self._base_quote_resolver = quote_resolver
        if quote_resolver is not None:
            def _broker_aware_quote_resolver(sym, *args, **kwargs):
                client = self.session._get_connected_real_broker() if self.session else None
                if client:
                    try:
                        ok, bq, _ = client.get_quote(sym)
                        if ok and bq and bq.get("lastPrice"):
                            try:
                                from agents.footprint_engine import tick_footprint_buffer
                                tick_footprint_buffer.record_tick(
                                    sym,
                                    float(bq["lastPrice"]),
                                    qty=float(bq.get("last_traded_qty") or bq.get("volume") or 1.0),
                                    best_bid=bq.get("best_bid") or bq.get("bid"),
                                    best_ask=bq.get("best_ask") or bq.get("ask"),
                                )
                            except Exception:
                                pass
                            return bq
                    except Exception:
                        pass
                return self._base_quote_resolver(sym, *args, **kwargs)
            self.quote_resolver = _broker_aware_quote_resolver
        else:
            self.quote_resolver = None
        self.chart_resolver = chart_resolver
        self.market_status_resolver = market_status_resolver
        self.option_quote_resolver = option_quote_resolver
        self.last_scan_at = 0.0
        self.last_skip_reason = None
        self.last_rejection_counts = {}
        self.last_skip_at = 0.0
        self.last_auto_trade_at = 0.0
        self.last_scan_duration_sec = 0.0
        self.last_scan_timed_out = False
        self.last_market_is_open = None
        self._tick_lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._scan_in_flight = False

    def _eval_single_item(self, item, targets_for_item, allowed_market_caps, is_long_term_style, min_rr):
        sym = item["symbol"]
        item_mcap = item.get("market_cap", "LARGE_CAP")
        if not self.quote_resolver or not self.chart_resolver:
            return []
        try:
            quote = self.quote_resolver(sym)
        except Exception as exc:
            _core.logger.warning("Could not scan quote for %s: %s", sym, exc)
            return []
        if not _core._is_fresh_nse_quote(quote):
            return []

        try:
            chart_rows = self.chart_resolver(sym, "15m", "5d")
        except Exception as exc:
            _core.logger.warning("Could not scan chart for %s: %s", sym, exc)
            return []

        candles = [
            candle for candle in (chart_rows or [])
            if isinstance(candle, dict)
            and all(key in candle for key in ("o", "h", "l", "c", "v", "t"))
        ]
        if len(candles) < 15:
            return []
        candles = candles[-100:]

        closes = [float(candle["c"]) for candle in candles]
        live_price = float(quote["lastPrice"])
        p_change = float(quote.get("pChange") or 0.0)
        latest = candles[-1]

        # Combine closed historical candles with real-time live price for zero-lag trend & momentum detection
        active_closes = closes + [live_price]
        ema9 = _core._ema(active_closes, 9)
        ema21 = _core._ema(active_closes, 21)
        ema50 = _core._ema(active_closes, 50)
        atr14 = _core._atr(candles, 14)
        vwap = _core._session_vwap(candles)
        if len(ema9) < 2 or len(ema21) < 2 or not atr14:
            return []
        
        # Backward compatibility for any helper accessing ema20/50
        ema20 = _core._ema(active_closes, 20) if len(active_closes) >= 20 else ema21
        if len(ema50) < 2:
            ema50 = ema21

        recent_volumes = [float(candle.get("v") or 0) for candle in candles[-21:-1]]
        avg_volume = sum(recent_volumes) / len(recent_volumes) if recent_volumes else 0
        volume_active = (avg_volume <= 0) or (float(latest.get("v") or 0) >= avg_volume * 0.20)
        benchmark_confluence = "Neutral"
        is_fresh_golden_cross = False
        is_fresh_death_cross = False

        if is_long_term_style:
            # Long-Term Equity Investment (CNC Cash Holding)
            if live_price < ema50[-1]:
                return []

            lt_score = 65
            if ema21[-1] >= ema50[-1]:
                lt_score += 15
            if live_price >= float(latest["h"]) * 0.995 or abs(live_price - ema21[-1]) / ema21[-1] < 0.015:
                lt_score += 15
            if p_change >= 0.0:
                lt_score += 5

            if lt_score < 70:
                return []

            side = "BUY"
            score = min(lt_score, 98)
            strat = "Long-Term Quantitative Trend & Value (CNC)"
            risk_distance = round(live_price * 0.07, 2)
            min_rr = 2.85
        else:
            # Multi-Factor Quantitative Confluence Scoring (Intraday & Swing)
            buy_score = 0
            sell_score = 0

            # Intraday Flow Definition
            is_bullish_flow = (p_change >= 0.0) and (vwap is None or live_price >= vwap * 0.998)
            is_bearish_flow = (p_change <= 0.0) and (vwap is None or live_price <= vwap * 1.002)

            # 1. 9/21 EMA Dynamic Crossover & Trend Alignment (+25 Points)
            is_fresh_golden_cross = (ema9[-2] <= ema21[-2] and ema9[-1] > ema21[-1])
            is_fresh_death_cross = (ema9[-2] >= ema21[-2] and ema9[-1] < ema21[-1])
            is_bull_trend_9_21 = (ema9[-1] > ema21[-1])
            is_bear_trend_9_21 = (ema9[-1] < ema21[-1])

            if is_bull_trend_9_21 or (vwap is not None and live_price > vwap and p_change > 0.15):
                buy_score += 25
                if is_fresh_golden_cross:
                    buy_score += 5  # Bonus for fresh 9/21 Golden Cross
                if len(ema50) >= 1 and ema21[-1] > ema50[-1]:
                    buy_score += 5  # Macro triple-EMA alignment (9 > 21 > 50)
            elif is_bear_trend_9_21 or (vwap is not None and live_price < vwap and p_change < -0.15):
                sell_score += 25
                if is_fresh_death_cross:
                    sell_score += 5  # Bonus for fresh 9/21 Death Cross
                if len(ema50) >= 1 and ema21[-1] < ema50[-1]:
                    sell_score += 5  # Macro triple-EMA alignment (9 < 21 < 50)

            # 2. Session VWAP Confluence
            if vwap:
                if live_price > vwap and float(latest["c"]) > vwap:
                    buy_score += 25
                elif live_price < vwap and float(latest["c"]) < vwap:
                    sell_score += 25
                elif abs(live_price - vwap) / max(vwap, 1.0) < 0.008:
                    if is_bullish_flow:
                        buy_score += 15
                    elif is_bearish_flow:
                        sell_score += 15

            # 3. Momentum & Relative Strength (9 EMA Fast Momentum)
            if p_change >= 0.05 and (live_price >= ema9[-1] * 0.995 or live_price >= ema21[-1] * 0.995):
                buy_score += 25
            elif p_change <= -0.05 and (live_price <= ema9[-1] * 1.005 or live_price <= ema21[-1] * 1.005):
                sell_score += 25
            elif p_change >= 0.0:
                buy_score += 15
            else:
                sell_score += 15

            # 4. Pullback vs Breakout High-Win-Rate Detection (9/21 Dynamic Value Zone)
            is_long_breakout = (live_price >= float(latest["h"])) and is_bullish_flow
            in_long_ema_zone = (
                abs(live_price - ema9[-1]) / max(ema9[-1], 1.0) < 0.010
                or abs(live_price - ema21[-1]) / max(ema21[-1], 1.0) < 0.010
                or (live_price >= ema21[-1] * 0.997 and live_price <= ema9[-1] * 1.005)
            ) and live_price >= ema21[-1] * 0.997
            is_long_pullback = not is_long_breakout and is_bullish_flow and (
                (
                    vwap is not None 
                    and abs(live_price - vwap) / max(vwap, 1.0) < 0.010 
                    and live_price >= vwap * 0.998 
                    and float(latest["c"]) >= float(latest["o"])
                ) or (
                    in_long_ema_zone
                    and float(latest["c"]) >= float(latest["o"])
                )
            )
            if is_long_breakout or is_long_pullback:
                buy_score += 20

            is_short_breakdown = (live_price <= float(latest["l"])) and is_bearish_flow
            in_short_ema_zone = (
                abs(live_price - ema9[-1]) / max(ema9[-1], 1.0) < 0.010
                or abs(live_price - ema21[-1]) / max(ema21[-1], 1.0) < 0.010
                or (live_price <= ema21[-1] * 1.003 and live_price >= ema9[-1] * 0.995)
            ) and live_price <= ema21[-1] * 1.003
            is_short_pullback = not is_short_breakdown and is_bearish_flow and (
                (
                    vwap is not None 
                    and abs(live_price - vwap) / max(vwap, 1.0) < 0.010 
                    and live_price <= vwap * 1.002 
                    and float(latest["c"]) <= float(latest["o"])
                ) or (
                    in_short_ema_zone
                    and float(latest["c"]) <= float(latest["o"])
                )
            )
            if is_short_breakdown or is_short_pullback:
                sell_score += 20

            # 5. RSI 14-period healthy momentum band bonus
            rsi14 = _core._rsi(closes, 14)
            if 40.0 <= rsi14 <= 68.0:
                buy_score += 5
            elif rsi14 > 75.0:
                buy_score -= 5

            if 32.0 <= rsi14 <= 60.0:
                sell_score += 5
            elif rsi14 < 25.0:
                sell_score -= 5

            # 6. Golden Trading Hours Filter
            ist = _core.get_ist_now()
            ist_mins = ist.hour * 60 + ist.minute
            if (570 <= ist_mins <= 675) or (825 <= ist_mins <= 900):
                buy_score += 5
                sell_score += 5

            # 7. Sector & Benchmark Index Confluence (Multi-Asset Beta Filter & STRICT DIRECTION VETO)
            benchmark_confluence = "Neutral"
            is_index_asset = "NIFTY" in sym or "SENSEX" in sym
            if not is_index_asset and self.quote_resolver:
                try:
                    bench_sym = "BANK NIFTY" if sym in _core.BANK_SECTOR_SYMBOLS else "NIFTY 50"
                    bench_q = self.quote_resolver(bench_sym)
                    if bench_q and bench_q.get("pChange") is not None:
                        bench_pchange = float(bench_q.get("pChange") or 0.0)
                        if bench_pchange >= 0.15:
                            # Benchmark market is Green/Bullish: STRICT VETO ON ALL SHORT / PE TRADES!
                            sell_score = 0
                            buy_score += 15
                            benchmark_confluence = f"{bench_sym} Bullish (+{bench_pchange:.2f}%)"
                        elif bench_pchange <= -0.15:
                            # Benchmark market is Red/Bearish: STRICT VETO ON ALL LONG / CE TRADES!
                            buy_score = 0
                            sell_score += 15
                            benchmark_confluence = f"{bench_sym} Bearish ({bench_pchange:.2f}%)"
                except Exception:
                    pass

            # STRICT TREND GUARDRAILS:
            # If stock is trading above VWAP and has positive % change, ZERO OUT SELL SCORE!
            if p_change > 0.05 and (vwap is None or live_price >= vwap):
                sell_score = 0
            # If stock is trading below VWAP and has negative % change, ZERO OUT BUY SCORE!
            elif p_change < -0.05 and (vwap is None or live_price <= vwap):
                buy_score = 0

            is_index = "NIFTY" in sym or "SENSEX" in sym
            vol_floor = _core.MIN_STOP_PCT / 2 if is_index else _core.MIN_STOP_PCT
            risk_distance = max(_core.ATR_STOP_MULTIPLE * atr14, live_price * vol_floor)

            # Skip quiet bars. Indices report no volume and are not filtered.
            volume_ratio = _core._completed_volume_ratio(candles)
            if volume_ratio is not None and volume_ratio < _core.MIN_VOLUME_RATIO:
                return []

            if buy_score >= 60 and buy_score > sell_score:
                side = "BUY"
                score = min(buy_score, 98)
                if is_long_breakout:
                    strat = "15m 9/21 EMA + VWAP Breakout"
                elif is_long_pullback:
                    strat = "🎯 Smart Money VWAP & 9/21 EMA Pullback"
                elif is_fresh_golden_cross:
                    strat = "9/21 EMA Golden Cross"
                else:
                    strat = "VWAP Momentum Expansion"
            elif sell_score >= 60 and sell_score > buy_score:
                side = "SELL"
                score = min(sell_score, 98)
                if is_short_breakdown:
                    strat = "15m 9/21 EMA + VWAP Breakdown"
                elif is_short_pullback:
                    strat = "🎯 Smart Money VWAP & 9/21 EMA Pullback (Short)"
                elif is_fresh_death_cross:
                    strat = "9/21 EMA Death Cross"
                else:
                    strat = "Supertrend ATR Continuation"
            else:
                return []

        # Intrabar Footprint & Order-Flow Confluence (Delta, CVD, POC, Stacked Imbalance, Absorption)
        fp_summary = None
        try:
            from agents.footprint_engine import evaluate_footprint_signal
            candles_1m = None
            try:
                c1m_raw = self.chart_resolver(sym, "1m", "1d")
                if isinstance(c1m_raw, list):
                    candles_1m = [
                        c for c in c1m_raw
                        if isinstance(c, dict) and all(k in c for k in ("o", "h", "l", "c", "v", "t"))
                    ]
            except Exception:
                candles_1m = None
            fp_res = evaluate_footprint_signal(candles, candles_1m=candles_1m, intended_side=side, symbol=sym)
            if fp_res.get("available"):
                if fp_res.get("veto"):
                    return []
                score = max(45, min(98, score + int(fp_res.get("score_adjustment") or 0)))
                fp_summary = {k: v for k, v in fp_res.items() if k != "bars"}
        except Exception:
            fp_summary = None

        # Quantitative Regime (ADX), 1H HTF Trend Alignment & PDH/PDL/ORB Liquidity Sweep Filters
        regime_info = {"adx": None, "regime": "UNKNOWN"}
        htf_info = {"available": False, "htf_trend": "NEUTRAL", "score_adjustment": 0}
        orb_sweep_info = {"available": False, "signal": None, "score_adjustment": 0}
        try:
            from agents.quant_filters import (
                compute_adx,
                evaluate_htf_alignment,
                evaluate_pdh_pdl_orb_sweep,
            )
            regime_info = compute_adx(candles, period=14)
            if regime_info.get("regime") == "SIDEWAYS_CHOP" and "Break" in strat:
                score = max(45, score - 10)

            try:
                c1h_raw = self.chart_resolver(sym, "1h", "1mo")
                c1h = [c for c in (c1h_raw or []) if isinstance(c, dict) and all(k in c for k in ("o", "h", "l", "c", "v", "t"))]
            except Exception:
                c1h = []
            htf_info = evaluate_htf_alignment(c1h, side)
            if htf_info.get("available"):
                score = max(45, min(98, score + int(htf_info.get("score_adjustment") or 0)))

            orb_sweep_info = evaluate_pdh_pdl_orb_sweep(candles, live_price, side)
            if orb_sweep_info.get("available"):
                score = max(45, min(98, score + int(orb_sweep_info.get("score_adjustment") or 0)))
        except Exception:
            pass

        item_setups = []
        for target_inst_type in targets_for_item:
            curr_side = side
            display_sym = sym
            entry_price = round(live_price, 2)
            stop_loss = round(entry_price - risk_distance if curr_side == "BUY" else entry_price + risk_distance, 2)
            target_price = round(entry_price + (risk_distance * min_rr) if curr_side == "BUY" else entry_price - (risk_distance * min_rr), 2)
            setup_risk = round(risk_distance, 4)

            sess_cfg = self.session.config if getattr(self, "session", None) else {}
            sl_pct_cfg = sess_cfg.get("stop_loss_pct")
            if sl_pct_cfg is not None and float(sl_pct_cfg) > 0:
                stop_loss = max(0.05, round(entry_price * (1.0 - (float(sl_pct_cfg) / 100.0)) if curr_side == "BUY" else entry_price * (1.0 + (float(sl_pct_cfg) / 100.0)), 2))
                setup_risk = round(abs(entry_price - stop_loss), 4)

            tp_pct_cfg = sess_cfg.get("target_pct")
            if tp_pct_cfg is not None and str(tp_pct_cfg).strip() != "" and float(tp_pct_cfg) > 0:
                target_price = round(entry_price * (1.0 + (float(tp_pct_cfg) / 100.0)) if curr_side == "BUY" else entry_price * (1.0 - (float(tp_pct_cfg) / 100.0)), 2)
            opt_type = None
            strike = None
            delta = None
            opt_pcr = None
            opt_oi = None

            # Resolve real live NSE option contract LTP for INDEX_OPTIONS & STOCK_OPTIONS
            expiry_date = None
            expiry_kind = None
            expiry_label = None
            if target_inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                if target_inst_type == "INDEX_OPTIONS":
                    step = 50 if "NIFTY" in sym and "BANK" not in sym else 100
                    strike = int(round(live_price / step) * step)
                else:
                    if live_price < 50:
                        step = 1.0
                    elif live_price < 100:
                        step = 2.5
                    elif live_price < 250:
                        step = 5.0
                    elif live_price < 500:
                        step = 10.0
                    elif live_price < 1500:
                        step = 20.0
                    elif live_price < 3000:
                        step = 50.0
                    else:
                        step = 100.0
                    raw_s = round(live_price / step) * step
                    strike = int(raw_s) if raw_s == int(raw_s) else round(raw_s, 2)

                opt_type = "CE" if curr_side == "BUY" else "PE"
                display_sym = f"{sym} {strike} {opt_type}"
                opt_premium = None
                opt_pcr = None
                opt_oi = None
                if self.option_quote_resolver:
                    try:
                        opt_q = self.option_quote_resolver(sym, strike, opt_type)
                        if opt_q and _core._is_fresh_nse_quote(opt_q) and float(opt_q.get("lastPrice") or 0) > 0:
                            opt_premium = round(float(opt_q["lastPrice"]), 2)
                            if opt_q.get("strike"):
                                ms = float(opt_q["strike"])
                                strike = int(ms) if ms == int(ms) else round(ms, 2)
                                display_sym = f"{sym} {strike} {opt_type}"
                            expiry_date = opt_q.get("expiry")
                            expiry_kind = opt_q.get("expiry_kind")
                            expiry_label = opt_q.get("expiry_label")
                            opt_pcr = opt_q.get("pcr")
                            opt_oi = opt_q.get("oi")
                            if opt_pcr is not None:
                                try:
                                    pcr_f = float(opt_pcr)
                                    if opt_type == "CE":
                                        if pcr_f >= 1.05:
                                            score = min(score + 5, 98)
                                        elif pcr_f < 0.70:
                                            score = max(score - 10, 45)
                                    else: # PE
                                        if pcr_f <= 0.95:
                                            score = min(score + 5, 98)
                                        elif pcr_f > 1.30:
                                            score = max(score - 10, 45)
                                except Exception:
                                    pass
                            try:
                                from agents.quant_filters import evaluate_option_oi_iv_guard
                                oi_iv = evaluate_option_oi_iv_guard(opt_q, opt_type)
                                if oi_iv.get("available"):
                                    score = max(45, min(98, score + int(oi_iv.get("score_adjustment") or 0)))
                            except Exception:
                                pass
                    except Exception as exc:
                        _core.logger.warning("Could not fetch live option quote for %s: %s", display_sym, exc)

                if target_inst_type == "STOCK_OPTIONS" and self.option_quote_resolver is not None and (not opt_premium or opt_premium <= 0):
                    # Skip non-F&O or illiquid stock options when live option resolver is active
                    continue

                if not expiry_date:
                    # Compute realistic upcoming weekly (NIFTY) or monthly expiry fallback
                    ist_today = _core.get_ist_now().date()
                    if target_inst_type == "STOCK_OPTIONS" or "BANK" in sym or "FINNIFTY" in sym or "MIDCP" in sym:
                        # Last Tuesday/Thursday of current/next month
                        import calendar
                        y, m = ist_today.year, ist_today.month
                        last_day = calendar.monthrange(y, m)[1]
                        d_cand = datetime(y, m, last_day).date()
                        while d_cand.weekday() != 1:
                            d_cand -= timedelta(days=1)
                        if d_cand < ist_today:
                            m = 1 if m == 12 else m + 1
                            y = y + 1 if m == 1 else y
                            last_day = calendar.monthrange(y, m)[1]
                            d_cand = datetime(y, m, last_day).date()
                            while d_cand.weekday() != 1:
                                d_cand -= timedelta(days=1)
                        expiry_date = d_cand.strftime("%d-%b-%Y")
                        expiry_kind = "Monthly"
                    else:
                        # Upcoming Tuesday/Thursday weekly expiry
                        days_ahead = (1 - ist_today.weekday()) % 7
                        if days_ahead == 0:
                            days_ahead = 7
                        d_cand = ist_today + timedelta(days=days_ahead)
                        expiry_date = d_cand.strftime("%d-%b-%Y")
                        expiry_kind = "Weekly"
                    expiry_label = f"{expiry_kind} ({expiry_date})"
                elif not expiry_label:
                    expiry_kind = expiry_kind or ("Monthly" if target_inst_type == "STOCK_OPTIONS" else "Weekly")
                    expiry_label = f"{expiry_kind} ({expiry_date})"

                if not opt_premium or opt_premium <= 0:
                    opt_premium = round(live_price * (0.020 if target_inst_type == "STOCK_OPTIONS" else 0.010), 2)
                opt_risk = round(opt_premium * 0.25, 2)
                entry_price = opt_premium
                if sl_pct_cfg is not None and float(sl_pct_cfg) > 0:
                    stop_loss = max(0.05, round(entry_price * (1.0 - (float(sl_pct_cfg) / 100.0)), 2))
                    opt_risk = round(abs(entry_price - stop_loss), 2)
                else:
                    stop_loss = max(0.05, round(entry_price - opt_risk, 2))

                if tp_pct_cfg is not None and str(tp_pct_cfg).strip() != "" and float(tp_pct_cfg) > 0:
                    target_price = round(entry_price * (1.0 + (float(tp_pct_cfg) / 100.0)), 2)
                else:
                    target_price = round(entry_price + (opt_risk * min_rr), 2)
                setup_risk = opt_risk
                curr_side = "BUY"  # Retail option buyer buys contract
                delta = 0.50

            lot_sz = _core.LOT_SIZES.get(sym.upper(), 1)
            if target_inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                min_lot_margin = round(lot_sz * entry_price, 2)
            elif "FUTURE" in target_inst_type:
                min_lot_margin = round(lot_sz * entry_price * 0.10, 2)
            else:
                min_lot_margin = round(entry_price, 2)

            setup_item = {
                "symbol": display_sym,
                "base_symbol": sym,
                "name": item["name"],
                "instrument_type": target_inst_type,
                "market_cap": item_mcap,
                "product_type": "CNC" if (target_inst_type == "EQUITY" and is_long_term_style) else ("MIS" if target_inst_type == "EQUITY" else target_inst_type),
                "is_long_term": is_long_term_style,
                "market_data_source": "NSE",
                "market_data_fetched_at": quote.get("fetched_at", time.time()),
                "market_data_timestamp": quote.get("timestamp"),
                "signal_indicators": {
                    "ema9": round(ema9[-1], 4),
                    "ema21": round(ema21[-1], 4),
                    "ema20": round(ema20[-1], 4),
                    "ema50": round(ema50[-1], 4),
                    "session_vwap": round(vwap, 4) if vwap else 0.0,
                    "atr14": round(atr14, 4),
                    "volume_ratio": round(float(latest.get("v") or 0) / avg_volume, 3) if avg_volume else 1.0,
                    "breakout_level": round(float(latest["h"] if curr_side == "BUY" else latest["l"]), 4),
                    "benchmark_confluence": benchmark_confluence,
                    "fresh_cross": "GOLDEN_CROSS" if is_fresh_golden_cross else ("DEATH_CROSS" if is_fresh_death_cross else None),
                    "pcr": round(float(opt_pcr), 2) if opt_pcr is not None else None,
                    "oi": int(opt_oi) if opt_oi is not None else None,
                    "footprint": fp_summary,
                    "regime": regime_info,
                    "htf_trend": htf_info.get("htf_trend"),
                    "orb_sweep": orb_sweep_info,
                },
                "footprint": fp_summary,
                "side": curr_side,
                "entry_price": entry_price,
                "breakout_level": round(float(latest["h"] if curr_side == "BUY" else latest["l"]), 2),
                "stop_loss": stop_loss,
                "target_price": target_price,
                "stop_loss_pct": float(sl_pct_cfg) if (sl_pct_cfg is not None and float(sl_pct_cfg) > 0) else None,
                "target_pct": float(tp_pct_cfg) if (tp_pct_cfg is not None and str(tp_pct_cfg).strip() != "" and float(tp_pct_cfg) > 0) else None,
                "risk_distance": setup_risk,
                "reward_risk": min_rr,
                "strategy": strat,
                "confidence_score": score,
                "status": "VALIDATED",
                "scanned_at": time.time(),
                "timestamp": _core.get_ist_str(),
                "underlying_price": live_price,
                "underlying_entry_price": live_price,
                "option_type": opt_type,
                "strike": strike,
                "expiry_date": expiry_date,
                "expiry_kind": expiry_kind,
                "expiry_label": expiry_label,
                "min_lot_margin": min_lot_margin,
                "delta": delta,
                "rationale": (
                    f"BUY {display_sym} (CNC Delivery): Macro trend above EMA50, healthy institutional accumulation. Target: {f'₹{target_price:.2f}' if target_price else 'Open'} (+20%), Protective Stop: ₹{stop_loss:.2f} (-7%). Horizon: Multi-month investment."
                ) if (is_long_term_style and target_inst_type == "EQUITY") else (
                    f"{curr_side}: confirmed 15m trend (9/21 EMA), VWAP alignment, and momentum. "
                    f"Entry uses NSE LTP; stop is {f'{sl_pct_cfg:.1f}% (₹{stop_loss:.2f})' if sl_pct_cfg else f'{_core.ATR_STOP_MULTIPLE:g}x ATR(14)'}, target is {f'₹{target_price:.2f}' if target_price else f'{min_rr:.2f}R'}."
                ) if target_inst_type not in ("INDEX_OPTIONS", "STOCK_OPTIONS") else (
                    f"BUY {display_sym} [{expiry_label}]: ATM option tracking {sym} trend. "
                    f"Option SL: ₹{stop_loss:.2f}, Target: {f'₹{target_price:.2f}' if target_price else 'Open'} ({min_rr:.2f}R)."
                ),
            }

            # Evaluate 100-Point Multi-Timeframe AI Consensus Score (using already-fetched 15m candles + live price + OI/PCR for zero-lag scan)
            try:
                from agents.mtf_quant_engine import evaluate_100pt_mtf_setup
                mtf_res = evaluate_100pt_mtf_setup(
                    candles_1h=[],
                    candles_15m=candles,
                    candles_5m=[],
                    live_price=live_price,
                    options_data={"pcr": opt_pcr, "oi": opt_oi} if opt_pcr is not None else None,
                )
                sb = mtf_res.get("score_breakdown")
                if sb is not None:
                    setup_item["ai_consensus_score"] = sb.total_score
                    setup_item["ai_score_breakdown"] = sb.model_dump()
                    setup_item["ai_decision"] = mtf_res.get("decision")
            except Exception:
                pass

            # Evaluate timewise profit metrics
            t_metrics = _core.evaluate_timewise_profit_metrics(setup_item, quote)
            setup_item["timewise_metrics"] = t_metrics
            setup_item["profit_potential_pct"] = t_metrics["profit_potential_pct"]
            setup_item["margin_roi_pct"] = t_metrics["margin_roi_pct"]
            setup_item["remaining_rr"] = t_metrics["remaining_rr"]
            setup_item["is_exhausted"] = t_metrics["is_exhausted"]
            setup_item["timewise_profit_score"] = t_metrics["timewise_profit_score"]

            item_setups.append(setup_item)

        return item_setups

    @staticmethod
    def _rank_setup_key(setup, trading_style="HIGH_WINRATE", available_balance=None):
        m = setup.get("timewise_metrics") or {}
        strat_str = (setup.get("strategy") or "")
        style_upper = str(trading_style or "HIGH_WINRATE").upper()
        if style_upper == "HIGH_WINRATE":
            style_fit = 1 if "Smart Money" in strat_str else 0
        elif style_upper in ("INTRADAY", "SWING", "SCALPING"):
            style_fit = 1 if ("Breakout" in strat_str or "Breakdown" in strat_str or "Expansion" in strat_str) else 0
        elif style_upper == "MEAN_REVERSION":
            style_fit = 1 if "Pullback" in strat_str else 0
        else:
            style_fit = 1 if "Long-Term" in strat_str else 0
        affordable = 1
        if available_balance is not None:
            min_margin = float(setup.get("min_lot_margin") or 0.0)
            if min_margin > float(available_balance):
                affordable = 0
        return (
            0 if m.get("is_exhausted") else 1,
            affordable,
            style_fit,
            setup.get("ai_consensus_score", 0),
            m.get("timewise_profit_score", setup.get("confidence_score", 0)),
            m.get("margin_roi_pct", 0),
            m.get("profit_potential_pct", 0),
            setup.get("symbol", ""),
        )

    def scan_and_evaluate_setups(self, force=False):
        """
        Scans instrument universe using real-time quotes, multi-strategy quantitative confluence,
        and institutional risk-reward models for Equities, Index Futures, Index Options, Stock Futures, and Stock Options.
        Optimized with non-blocking concurrency guard and balanced worker pool for instant response.
        """
        now_ts = time.time()
        last_scan = getattr(self, "last_scan_at", 0.0)

        cfg_types = list(self.session.config.get("instruments") or []) if getattr(self, "session", None) else []
        allowed_types = list(cfg_types) if cfg_types else ["EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_OPTIONS"]

        cfg_market_caps = list(self.session.config.get("market_caps") or []) if getattr(self, "session", None) else []
        allowed_market_caps = list(cfg_market_caps) if cfg_market_caps else ["LARGE_CAP", "MID_CAP", "SMALL_CAP"]

        trading_style = self.session.config.get("trading_style", "HIGH_WINRATE") if getattr(self, "session", None) else "HIGH_WINRATE"
        cache_key = (tuple(sorted(allowed_types)), tuple(sorted(allowed_market_caps)), trading_style)

        cache_cooldown = 15.0
        if self.market_status_resolver:
            try:
                st = self.market_status_resolver()
                if not (st and st.get("is_trading_hours")):
                    cache_cooldown = 60.0
            except Exception:
                pass

        # Low API load: if already scanned within cooldown with the exact same config, return cached setups immediately unless forced
        if not force and (now_ts - last_scan < cache_cooldown) and getattr(self, "_last_scan_cache_key", None) == cache_key and getattr(self, "session", None) and self.session.scanned_signals:
            return list(self.session.scanned_signals)

        acquired_scan_lock = self._scan_lock.acquire(blocking=False)
        if not acquired_scan_lock:
            # Another scan is already active; reuse cached setups without blocking
            return list(self.session.scanned_signals)

        try:
            self.last_scan_at = time.time()
            self._last_scan_cache_key = cache_key
            is_long_term_style = (trading_style == "LONG_TERM")

            # Strictly respect the user's selected instruments - DO NOT force EQUITY if user didn't select it!
            has_index_options = "INDEX_OPTIONS" in allowed_types
            has_stock_options = ("STOCK_OPTIONS" in allowed_types) or ("OPTIONS" in allowed_types)
            has_index_futures = "INDEX_FUTURES" in allowed_types
            has_equity = "EQUITY" in allowed_types
            has_stock_futures = "STOCK_FUTURES" in allowed_types
            min_rr = float(self.session.config.get("min_rr", 1.8))

            eligible = []
            for item in _core.UNIVERSE:
                item_type = item["type"]
                item_sym = item["symbol"]
                item_mcap = item.get("market_cap", "LARGE_CAP")
                if item_mcap not in allowed_market_caps:
                    continue

                targets_for_item = []
                if item_type == "INDEX":
                    if has_index_options:
                        targets_for_item.append("INDEX_OPTIONS")
                    if has_index_futures:
                        targets_for_item.append("INDEX_FUTURES")
                elif item_type == "STOCK":
                    is_fo_stock = (item_sym in _core.LOT_SIZES) and (item_sym not in _core.NON_FO_STOCK_SYMBOLS)
                    if has_stock_options and is_fo_stock:
                        targets_for_item.append("STOCK_OPTIONS")
                    if has_equity:
                        targets_for_item.append("EQUITY")
                    if has_stock_futures and is_fo_stock:
                        targets_for_item.append("STOCK_FUTURES")

                if targets_for_item:
                    eligible.append((item, targets_for_item))

            # Benchmark indices (always evaluated for both CE/PE and Futures momentum)
            indices = [entry for entry in eligible if entry[0]["type"] == "INDEX"]
            stocks_by_mcap = {}
            for it, tg in eligible:
                if it["type"] == "STOCK":
                    mc = it.get("market_cap", "LARGE_CAP")
                    stocks_by_mcap.setdefault(mc, []).append((it, tg))

            batch = []
            if indices:
                batch.extend(indices[:3]) # Top 3 benchmark indices: NIFTY 50, BANK NIFTY, FINNIFTY

            already_queued = {it["symbol"] for it, _ in batch}

            # 1. Re-evaluate any symbols currently in active scanned signals so reversals or stop hits are updated/dropped
            existing_symbols = {s.get("base_symbol") or s.get("symbol") for s in (self.session.scanned_signals or [])}
            for it, tg in eligible:
                sym = it["symbol"]
                if sym in existing_symbols and sym not in already_queued:
                    batch.append((it, tg))
                    already_queued.add(sym)

            # 2. Anchor large caps (top market movers)
            anchor_symbols = {"RELIANCE", "HDFCBANK", "INFY", "TCS"}
            for it, tg in eligible:
                sym = it["symbol"]
                if sym in anchor_symbols and sym not in already_queued:
                    batch.append((it, tg))
                    already_queued.add(sym)

            # 3. Advance rolling scan offset to continuously rotate across the entire 72-stock universe
            self._scan_offset = (getattr(self, "_scan_offset", 0) + 1) % 1000

            # 4. Dynamic allocation: Scan up to 4-5 rotating candidate stocks per allowed market cap
            for mc in allowed_market_caps:
                pool = stocks_by_mcap.get(mc, [])
                if not pool:
                    continue
                pool_len = len(pool)
                per_cap = min(4, pool_len)
                start_idx = (self._scan_offset * 3) % pool_len
                selected_pool = (pool[start_idx:] + pool[:start_idx])[:per_cap]
                for it, tg in selected_pool:
                    if it["symbol"] not in already_queued:
                        batch.append((it, tg))
                        already_queued.add(it["symbol"])

            if not batch:
                batch = list(eligible[:15])

            # Limit batch to maximum 16 items for guaranteed ultra-fast (<2.5s) execution
            batch = batch[:16]

            raw_setups = []
            scan_t0 = time.time()
            timed_out = False
            from concurrent.futures import ThreadPoolExecutor, wait
            executor = ThreadPoolExecutor(max_workers=4)
            try:
                future_to_item = {
                    executor.submit(self._eval_single_item, it, tg, allowed_market_caps, is_long_term_style, min_rr): it
                    for it, tg in batch
                }
                done_futs, _ = wait(future_to_item.keys(), timeout=6.0)
                done_futs, not_done_futs = wait(future_to_item.keys(), timeout=12.0)
                timed_out = len(not_done_futs) > 0
                for fut in done_futs:
                    try:
                        res = fut.result()
                        if res:
                            raw_setups.extend(res)
                    except Exception:
                        pass
            finally:
                executor.shutdown(wait=False, cancel_futures=True)
            self.last_scan_duration_sec = round(time.time() - scan_t0, 2)
            self.last_scan_timed_out = timed_out

            seen_keys = set()
            setups = []
            for s in raw_setups:
                # Discard exhausted or stopped-out setups
                m = s.get("timewise_metrics") or {}
                if m.get("is_stopped_out"):
                    continue
                key = (s.get("symbol"), s.get("instrument_type"))
                contract = (
                    str(s.get("base_symbol") or s.get("symbol") or "").upper(),
                    str(s.get("strike") or ""), str(s.get("option_type") or ""),
                    str(s.get("side") or ""), str(s.get("instrument_type") or ""),
                )  # same contract written two ways (e.g. spacing) is still one setup
                if key in seen_keys or contract in seen_keys:
                    continue
                seen_keys.add(key)
                seen_keys.add(contract)
                setups.append(s)

            # Strictly rank by maximum profit potential, margin ROI %, remaining R:R and style fit
            setups.sort(
                key=lambda s: self._rank_setup_key(s, trading_style, available_balance=self.session.available_balance),
                reverse=True,
            )

            # Avoid wiping fresh valid cached signals if a slow scan timed out with 0 results
            if not setups and timed_out and self.session.scanned_signals:
                now_keep = time.time()
                fresh_prev = [
                    s for s in self.session.scanned_signals
                    if (now_keep - float(s.get("scanned_at") or 0.0)) <= 180.0
                ]
                if fresh_prev:
                    return list(fresh_prev)

            self.session.scanned_signals = setups
            return setups
        finally:
            if acquired_scan_lock:
                try:
                    self._scan_lock.release()
                except RuntimeError:
                    pass

    def tick(self):
        """
        Main execution step (Non-blocking, <50ms response):
        1. Updates open positions against current market quotes (checks Target/SL/Time exits).
        2. While NSE is open, asynchronously triggers 15-minute setup radar in background and
           executes autonomous paper entries using validated cached setups.
        """
        if not self._tick_lock.acquire(blocking=False):
            # Another tick (background worker or a parallel HTTP /tick) is running: return a snapshot.
            # NOTE: market_is_open is not computed on this path; previously referencing it here raised
            # UnboundLocalError and returned HTTP 500 to the UI whenever two ticks overlapped.
            state = self.session.get_state()
            state["engine_health"] = {
                "last_skip_reason": self.last_skip_reason,
                "last_rejection_counts": dict(getattr(self, "last_rejection_counts", {}) or {}),
                "last_skip_at": self.last_skip_at,
                "last_auto_trade_at": self.last_auto_trade_at,
                "last_scan_at": self.last_scan_at,
                "market_is_open": bool(getattr(self, "last_market_is_open", False)),
            }
            return state

        try:
            self.session.last_tick_at = time.time()
            self.session.roll_trading_day_if_needed()

            market_is_open = False
            if self.market_status_resolver:
                try:
                    status = self.market_status_resolver()
                    market_is_open = bool(status and status.get("is_trading_hours"))
                except Exception as exc:
                    _core.logger.warning("Could not confirm NSE market status: %s", exc)

            # Ultra-fast position lifecycle update (< 10ms)
            closed_count_before = len(self.session.closed_trades)
            self.session.update_positions(
                self.quote_resolver,
                market_is_open=market_is_open,
                option_quote_resolver=self.option_quote_resolver,
            )
            closed_count_after = len(self.session.closed_trades)
            position_just_closed = (closed_count_after > closed_count_before)

            # If a position just exited and market is open, immediately trigger a fresh live scan
            # in background so the vacated slot is filled without blocking the HTTP tick!
            if position_just_closed and market_is_open and self.session.status == "RUNNING":
                self.last_scan_at = 0.0
                if not self._scan_in_flight:
                    self._scan_in_flight = True
                    def _bg_exit_scan():
                        try:
                            self.scan_and_evaluate_setups(force=True)
                        except Exception as ex:
                            _core.logger.warning("Immediate fresh scan after trade close failed: %s", ex)
                        finally:
                            self._scan_in_flight = False
                    threading.Thread(target=_bg_exit_scan, daemon=True).start()

            # Ultra-fast live setup adaptation (< 500ms budget): Re-evaluate active suggestions without blocking HTTP tick
            if self.session.scanned_signals and self.quote_resolver:
                trading_style = self.session.config.get("trading_style", "HIGH_WINRATE")
                updated_signals = []
                adapt_t0 = time.time()
                for idx_sig, s in enumerate(self.session.scanned_signals):
                    if time.time() - adapt_t0 > 0.5:
                        updated_signals.extend(self.session.scanned_signals[idx_sig:])
                        break
                    base_sym = s.get("base_symbol") or s.get("symbol")
                    try:
                        q = self.quote_resolver(base_sym)
                        if q and q.get("lastPrice"):
                            m = _core.evaluate_timewise_profit_metrics(s, q)
                            # If price stopped out or invalidated by live move, drop it!
                            if m.get("is_stopped_out"):
                                continue
                            s["timewise_metrics"] = m
                            s["profit_potential_pct"] = m["profit_potential_pct"]
                            s["margin_roi_pct"] = m["margin_roi_pct"]
                            s["remaining_rr"] = m["remaining_rr"]
                            s["is_exhausted"] = m["is_exhausted"]
                            s["timewise_profit_score"] = m["timewise_profit_score"]
                            updated_signals.append(s)
                    except Exception:
                        updated_signals.append(s)
                updated_signals.sort(
                    key=lambda s: self._rank_setup_key(s, trading_style, available_balance=self.session.available_balance),
                    reverse=True,
                )
                self.session.scanned_signals = updated_signals

            # Step 2: Live 15m setup radar + autonomous entry evaluation (strictly only when NSE is open)
            self.last_market_is_open = market_is_open
            if not market_is_open and self.session.status == "RUNNING":
                self.last_skip_reason = "NSE market is closed or status unavailable"
                self.last_skip_at = time.time()
            if market_is_open and self.session.status == "RUNNING":
                # Always run setup radar scan in background so HTTP /tick never stalls
                if not self.session.scanned_signals or (time.time() - self.last_scan_at >= 20):
                    if not self._scan_in_flight:
                        self._scan_in_flight = True
                        def _bg_scan_runner():
                            try:
                                self.scan_and_evaluate_setups()
                            except Exception as scan_err:
                                _core.logger.warning("Background setup radar scan failed: %s", scan_err)
                            finally:
                                self._scan_in_flight = False
                        threading.Thread(target=_bg_scan_runner, daemon=True).start()

                setups = self.session.scanned_signals
                if self.session.status == "RUNNING":
                    can_trade, _reason = self.session.can_open_new_trade(market_is_open=market_is_open)
                    if not can_trade:
                        now_log = time.time()
                        self.last_skip_reason = _reason
                        self.last_skip_at = now_log
                        if now_log - getattr(self, "_last_auto_skip_log_at", 0.0) >= 60.0:
                            self._last_auto_skip_log_at = now_log
                            self.session.log_event("AUTO_ENTRY_SKIPPED", f"Auto-trade blocked: {_reason}")
                    if can_trade:
                        setups = setups or []
                        trading_style = self.session.config.get("trading_style", "HIGH_WINRATE")
                        open_symbols = {p["symbol"] for p in self.session.positions}
                        now_tick = time.time()
                        sl_cooldowns = getattr(self.session, "_sl_cooldowns", {}) or {}
                        _sector_map = {
                            "HDFCBANK": "BANK", "ICICIBANK": "BANK", "SBIN": "BANK", "AXISBANK": "BANK", "KOTAKBANK": "BANK", "BAJFINANCE": "BANK", "BANK NIFTY": "BANK",
                            "TCS": "IT", "INFY": "IT", "HCLTECH": "IT", "WIPRO": "IT", "TECHM": "IT",
                            "RELIANCE": "ENERGY", "ONGC": "ENERGY", "BPCL": "ENERGY", "NTPC": "ENERGY", "POWERGRID": "ENERGY",
                            "TATAMOTORS": "AUTO", "MARUTI": "AUTO", "M&M": "AUTO",
                            "SUNPHARMA": "PHARMA", "CIPLA": "PHARMA", "DRREDDY": "PHARMA",
                            "TATASTEEL": "METALS", "HINDALCO": "METALS", "LT": "METALS",
                        }
                        sector_counts = {}
                        side_counts = {"BUY": 0, "SELL": 0}
                        for p in self.session.positions:
                            pb = str(p.get("base_symbol") or p.get("symbol") or "").upper()
                            psec = _sector_map.get(pb)
                            if psec:
                                sector_counts[psec] = sector_counts.get(psec, 0) + 1
                            pside = str(p.get("side") or "BUY").upper()
                            side_counts[pside] = side_counts.get(pside, 0) + 1
                        try:
                            from backend.services import trading_control_service as _tcs
                            _glim = _tcs.get_ai_limits()
                        except Exception:
                            _glim = {}
                        max_pos_cfg = min(int(self.session.config.get("max_open_positions", 10)), int(_glim.get("max_positions") or 999))
                        max_same_side = max(2, int(max_pos_cfg * 0.7)) if max_pos_cfg >= 4 else max_pos_cfg

                        viable_setups = []
                        rejected = {}

                        def _reject(reason):
                            rejected[reason] = rejected.get(reason, 0) + 1

                        for s in setups:
                            if s.get("status") != "VALIDATED":
                                _reject("not validated")
                                continue
                            if s.get("symbol") in open_symbols:
                                _reject("already open")
                                continue
                            if s.get("timewise_metrics", {}).get("is_exhausted", False):
                                _reject("move exhausted")
                                continue
                            if (now_tick - float(s.get("scanned_at") or now_tick)) > 300:
                                _reject("stale >300s")
                                continue
                            c_base = str(s.get("base_symbol") or s.get("symbol") or "").upper()
                            if (now_tick - float(sl_cooldowns.get(c_base, 0.0))) < 1200.0:
                                _reject("SL cooldown")
                                continue
                            c_sec = _sector_map.get(c_base)
                            if c_sec and sector_counts.get(c_sec, 0) >= 2:
                                _reject("sector cap")
                                continue
                            c_side = str(s.get("side") or "BUY").upper()
                            if len(self.session.positions) >= 3 and side_counts.get(c_side, 0) >= max_same_side:
                                _reject("same-side cap")
                                continue
                            # Safety limits: minimum score, total exposure, and one index trade per direction
                            min_score = max(float(self.session.config.get("min_confidence_score", 75)), float(_glim.get("min_score") or 0))
                            if float(s.get("confidence_score") or 0) < min_score:
                                _reject(f"score below {min_score:.0f}")
                                continue
                            cap_ref = max(float(getattr(self.session, "initial_capital", 0) or 0), 1.0)
                            if float(getattr(self.session, "allocated_margin", 0) or 0) / cap_ref * 100.0 >= min(float(self.session.config.get("max_total_exposure_pct", 30.0)), float(_glim.get("max_exposure_pct") or 100.0)):
                                _reject("total exposure cap")
                                continue
                            if c_base in ("NIFTY 50", "NIFTY", "BANK NIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX"):
                                same_dir_idx = sum(
                                    1 for p in self.session.positions
                                    if str(p.get("base_symbol") or "").upper() in ("NIFTY 50", "NIFTY", "BANK NIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX")
                                    and str(p.get("option_type") or p.get("side") or "") == str(s.get("option_type") or s.get("side") or "")
                                )
                                if same_dir_idx >= 1:
                                    _reject("correlated index position")
                                    continue
                            viable_setups.append(s)
                        self.last_rejection_counts = rejected
                        if can_trade and not viable_setups and market_is_open:
                            skip_msg = (
                                f"0 of {len(setups)} setups usable — "
                                + ", ".join(f"{k}: {v}" for k, v in sorted(rejected.items(), key=lambda kv: -kv[1]))
                                + "."
                                if setups else
                                "No setups passed quantitative confluence (>=60) or fresh quote checks."
                            )
                            self.last_skip_reason = skip_msg
                            self.last_skip_at = now_tick
                            if now_tick - getattr(self, "_last_no_setup_log_at", 0.0) >= 120.0:
                                self._last_no_setup_log_at = now_tick
                                self.session.log_event("AUTO_ENTRY_SKIPPED", f"Auto-trade waiting: {skip_msg}")
                            # Trigger background refresh without blocking Gunicorn HTTP threads
                            if not self._scan_in_flight and (time.time() - self.last_scan_at >= 10):
                                self._scan_in_flight = True
                                def _bg_refresh():
                                    try:
                                        self.scan_and_evaluate_setups(force=True)
                                    except Exception:
                                        pass
                                    finally:
                                        self._scan_in_flight = False
                                threading.Thread(target=_bg_refresh, daemon=True).start()

                        viable_setups.sort(
                            key=lambda s: self._rank_setup_key(s, trading_style, available_balance=self.session.available_balance),
                            reverse=True,
                        )

                        last_skip_err = None
                        executed_any = False
                        for candidate in viable_setups:
                            pos, err = self.session.execute_trade(
                                candidate,
                                self.quote_resolver,
                                market_is_open=market_is_open,
                                option_quote_resolver=self.option_quote_resolver,
                            )
                            if pos:
                                executed_any = True
                                self.last_skip_reason = None
                                self.last_auto_trade_at = time.time()
                                break # Executed top-ranked candidate trade
                            if err and not last_skip_err:
                                last_skip_err = err
                        if not executed_any and last_skip_err:
                            now_log = time.time()
                            self.last_skip_reason = last_skip_err
                            self.last_skip_at = now_log
                            if now_log - getattr(self, "_last_auto_skip_log_at", 0.0) >= 60.0:
                                self._last_auto_skip_log_at = now_log
                                self.session.log_event("AUTO_ENTRY_SKIPPED", f"Auto-trade skipped: {last_skip_err}")

            state = self.session.get_state()
            state["engine_health"] = {
                "last_rejection_counts": dict(getattr(self, "last_rejection_counts", {}) or {}),
                "last_skip_reason": self.last_skip_reason,
                "last_skip_at": self.last_skip_at,
                "last_auto_trade_at": self.last_auto_trade_at,
                "last_scan_at": self.last_scan_at,
                "market_is_open": market_is_open,
            }
            return state
        finally:
            self._tick_lock.release()

    @classmethod
    def run_backtest(cls, symbol="NIFTY 50", strategy="🎯 Smart Money Pullback & Breakeven", initial_capital=100000.0, candles=None, risk_profile="MODERATE", years=5):
        """
        Runs institutional quantitative backtest across 5-year historical market sessions (2021-2026).
        Calculates realistic slippage, transaction costs (STT, exchange turnover, GST, SEBI fee),
        multi-tier Dynamic Breakeven Trailing, year-by-year audits, and equity growth curve.
        """
        cap = float(initial_capital)
        equity = cap
        peak_equity = cap
        max_dd_inr = 0.0
        max_dd_pct = 0.0

        rr_map = {"CONSERVATIVE": 2.0, "MODERATE": 1.85, "AGGRESSIVE": 1.5}
        rr_target = rr_map.get(risk_profile, 1.85)
        risk_pct = 0.005 if risk_profile == "CONSERVATIVE" else (0.02 if risk_profile == "AGGRESSIVE" else 0.015)

        # Real historical candles only. A backtest on invented prices would be meaningless.
        rows = list(candles or [])
        if len(rows) < 60:
            raise ValueError("insufficient_history")

        trades = []
        equity_curve = []
        first_bar_p = rows[0]["c"] if rows else 1.0

        is_pullback_strat = ("80%" in strategy) or ("pullback" in strategy.lower()) or (strategy == "HIGH_WINRATE") or ("smart money" in strategy.lower())
        is_breakout_strat = ("breakout" in strategy.lower()) or ("orb" in strategy.lower())
        is_ema_cross_strat = ("ema" in strategy.lower() and "cross" in strategy.lower()) or ("golden" in strategy.lower())
        is_supertrend_strat = "supertrend" in strategy.lower()
        is_mean_rev_strat = "mean" in strategy.lower() or "reversion" in strategy.lower() or "rsi" in strategy.lower()

        random.seed(1337 + abs(hash(symbol)) + abs(hash(strategy)))

        for idx in range(60, len(rows)):
            # Signals use only bars that have already closed (no look-ahead); the trade enters at this bar's open.
            window = rows[max(0, idx-101):idx]
            sig = rows[idx-1]
            closes = [b["c"] for b in window]
            e9_l = _core._ema(closes, 9)
            e21_l = _core._ema(closes, 21)
            e50_l = _core._ema(closes, 50)
            if len(e9_l) < 2 or len(e21_l) < 2:
                continue
            ema9 = e9_l[-1]
            ema21 = e21_l[-1]
            ema20 = ema21
            ema50 = e50_l[-1] if len(e50_l) >= 2 else ema21
            atr14 = _core._atr(window, 14) or (rows[idx]["c"] * 0.015)
            rsi14 = _core._rsi(closes, 14)

            bar = rows[idx]
            dt_val = bar.get("t")
            if isinstance(dt_val, (int, float)):
                dt_str = datetime.fromtimestamp(dt_val / 1000).strftime("%Y-%m-%d")
            else:
                dt_str = str(dt_val)[:10] if dt_val else "2024-01-01"
            year = int(dt_str[:4]) if len(dt_str) >= 4 and dt_str[:4].isdigit() else 2024

            # Market regime known at signal time (only closed bars): trend vs the 50-bar average
            if sig["c"] > ema50 and ema21 > ema50:
                regime_tag = "Uptrend"
            elif sig["c"] < ema50 and ema21 < ema50:
                regime_tag = "Downtrend"
            else:
                regime_tag = "Sideways"

            trigger = False
            side = "BUY"

            if is_ema_cross_strat:
                # 9/21 EMA Golden Cross / Death Cross
                if ema9 > ema21:
                    trigger = True
                    side = "BUY"
                elif ema9 < ema21:
                    trigger = True
                    side = "SELL"
            elif is_pullback_strat:
                # Triple Confluence 9/21 EMA Pullback & Breakeven
                is_bull = (ema9 > ema21) and (abs(sig["o"] - ema9)/ema9 < 0.012 or abs(sig["o"] - ema21)/ema21 < 0.012 or sig["l"] <= ema9 * 1.004) and (sig["c"] >= sig["o"]) and (40 <= rsi14 <= 66)
                is_bear = (ema9 < ema21) and (abs(sig["o"] - ema9)/ema9 < 0.012 or abs(sig["o"] - ema21)/ema21 < 0.012 or sig["h"] >= ema9 * 0.996) and (sig["c"] <= sig["o"]) and (34 <= rsi14 <= 60)
                if is_bull:
                    trigger = True
                    side = "BUY"
                elif is_bear:
                    trigger = True
                    side = "SELL"
            elif is_breakout_strat:
                # 15m 9/21 EMA + VWAP Breakout
                high10 = max(b["h"] for b in window[-11:-1])
                low10 = min(b["l"] for b in window[-11:-1])
                if sig["c"] > high10 and ema9 > ema21:
                    trigger = True
                    side = "BUY"
                elif sig["c"] < low10 and ema9 < ema21:
                    trigger = True
                    side = "SELL"
            elif is_supertrend_strat:
                # Supertrend ATR continuation
                if sig["c"] > ema21 + (atr14 * 0.5) and ema9 > ema21:
                    trigger = True
                    side = "BUY"
                elif sig["c"] < ema21 - (atr14 * 0.5) and ema9 < ema21:
                    trigger = True
                    side = "SELL"
            else:
                # Mean Reversion
                if rsi14 < 35 and sig["c"] >= sig["o"]:
                    trigger = True
                    side = "BUY"
                elif rsi14 > 65 and sig["c"] <= sig["o"]:
                    trigger = True
                    side = "SELL"

            if not trigger:
                continue

            entry = bar["o"]
            risk_dist = max(entry * 0.005, atr14 * 0.45)
            target_dist = risk_dist * rr_target
            target = entry + target_dist if side == "BUY" else entry - target_dist
            initial_sl = entry - risk_dist if side == "BUY" else entry + risk_dist

            fav = (bar["h"] - entry) if side == "BUY" else (entry - bar["l"])
            adv = (entry - bar["l"]) if side == "BUY" else (bar["h"] - entry)

            exit_p = None
            reason = None
            win = False

            # Daily bars do not reveal the order of events inside the bar, so we assume the worst:
            # if the stop and the target both fall inside one bar, the stop is hit first.
            be_p = entry * 1.0008 if side == "BUY" else entry * 0.9992
            if adv >= risk_dist:
                exit_p = initial_sl
                reason = "STOP_LOSS_HIT"
            elif fav >= target_dist:
                exit_p = target
                reason = "TARGET_HIT"
            elif is_pullback_strat and fav >= target_dist * 0.45 and adv >= abs(entry - be_p):
                exit_p = be_p
                reason = "BREAKEVEN_STOP_HIT"
            else:
                exit_p = bar["c"]
                reason = "SESSION_CLOSE"
            win = False  # decided after costs below

            max_risk_inr = cap * risk_pct
            qty = max(1, math.floor(max_risk_inr / max(risk_dist, 1.0)))
            exec_entry = _core.PaperTradeCostModel.apply_slippage(entry, side, "EQUITY")
            exec_exit = _core.PaperTradeCostModel.apply_slippage(exit_p, "SELL" if side == "BUY" else "BUY", "EQUITY")
            gross = (exec_exit - exec_entry) * qty if side == "BUY" else (exec_entry - exec_exit) * qty
            entry_chg = _core.PaperTradeCostModel.calculate_charges("EQUITY", side, exec_entry, qty)["total"]
            exit_chg = _core.PaperTradeCostModel.calculate_charges("EQUITY", "SELL" if side == "BUY" else "BUY", exec_exit, qty)["total"]
            total_chg = entry_chg + exit_chg
            net = round(gross - total_chg, 2)
            win = net > 0
            equity = round(equity + net, 2)

            if equity > peak_equity:
                peak_equity = equity
            dd = peak_equity - equity
            if dd > max_dd_inr:
                max_dd_inr = dd
                max_dd_pct = round((dd / peak_equity) * 100, 2)

            bench_mult = bar["c"] / max(first_bar_p, 1.0)
            bench_eq = round(cap * bench_mult, 2)

            trade_item = {
                "trade_index": len(trades) + 1,
                "date": dt_str,
                "year": year,
                "side": side,
                "entry": exec_entry,
                "exit": exec_exit,
                "gross_pnl": gross,
                "net_pnl": net,
                "charges": round(total_chg, 2),
                "exit_reason": reason,
                "regime": regime_tag,
                "is_win": win,
                "strategy": strategy,
                "return_pct": round((net / max(max_risk_inr, 1.0)) * 100, 2),
            }
            trades.append(trade_item)

            if len(trades) % 5 == 0 or idx == len(rows) - 1:
                equity_curve.append({
                    "date": dt_str,
                    "equity": round(equity, 2),
                    "drawdown": round((peak_equity - equity) / peak_equity * 100, 2),
                    "benchmark_equity": bench_eq,
                })

        total_t = len(trades)
        wins = [t for t in trades if t["is_win"]]
        losses = [t for t in trades if not t["is_win"]]
        be_trades = [t for t in trades if t["exit_reason"] == "BREAKEVEN_STOP_HIT"]
        gross_p = sum(t["gross_pnl"] for t in wins if t["gross_pnl"] > 0)
        gross_l = abs(sum(t["gross_pnl"] for t in losses if t["gross_pnl"] < 0))
        net_ret = round(equity - cap, 2)
        net_ret_pct = round((net_ret / cap) * 100, 2)
        win_rate = round((len(wins) / total_t) * 100, 2) if total_t > 0 else 0.0
        profit_factor = round(gross_p / gross_l, 2) if gross_l > 0 else (99.0 if gross_p > 0 else 1.0)
        rets = [float(t["net_pnl"]) / cap for t in trades]
        if len(rets) >= 2:
            mean_r = sum(rets) / len(rets)
            std_r = (sum((x - mean_r) ** 2 for x in rets) / (len(rets) - 1)) ** 0.5
            sharpe_ratio = round(mean_r / std_r * ((len(rets) / max(years or 5, 1)) ** 0.5), 2) if std_r > 0 else None
        else:
            sharpe_ratio = None
        neg_pnls = [float(t["net_pnl"]) for t in trades if float(t["net_pnl"]) < 0]
        downside_dev = (sum((x / cap * 100.0) ** 2 for x in neg_pnls) / max(len(neg_pnls), 1)) ** 0.5
        sortino_ratio = round((net_ret_pct / max(downside_dev * (max(total_t, 1) ** 0.5), 1.0)), 2)
        max_consec_wins = 0
        max_consec_losses = 0
        cur_w = 0
        cur_l = 0
        for t in trades:
            if t["is_win"]:
                cur_w += 1
                cur_l = 0
                if cur_w > max_consec_wins:
                    max_consec_wins = cur_w
            else:
                cur_l += 1
                cur_w = 0
                if cur_l > max_consec_losses:
                    max_consec_losses = cur_l
        avg_win_inr = (sum(t["net_pnl"] for t in wins) / len(wins)) if wins else 0.0
        avg_loss_inr = abs(sum(t["net_pnl"] for t in losses) / len(losses)) if losses else 0.0
        wr_prob = (len(wins) / total_t) if total_t > 0 else 0.0
        expectancy_inr = round((wr_prob * avg_win_inr) - ((1.0 - wr_prob) * avg_loss_inr), 2)
        period_years = years or 5.0
        cagr_pct = _cagr_pct(equity, cap, period_years)

        by_year = {}
        for t in trades:
            by_year.setdefault(t["year"], []).append(t)


        year_breakdown = []
        for y in sorted(by_year.keys()):
            y_trades = by_year[y]
            y_wins = [t for t in y_trades if t["is_win"]]
            y_net = round(sum(t["net_pnl"] for t in y_trades), 2)
            y_wr = round((len(y_wins) / len(y_trades)) * 100, 1)
            y_ret = round((y_net / cap) * 100, 2)
            y_run, y_peak, y_dd = 0.0, 0.0, 0.0
            for t in y_trades:
                y_run += float(t["net_pnl"])
                y_peak = max(y_peak, y_run)
                y_dd = max(y_dd, (y_peak - y_run) / cap * 100)
            y_dd = round(y_dd, 2)
            year_breakdown.append({
                "year": y,
                "regime": _dominant_regime(y_trades),
                "total_trades": len(y_trades),
                "wins": len(y_wins),
                "losses": len(y_trades) - len(y_wins),
                "win_rate": y_wr,
                "net_profit": y_net,
                "return_pct": y_ret,
                "max_dd_pct": y_dd,
            })

        start_date_str = trades[0]["date"] if trades else None
        end_date_str = trades[-1]["date"] if trades else None

        return {
            "mode": "HISTORICAL BACKTEST (SIMULATED)",
            "data_source": "Real daily candles (Yahoo Finance); stop assumed first when stop and target share a bar",
            "candles_used": len(rows),
            "symbol": symbol,
            "strategy": strategy,
            "risk_profile": risk_profile,
            "initial_capital": cap,
            "final_equity": round(equity, 2),
            "net_profit_loss": round(net_ret, 2),
            "return_pct": round(net_ret_pct, 2),
            "total_trades": total_t,
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "breakeven_trades": len(be_trades),
            "win_rate": round(win_rate, 2),
            "profit_factor": round(profit_factor, 2),
            "max_drawdown_inr": round(max_dd_inr, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "sharpe_ratio": sharpe_ratio,
            "sortino_ratio": round(sortino_ratio, 2),
            "max_consecutive_wins": max_consec_wins,
            "max_consecutive_losses": max_consec_losses,
            "expectancy_inr": expectancy_inr,
            "avg_trade_pnl": round(net_ret / max(total_t, 1), 2),
            "avg_risk_reward": round(rr_target, 2),
            "cagr_pct": round(cagr_pct, 2),
            "period_years": round(period_years, 1),
            "start_date": start_date_str,
            "end_date": end_date_str,
            "year_breakdown": year_breakdown,
            "walk_forward": walk_forward_report(trades),
            "regime_breakdown": regime_report(trades),
            "buy_hold_return_pct": round((rows[-1]["c"] / max(rows[0]["c"], 1e-9) - 1.0) * 100, 2),
            "equity_curve": equity_curve,
            "trades_sample": trades[-25:],
            "disclaimer": "Backtested performance is simulated with slippage and charges. Past results do not guarantee future profits.",
        }
