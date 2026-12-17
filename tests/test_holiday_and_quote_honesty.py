"""
Regression tests:
  - NSE holidays were treated as open when NSE's status API is unreachable (Render),
  - Yahoo quotes were relabelled "NSE" with a fake "now" timestamp,
  - Groww timestamps (epoch seconds) were replaced with "now".
"""
import os
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fingroww_market_server as srv
from fingroww_paper_engine import _is_fresh_nse_quote

IST_OFFSET = timedelta(hours=5, minutes=30)


def _ist(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc) + timedelta(0)


def _epoch_for_ist(y, m, d, hh, mm):
    return (datetime(y, m, d, hh, mm, tzinfo=timezone.utc) - IST_OFFSET).timestamp()


def _groww_index_quote(epoch):
    return {"source": "Groww NSE Live", "lastPrice": 25000.0, "exchange_timestamp": epoch, "fetched_at": time.time()}


class HolidayDetectionTests(unittest.TestCase):
    def setUp(self):
        srv.paper_market_cache.update({"at": 0, "status": None})
        srv._trading_day_probe.update({"date": None, "result": None, "checked_at": 0.0})

    def _status_at(self, ist_now, tick_epoch):
        with patch.object(srv, "get_ist_now", return_value=ist_now), \
             patch.object(srv, "nse_get", return_value=None), \
             patch.object(srv, "quote_from_groww_index", return_value=_groww_index_quote(tick_epoch)):
            return srv.get_nse_market_status()

    def test_holiday_weekday_is_closed_when_index_last_traded_yesterday(self):
        # Wednesday 11:00 IST, but the last NIFTY tick is from Tuesday's close
        status = self._status_at(_ist(2026, 11, 11, 11, 0), _epoch_for_ist(2026, 11, 10, 15, 30))
        self.assertFalse(status["is_trading_hours"])
        self.assertIn("holiday", status["reason"])

    def test_normal_trading_day_is_open(self):
        status = self._status_at(_ist(2026, 11, 12, 11, 0), _epoch_for_ist(2026, 11, 12, 10, 59))
        self.assertTrue(status["is_trading_hours"])

    def test_official_nse_status_still_wins(self):
        official = {"marketState": [{"market": "Capital Market", "marketStatus": "Open", "tradeDate": "12-Nov-2026"}]}
        with patch.object(srv, "get_ist_now", return_value=_ist(2026, 11, 12, 11, 0)), \
             patch.object(srv, "nse_get", return_value=official), \
             patch.object(srv, "quote_from_groww_index") as probe:
            status = srv.get_nse_market_status()
        self.assertTrue(status["is_trading_hours"])
        probe.assert_not_called()

    def test_unknown_feed_keeps_schedule_fallback(self):
        with patch.object(srv, "get_ist_now", return_value=_ist(2026, 11, 12, 11, 0)), \
             patch.object(srv, "nse_get", return_value=None), \
             patch.object(srv, "quote_from_groww_index", return_value=None), \
             patch.object(srv, "fetch_yahoo_chart", return_value=([], {})):
            status = srv.get_nse_market_status()
        self.assertTrue(status["is_trading_hours"])


class QuoteHonestyTests(unittest.TestCase):
    def test_yahoo_fallback_is_not_relabelled_as_nse(self):
        market_time = time.time() - 3 * 3600
        yahoo = {"source": "Yahoo Finance (free)", "symbol": "NIFTY 50", "lastPrice": 25000.0,
                 "exchange_timestamp": market_time, "fetched_at": time.time()}
        with patch.object(srv, "resolve_live_quote", return_value=None), \
             patch.object(srv, "quote_from_yahoo", return_value=yahoo):
            q = srv.resolve_paper_quote("NIFTY 50")
        self.assertEqual(q["source"], "Yahoo Finance (free)")
        self.assertEqual(q["exchange_timestamp"], market_time)
        self.assertFalse(_is_fresh_nse_quote(q), "Yahoo data must never be treated as a live NSE quote")

    def test_index_quote_uses_groww_live_feed_when_nse_blocked(self):
        srv.paper_live_quote_cache.pop("FINNIFTY", None)
        live = _groww_index_quote(time.time() - 2)
        with patch.object(srv, "is_nse_supported", return_value=False), \
             patch.object(srv, "quote_from_groww_index", return_value=live):
            q = srv.resolve_live_quote("FINNIFTY")
        self.assertEqual(q["source"], "Groww NSE Live")
        self.assertTrue(_is_fresh_nse_quote(q))

    def test_groww_equity_keeps_real_exchange_timestamp(self):
        stale_marker = time.time() - 2 * 86400  # trading-date marker from two days ago
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"ltp": 1244.0, "tsInMillis": int(stale_marker)}
        srv._groww_blocked_until = 0.0
        with patch.object(srv.requests, "get", return_value=resp):
            q = srv.quote_from_groww("RELIANCE")
        self.assertAlmostEqual(q["exchange_timestamp"], int(stale_marker), places=0)
        self.assertFalse(_is_fresh_nse_quote(q), "a previous session's price must not look live")

    def test_parse_exchange_epoch_units(self):
        self.assertEqual(srv._parse_exchange_epoch(1797503399), 1797503399.0)
        self.assertEqual(srv._parse_exchange_epoch(1797503399000), 1797503399.0)
        self.assertEqual(srv._parse_exchange_epoch(None, fallback=0.0), 0.0)
        self.assertEqual(srv._parse_exchange_epoch("junk", fallback=5.0), 5.0)


if __name__ == "__main__":
    unittest.main()
