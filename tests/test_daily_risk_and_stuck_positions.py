"""
Regression tests for:
  - daily circuit breaker / loss limit that never reset (profiles halted forever)
  - positions stuck open while the market is closed (expired options, overnight intraday)
  - positions stuck when live quotes are unavailable at EOD
  - tick() crashing with UnboundLocalError when two ticks overlap
  - PAUSED profiles' open positions never being monitored
  - leaderboard time windows (today / week / month / all)
"""
import os
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fingroww_paper_engine as pe
from fingroww_paper_engine import (

    MultiUserPaperSessionManager,
    PaperTradingEngine,
    PaperTradingSession,
)


def _ist(y, m, d, hh=10, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def _new_session(prefix="UnitTest_DailyRisk"):
    sess = PaperTradingSession(user_name=f"{prefix}_{uuid.uuid4().hex[:8]}")
    sess.reset(100000.0)
    sess.status = "RUNNING"
    return sess


def _open_position(sess, **overrides):
    pos = {
        "trade_id": f"PT-{uuid.uuid4().hex[:8]}",
        "symbol": "RELIANCE",
        "base_symbol": "RELIANCE",
        "instrument_type": "EQUITY",
        "side": "BUY",
        "quantity": 10,
        "entry_price": 1000.0,
        "current_price": 1010.0,
        "target_price": 1100.0,
        "stop_loss": 950.0,
        "allocated_margin": 2000.0,
        "entry_charges": 0.0,
        "entry_time": "2026-12-10 10:00:00",
        "entry_timestamp": 0.0,
        "holding_duration_mins": 15,
        "is_intraday": True,
        "execution_type": "AUTO",
    }
    pos.update(overrides)
    sess.positions.append(pos)
    sess._recalculate_equity()
    return pos


class DailyRiskWindowTests(unittest.TestCase):
    def test_breaker_from_previous_day_clears_on_new_day(self):
        sess = _new_session()
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 10)):
            sess.account_equity = 84000.0
            sess.peak_equity = 100000.0
            ok, reason = sess.can_open_new_trade(market_is_open=True)
            self.assertFalse(ok)
            self.assertTrue(sess.is_circuit_breaker_triggered)

        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 11)):
            ok, reason = sess.can_open_new_trade(market_is_open=True)
        self.assertTrue(ok, reason)
        self.assertFalse(sess.is_circuit_breaker_triggered)
        self.assertEqual(sess.max_drawdown_pct, 0.0)
        self.assertEqual(sess.trading_day, "2026-12-11")
        self.assertTrue(any(l["type"] == "DAILY_RISK_RESET" for l in sess.logs))

    def test_legacy_saved_profile_is_unblocked_on_load(self):
        sess = _new_session()
        sess.max_drawdown_pct = 7.5  # lifetime drawdown persisted by the old engine
        sess.lifetime_max_drawdown_pct = 7.5
        sess.trading_day = "LEGACY"  # what load_from_db assigns to pre-fix documents
        ok, reason = sess.can_open_new_trade(market_is_open=True)
        self.assertTrue(ok, reason)
        self.assertEqual(sess.lifetime_max_drawdown_pct, 7.5, "lifetime stat must survive the daily reset")

    def test_risk_state_round_trips_through_persistence(self):
        sess = _new_session()
        sess.trading_day = "2026-12-11"
        sess.day_start_total_pnl = -1234.5
        sess.save_to_db()
        reloaded = PaperTradingSession(user_name=sess.user_name)
        self.assertEqual(reloaded.trading_day, "2026-12-11")
        self.assertAlmostEqual(reloaded.day_start_total_pnl, -1234.5)

    def test_daily_loss_limit_uses_todays_pnl_not_lifetime(self):
        sess = _new_session()
        sess.config["daily_loss_limit_inr"] = 4000.0
        sess.trading_day = "2026-12-10"
        sess.total_pnl = -6000.0  # big loss carried from earlier days
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 11)):
            ok, reason = sess.can_open_new_trade(market_is_open=True)
            self.assertTrue(ok, reason)
            sess.total_pnl = -10500.0  # lost another 4,500 today
            ok, reason = sess.can_open_new_trade(market_is_open=True)
        self.assertFalse(ok)
        self.assertIn("Daily max loss limit", reason)


class MarketClosedSettlementTests(unittest.TestCase):
    def test_expired_option_is_settled_while_market_closed(self):
        sess = _new_session()
        _open_position(
            sess, symbol="NIFTY 24500 CE", base_symbol="NIFTY 50", instrument_type="INDEX_OPTIONS",
            strike=24500, option_type="CE", expiry_date="09-DEC-2026", holding_duration_mins=1440,
            is_intraday=False, entry_price=100.0, current_price=80.0, quantity=75,
        )
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 12, 11, 0)):
            sess.update_positions(quote_resolver=None, market_is_open=False)
        self.assertEqual(sess.positions, [])
        self.assertEqual(sess.closed_trades[0]["exit_reason"], "OPTION_EXPIRED")

    def test_overnight_intraday_position_is_squared_off(self):
        sess = _new_session()
        _open_position(sess, entry_time="2026-12-10 14:00:00")
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 11, 8, 30)):
            sess.update_positions(quote_resolver=None, market_is_open=False)
        self.assertEqual(sess.positions, [])
        self.assertEqual(sess.closed_trades[0]["exit_reason"], "INTRADAY_AUTO_SQUAREOFF")

    def test_swing_position_survives_market_close(self):
        sess = _new_session()
        _open_position(sess, holding_duration_mins=1440, is_intraday=False, entry_time="2026-12-10 14:00:00")
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 11, 8, 30)):
            sess.update_positions(quote_resolver=None, market_is_open=False)
        self.assertEqual(len(sess.positions), 1)

    def test_eod_square_off_happens_even_without_fresh_quote(self):
        sess = _new_session()
        _open_position(sess, entry_time="2026-12-11 10:00:00", current_price=1012.0)
        with patch.object(pe, "get_ist_now", return_value=_ist(2026, 12, 11, 15, 22)):
            sess.update_positions(quote_resolver=lambda s: None, market_is_open=True)
        self.assertEqual(sess.positions, [])
        trade = sess.closed_trades[0]
        self.assertEqual(trade["exit_reason"], "INTRADAY_AUTO_SQUAREOFF")


class EngineTickTests(unittest.TestCase):
    def test_overlapping_tick_returns_snapshot_instead_of_crashing(self):
        sess = _new_session()
        eng = PaperTradingEngine(session=sess)
        eng._tick_lock.acquire()
        try:
            state = eng.tick()
        finally:
            eng._tick_lock.release()
        self.assertIn("engine_health", state)
        self.assertFalse(state["engine_health"]["market_is_open"])

    def test_paused_profile_with_open_positions_is_still_ticked(self):
        mgr = MultiUserPaperSessionManager(db=None)
        sess, eng = mgr.get_session(f"PausedMonitor_{uuid.uuid4().hex[:8]}")
        sess.reset(100000.0)
        sess.status = "PAUSED"
        _open_position(sess)
        results = mgr.tick_all_running()
        self.assertIn(sess.user_name, results)


class LeaderboardPeriodTests(unittest.TestCase):
    def test_period_window_only_counts_trades_closed_in_window(self):
        mgr = MultiUserPaperSessionManager(db=None)
        sess, _ = mgr.get_session(f"LbPeriod_{uuid.uuid4().hex[:8]}")
        sess.reset(100000.0)
        today = pe.get_ist_now()
        old = today - timedelta(days=40)
        sess.closed_trades = [
            {"trade_id": "T1", "exit_time": today.strftime("%Y-%m-%d %H:%M:%S"), "net_pnl": 500.0,
             "gross_pnl": 520.0, "is_win": True, "execution_type": "AUTO"},
            {"trade_id": "T2", "exit_time": old.strftime("%Y-%m-%d %H:%M:%S"), "net_pnl": 9000.0,
             "gross_pnl": 9100.0, "is_win": True, "execution_type": "AUTO"},
        ]

        def row(period):
            lb = mgr.get_leaderboard(period=period)
            return next(p for p in lb if p["user_name"] == sess.user_name)

        self.assertEqual(row("today")["total_trades"], 1)
        self.assertAlmostEqual(row("today")["net_pnl"], 500.0)
        self.assertEqual(row("all")["total_trades"], 2)
        self.assertEqual(row("today")["period"], "today")

    def test_test_profiles_are_hidden_from_leaderboard(self):
        mgr = MultiUserPaperSessionManager(db=None)
        mgr.get_session(f"UnitTest_Hidden_{uuid.uuid4().hex[:6]}")
        names = [p["user_name"] for p in mgr.get_leaderboard()]
        self.assertFalse(any(n.startswith("UnitTest_") for n in names))


if __name__ == "__main__":
    unittest.main()
