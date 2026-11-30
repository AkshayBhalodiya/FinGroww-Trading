"""
FinGroww – Tests for multi-timeframe trading logic.
Tests: signal_cache, confirmation_engine, sentinel_scout, Scout+QuantBrain integration
"""
import time
import unittest
from agents.event_bus import EventBus
from agents.signal_cache import add, is_duplicate, clear
from agents.confirmation_engine import evaluate_1h_direction, evaluate_15m_setup, evaluate_5m_entry
from agents.sentinel_scout import SentinelScoutAgent
from agents.quant_brain import QuantBrainAgent


# ── SIGNAL CACHE ──
class TestSignalCache(unittest.TestCase):
    def setUp(self):
        clear()

    def test_first_signal_not_duplicate(self):
        self.assertFalse(is_duplicate("NIFTY", "15m", 1000000.0))

    def test_same_key_is_duplicate(self):
        add("NIFTY", "15m", 1000000.0)
        self.assertTrue(is_duplicate("NIFTY", "15m", 1000000.0))

    def test_different_symbol_not_duplicate(self):
        add("NIFTY", "15m", 1000000.0)
        self.assertFalse(is_duplicate("BANKNIFTY", "15m", 1000000.0))

    def test_different_timeframe_not_duplicate(self):
        add("NIFTY", "15m", 1000000.0)
        self.assertFalse(is_duplicate("NIFTY", "5m", 1000000.0))

    def test_different_timestamp_not_duplicate(self):
        add("NIFTY", "15m", 1000000.0)
        self.assertFalse(is_duplicate("NIFTY", "15m", 1000900.0))

    def test_clear_resets_cache(self):
        add("NIFTY", "15m", 1000000.0)
        clear()
        self.assertFalse(is_duplicate("NIFTY", "15m", 1000000.0))

    def test_multiple_symbols(self):
        symbols = ["NIFTY", "BANKNIFTY", "FINNIFTY", "RELIANCE"]
        ts = 2000000.0
        for s in symbols:
            add(s, "15m", ts)
        for s in symbols:
            self.assertTrue(is_duplicate(s, "15m", ts))
        self.assertFalse(is_duplicate("HDFCBANK", "15m", ts))


# ── CONFIRMATION ENGINE ──
class TestConfirmationEngine(unittest.TestCase):
    def test_1h_direction_returns_string(self):
        valid = {"Strong Bullish", "Bullish", "Neutral", "Bearish", "Strong Bearish"}
        result = evaluate_1h_direction("NIFTY", {"ltp": 25000, "vwap": 24900})
        self.assertIn(result, valid)

    def test_15m_candle_too_fresh_rejected(self):
        candidate = {"symbol": "NIFTY", "candle_timestamp": time.time() - 10, "ltp": 25000}
        self.assertFalse(evaluate_15m_setup(candidate))

    def test_15m_candle_closed_accepted(self):
        candidate = {"symbol": "NIFTY", "candle_timestamp": time.time() - 120, "ltp": 25000}
        self.assertTrue(evaluate_15m_setup(candidate))

    def test_15m_missing_timestamp_treated_as_fresh(self):
        candidate = {"symbol": "NIFTY", "ltp": 25000}
        self.assertFalse(evaluate_15m_setup(candidate))

    def test_5m_entry_returns_bool(self):
        candidate = {"symbol": "NIFTY", "candle_timestamp": time.time() - 120, "ltp": 25000}
        self.assertIsInstance(evaluate_5m_entry(candidate), bool)


# ── SENTINEL SCOUT ──
def _make_golden_zone_quote(symbol, base, ltp=1500.0, vol_ratio=2.0):
    high = ltp * 1.01
    low = ltp * 0.99
    return {
        "symbol": symbol, "base": base, "kind": "index",
        "lastPrice": ltp, "dayHigh": high, "dayLow": low,
        "open": ltp, "vwap": ltp * 0.998, "vol_ratio": vol_ratio,
        "source": "Test Feed",
    }

class TestSentinelScoutLoop(unittest.TestCase):
    def setUp(self):
        clear()
        self.bus = EventBus()
        self.emitted = []
        self.bus.subscribe("CANDIDATE_DETECTED", lambda e: self.emitted.append(e.payload))

    def _make_scout_with_old_candle_ts(self):
        agent = SentinelScoutAgent(self.bus)
        original = agent.scan_symbol
        def patched(quote):
            result = original(quote)
            if result:
                result["candle_timestamp"] = time.time() - 120
            return result
        agent.scan_symbol = patched
        return agent

    def test_golden_zone_candidate_emitted_once(self):
        agent = self._make_scout_with_old_candle_ts()
        agent.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY")])
        self.assertEqual(len(self.emitted), 1)

    def test_duplicate_scan_emits_only_once(self):
        agent = self._make_scout_with_old_candle_ts()
        quotes = [_make_golden_zone_quote("NIFTY 50", "NIFTY")]
        agent.execute_scan_cycle(market_quotes=quotes)
        agent.execute_scan_cycle(market_quotes=quotes)
        self.assertEqual(len(self.emitted), 1)

    def test_fresh_candle_not_emitted(self):
        agent = SentinelScoutAgent(self.bus)
        agent.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY")])
        self.assertEqual(len(self.emitted), 0)

    def test_low_volume_not_emitted(self):
        agent = self._make_scout_with_old_candle_ts()
        agent.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY", vol_ratio=0.9)])
        self.assertEqual(len(self.emitted), 0)

    def test_candidate_has_required_fields(self):
        agent = self._make_scout_with_old_candle_ts()
        agent.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY")])
        self.assertEqual(len(self.emitted), 1)
        c = self.emitted[0]
        for f in ("timeframe", "candle_timestamp", "1h_direction"):
            self.assertIn(f, c)
        self.assertEqual(c["timeframe"], "15m")

    def test_multiple_different_symbols_all_emitted(self):
        agent = self._make_scout_with_old_candle_ts()
        quotes = [
            _make_golden_zone_quote("NIFTY 50", "NIFTY", ltp=25000),
            _make_golden_zone_quote("BANK NIFTY", "BANKNIFTY", ltp=55000),
        ]
        agent.execute_scan_cycle(market_quotes=quotes)
        self.assertEqual(len(self.emitted), 2)


# ── INTEGRATION SMOKE TEST ──
class TestScoutQuantBrainIntegration(unittest.TestCase):
    def setUp(self):
        clear()
        self.bus = EventBus()
        self.approved = []
        self.rejected = []
        self.bus.subscribe("SIGNAL_APPROVED", lambda e: self.approved.append(e.payload))
        self.bus.subscribe("SIGNAL_REJECTED", lambda e: self.rejected.append(e.payload))
        self.quant = QuantBrainAgent(self.bus)
        self.scout = SentinelScoutAgent(self.bus)
        original = self.scout.scan_symbol
        def patched(quote):
            r = original(quote)
            if r:
                r["candle_timestamp"] = time.time() - 120
            return r
        self.scout.scan_symbol = patched

    def test_pipeline_produces_signal_or_rejection(self):
        self.scout.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY", ltp=25000)])
        self.assertEqual(len(self.approved) + len(self.rejected), 1)

    def test_approved_signal_has_required_fields(self):
        self.scout.execute_scan_cycle(market_quotes=[_make_golden_zone_quote("NIFTY 50", "NIFTY", ltp=25000)])
        if self.approved:
            sig = self.approved[0]
            for f in ("signal_id", "confluence_score", "entry_price", "stop_loss", "target_1", "target_2", "direction"):
                self.assertIn(f, sig)


if __name__ == "__main__":
    unittest.main(verbosity=2)
