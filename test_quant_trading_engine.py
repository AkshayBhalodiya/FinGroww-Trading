import time
import unittest

from fingroww_quant_engine import (
    TRADING_PROFILES,
    analyze_1h_direction,
    classify_confluence_score,
    compute_dynamic_sl_targets,
    detect_market_regime,
    evaluate_5m_entry_timing,
    evaluate_mtf_setup,
    extract_completed_candles,
    get_profile_config,
)
from fingroww_backtester import run_causal_backtest, run_out_of_sample_validation
from fingroww_paper_engine import PaperTradingEngine, PaperTradingSession


def _make_trending_candles(n=60, start_price=1000.0, step=4.0, tf_sec=900, base_ts=1700000000, vol=50000.0):
    candles = []
    p = start_price
    for i in range(n):
        o = round(p, 2)
        c = round(p + step, 2)
        h = round(max(o, c) + abs(step) * 0.6, 2)
        l = round(min(o, c) - abs(step) * 0.3, 2)
        v = vol * (1.8 if i == n - 1 else 1.0)
        candles.append({"t": base_ts + i * tf_sec, "o": o, "h": h, "l": l, "c": c, "v": v})
        p = c
    return candles


def _make_sideways_candles(n=50, center=1000.0, tf_sec=900, base_ts=1700000000):
    candles = []
    for i in range(n):
        offset = 1.5 if i % 2 == 0 else -1.5
        o = round(center - offset, 2)
        c = round(center + offset, 2)
        h = round(center + 2.2, 2)
        l = round(center - 2.2, 2)
        candles.append({"t": base_ts + i * tf_sec, "o": o, "h": h, "l": l, "c": c, "v": 10000.0})
    return candles


class TestQuantTradingEngine(unittest.TestCase):
    def test_01_completed_candle_enforcement(self):
        now_ts = 1700000000 + 50 * 900 + 300  # 5 mins into candle 50 (15m = 900s)
        candles = _make_trending_candles(51, base_ts=1700000000, tf_sec=900)
        closed, dropped = extract_completed_candles(candles, 15, now_ts=now_ts, enforce_closed=True)
        self.assertTrue(dropped)
        self.assertEqual(len(closed), 50)

    def test_02_1h_market_direction_classification(self):
        bull_1h = _make_trending_candles(65, start_price=1000.0, step=6.0, tf_sec=3600)
        res_bull = analyze_1h_direction(bull_1h)
        self.assertTrue(res_bull["available"])
        self.assertIn(res_bull["classification"], ("Bullish", "Strong Bullish"))
        self.assertGreaterEqual(res_bull["buy_score"], 10)

        bear_1h = _make_trending_candles(65, start_price=1500.0, step=-6.0, tf_sec=3600)
        res_bear = analyze_1h_direction(bear_1h)
        self.assertIn(res_bear["classification"], ("Bearish", "Strong Bearish"))
        self.assertGreaterEqual(res_bear["sell_score"], 10)

    def test_03_sideways_market_detection_generates_no_trade(self):
        sideways = _make_sideways_candles(50)
        cfg = get_profile_config("CONSERVATIVE")
        regime = detect_market_regime(sideways, vwap=1000.0, profile_cfg=cfg)
        self.assertEqual(regime["regime"], "Sideways")
        self.assertFalse(regime["is_suitable"])
        self.assertTrue(len(regime["reasons"]) > 0)

        mtf = evaluate_mtf_setup(
            symbol="TESTSYM",
            live_price=1001.0,
            candles_15m_raw=sideways,
            candles_1h_raw=sideways,
            candles_5m_raw=sideways,
            profile_name="CONSERVATIVE",
            now_ts=1700000000 + 60 * 900,
        )
        self.assertEqual(mtf["decision"], "NO_TRADE")
        self.assertEqual(mtf["status"], "Rejected")
        self.assertTrue(len(mtf["no_trade_reasons"]) > 0)

    def test_04_confluence_score_weights_and_classification(self):
        self.assertEqual(classify_confluence_score(92), "Premium Setup")
        self.assertEqual(classify_confluence_score(84), "High-Quality Setup")
        self.assertEqual(classify_confluence_score(74), "Watchlist Only")
        self.assertEqual(classify_confluence_score(65), "Reject Setup")

        # Realistic uptrend with pullbacks (not parabolic) so RSI ~58-65 and price is not extended
        c15 = []
        p = 1000.0
        base_t15 = 1700000000
        for i in range(70):
            if i == 67:
                step = -4.0
            elif i == 68:
                step = -3.0
            elif i == 69:
                step = 6.0
            else:
                step = -2.5 if (i % 4 == 2) else 3.5
            o = round(p, 2)
            c = round(p + step, 2)
            h = round(max(o, c) + 2.5, 2)
            l = round(min(o, c) - 2.0, 2)
            v = 95000.0 if i == 69 else 50000.0
            c15.append({"t": base_t15 + i * 900, "o": o, "h": h, "l": l, "c": c, "v": v})
            p = c
        c1h = _make_trending_candles(70, start_price=900.0, step=6.0, tf_sec=3600)
        last_t = c15[-1]["t"]
        c5m = _make_trending_candles(25, start_price=c15[-1]["c"] - 6.0, step=0.4, tf_sec=300, base_ts=last_t - 24 * 300)
        res = evaluate_mtf_setup(
            symbol="RELIANCE",
            live_price=c15[-1]["c"],
            candles_15m_raw=c15,
            candles_1h_raw=c1h,
            candles_5m_raw=c5m,
            profile_name="BALANCED",
            now_ts=last_t + 1000,
        )
        bd = res["confluence"]["breakdown"]
        max_sum = sum(v["max"] for v in bd.values())
        self.assertEqual(max_sum, 100)
        self.assertEqual(res["decision"], "BUY")
        self.assertEqual(res["status"], "Confirmed")
        self.assertGreaterEqual(res["confluence"]["total_score"], 75)

    def test_05_5m_expiry_prevents_late_entry(self):
        base_ts = 1700000000
        c5m = _make_trending_candles(15, start_price=1000.0, step=1.0, tf_sec=300, base_ts=base_ts)
        # Setup candle was 10 5m bars ago (> expiry_candles=6)
        res = evaluate_5m_entry_timing(
            c5m,
            side="BUY",
            live_price=1015.0,
            key_level=1005.0,
            atr_15m=5.0,
            setup_candle_ts=base_ts + 2 * 300,
            expiry_candles=6,
        )
        self.assertFalse(res["confirmed"])
        self.assertTrue(res["is_expired"])
        self.assertEqual(res["status"], "Expired")

    def test_06_dynamic_sl_and_three_targets(self):
        c15 = _make_trending_candles(40, start_price=1000.0, step=3.0, tf_sec=900)
        sl_t = compute_dynamic_sl_targets(c15, side="BUY", entry_price=1120.0, atr14=6.0, min_rr=2.0)
        self.assertLess(sl_t["stop_loss"], 1120.0)
        self.assertLess(sl_t["t1"], sl_t["t2"])
        self.assertLess(sl_t["t2"], sl_t["t3"])
        self.assertEqual(sl_t["allocation"], [0.33, 0.33, 0.34])

    def test_07_risk_controls_duplicate_protection_and_cooldown(self):
        sess = PaperTradingSession(user_name="UnitTest_Quant_Risk")
        sess.update_config({"emergency_disable": True})
        ok, reason = sess.can_open_new_trade(is_manual=False, market_is_open=True)
        self.assertFalse(ok)
        self.assertIn("EMERGENCY_DISABLE", reason)

        sess.update_config({"emergency_disable": False, "max_consecutive_losses": 2, "loss_cooldown_mins": 15})
        sess.consecutive_losses = 2
        sess.cooldown_until_ts = time.time() + 600
        ok2, reason2 = sess.can_open_new_trade(is_manual=False, market_is_open=True)
        self.assertFalse(ok2)
        self.assertIn("LOSS_COOLDOWN", reason2)

        # Duplicate signal protection
        sess.cooldown_until_ts = 0.0
        sess.seen_signal_ids.add("SIG-ABC123")
        pos, err = sess.execute_trade(
            {
                "signal_id": "SIG-ABC123",
                "symbol": "RELIANCE",
                "instrument_type": "EQUITY",
                "side": "BUY",
                "entry_price": 1200.0,
                "stop_loss": 1180.0,
                "target_price": 1240.0,
            },
            market_is_open=True,
        )
        self.assertIsNone(pos)
        self.assertIn("Duplicate signal", err)

    def test_08_causal_backtest_and_oos(self):
        c15 = _make_trending_candles(80, start_price=1000.0, step=4.0, tf_sec=900)
        c1h = _make_trending_candles(65, start_price=950.0, step=6.0, tf_sec=3600, base_ts=1700000000 - 40 * 3600)
        bt = run_causal_backtest("NIFTY 50", c15, candles_1h=c1h, profile_name="BALANCED")
        self.assertIn("total_trades", bt)
        self.assertIn("net_pnl", bt)

        oos = run_out_of_sample_validation("NIFTY 50", c15, candles_1h=c1h, profile_name="BALANCED")
        self.assertIn("development", oos)
        self.assertIn("validation_oos", oos)


if __name__ == "__main__":
    unittest.main()
