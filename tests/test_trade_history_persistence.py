"""
Regression tests for bounded session documents + per-trade history storage:
  - the session document embeds only the most recent trades, yet a reload restores the full history
    (SQLite path and MongoDB path),
  - old-format documents (full history embedded) still load completely and migrate,
  - reset() clears persisted history so old trades never come back,
  - per-tick persistence only saves on meaningful changes (or once a minute),
  - the disk JSON datastore write is coalesced.
"""
import copy
import os
import sys
import time
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fingroww_paper_engine as pe
from fingroww_paper_engine import SESSION_DOC_RECENT_TRADES, PaperTradingSession


# --- minimal in-memory MongoDB stand-in (only what the engine uses) ---------------------------
def _matches(doc, flt):
    for k, v in flt.items():
        if isinstance(v, dict) and "$nin" in v:
            if doc.get(k) in v["$nin"]:
                return False
        elif doc.get(k) != v:
            return False
    return True


class FakeCollection:
    def __init__(self):
        self.docs = []

    def find_one(self, flt, projection=None):
        for d in self.docs:
            if _matches(d, flt):
                return copy.deepcopy(d)
        return None

    def find(self, flt=None, projection=None):
        return [copy.deepcopy(d) for d in self.docs if _matches(d, flt or {})]

    def update_one(self, flt, update, upsert=False):
        for d in self.docs:
            if _matches(d, flt):
                d.update(copy.deepcopy(update["$set"]))
                return
        if upsert:
            new = dict(flt)
            new.update(copy.deepcopy(update["$set"]))
            self.docs.append(new)

    def update_many(self, flt, update):
        for d in self.docs:
            if _matches(d, flt):
                d.update(copy.deepcopy(update["$set"]))

    def delete_many(self, flt):
        self.docs = [d for d in self.docs if not _matches(d, flt)]


class FakeDB(dict):
    def __missing__(self, name):
        self[name] = FakeCollection()
        return self[name]


def _trade(i):
    minute = i % 60
    hour = 10 + (i // 60) % 5
    return {
        "trade_id": f"PT-{uuid.uuid4().hex[:6]}-{i}", "symbol": "RELIANCE", "side": "BUY", "quantity": 1,
        "entry_price": 100.0, "exit_price": 101.0, "gross_pnl": 1.0, "net_pnl": 0.8, "return_pct": 0.8,
        "entry_time": "2026-12-10 09:30:00", "exit_time": f"2026-12-{10 + i // 300:02d} {hour:02d}:{minute:02d}:00",
        "exit_reason": "TARGET_HIT", "strategy": "s", "instrument_type": "EQUITY", "is_win": True,
        "execution_type": "AUTO",
    }


def _session_with_history(n, db=None):
    name = f"HistUser_{uuid.uuid4().hex[:8]}"
    sess = PaperTradingSession(user_name=name, db=db)
    trades = [_trade(i) for i in range(n)]
    trades.sort(key=lambda t: t["exit_time"], reverse=True)  # engine keeps newest first
    sess.closed_trades = trades
    return sess


class BoundedDocumentTests(unittest.TestCase):
    def test_sqlite_doc_is_bounded_and_reload_restores_full_history(self):
        sess = _session_with_history(450)
        sess.save_to_db()
        record = pe._load_local_paper_record(sess.user_name)
        self.assertEqual(len(record["session"]["closed_trades"]), SESSION_DOC_RECENT_TRADES)
        self.assertEqual(record["session"]["closed_trades"][0]["trade_id"], sess.closed_trades[0]["trade_id"],
                         "the embedded slice must be the most recent trades")

        with pe._DATASTORE_LOCK:  # prove SQLite alone is enough
            pe.LOCAL_USER_DATASTORE["trades"].pop(sess.user_name, None)
        reloaded = PaperTradingSession(user_name=sess.user_name)
        self.assertEqual(len(reloaded.closed_trades), 450)
        self.assertEqual([t["trade_id"] for t in reloaded.closed_trades], [t["trade_id"] for t in sess.closed_trades])

    def test_mongo_doc_is_bounded_and_reload_restores_full_history(self):
        db = FakeDB()
        sess = _session_with_history(300, db=db)
        sess.save_to_db()
        mongo_doc = db["paper_sessions"].find_one({"user_name": sess.user_name})
        self.assertEqual(len(mongo_doc["closed_trades"]), SESSION_DOC_RECENT_TRADES)
        self.assertEqual(len(db["paper_trades"].find({"user_name": sess.user_name})), 300)

        # Second save must not rewrite already-synced trades
        with patch.object(db["paper_trades"], "update_one", wraps=db["paper_trades"].update_one) as up:
            sess.save_to_db()
        self.assertEqual(up.call_count, 0)

        # Reload with only MongoDB holding the history
        pe._purge_local_trade_history(sess.user_name)
        with pe._DATASTORE_LOCK:
            pe.LOCAL_USER_DATASTORE["trades"].pop(sess.user_name, None)
        reloaded = PaperTradingSession(user_name=sess.user_name, db=db)
        self.assertEqual(len(reloaded.closed_trades), 300)

    def test_old_format_document_with_embedded_history_still_loads_fully(self):
        db = FakeDB()
        name = f"LegacyUser_{uuid.uuid4().hex[:8]}"
        trades = sorted([_trade(i) for i in range(250)], key=lambda t: t["exit_time"], reverse=True)
        db["paper_sessions"].docs.append({"user_name": name, "status": "IDLE", "closed_trades": trades,
                                          "account": {"initial_capital": 100000.0}, "positions": [], "logs": []})
        sess = PaperTradingSession(user_name=name, db=db)
        self.assertEqual(len(sess.closed_trades), 250)
        sess.save_to_db()  # migration: trades move to the per-trade collection, doc gets trimmed
        self.assertEqual(len(db["paper_trades"].find({"user_name": name})), 250)
        self.assertEqual(len(db["paper_sessions"].find_one({"user_name": name})["closed_trades"]), SESSION_DOC_RECENT_TRADES)

    def test_doc_keeps_full_history_if_mongo_trade_sync_fails(self):
        db = FakeDB()
        sess = _session_with_history(150, db=db)
        with patch.object(db["paper_trades"], "update_one", side_effect=RuntimeError("atlas down")):
            sess.save_to_db()
        # Session doc write never happened in that failed attempt; next healthy save syncs then trims
        sess.save_to_db()
        self.assertEqual(len(db["paper_trades"].find({"user_name": sess.user_name})), 150)
        self.assertEqual(len(db["paper_sessions"].find_one({"user_name": sess.user_name})["closed_trades"]), SESSION_DOC_RECENT_TRADES)


class ResetTests(unittest.TestCase):
    def test_reset_purges_history_so_old_trades_never_come_back(self):
        db = FakeDB()
        sess = _session_with_history(120, db=db)
        sess.save_to_db()
        sess.reset(100000.0)
        sess.save_to_db()
        self.assertEqual(db["paper_trades"].find({"user_name": sess.user_name}), [])
        reloaded = PaperTradingSession(user_name=sess.user_name, db=db)
        self.assertEqual(reloaded.closed_trades, [])

    def test_reset_marker_filters_trades_left_in_an_unreachable_store(self):
        sess = _session_with_history(5)
        sess._history_reset_at = "2099-01-01 00:00:00"
        trades = sess._load_full_trade_history(sess.closed_trades)
        self.assertEqual(trades, [])


class ThrottledSaveTests(unittest.TestCase):
    def test_price_only_ticks_do_not_save_but_meaningful_changes_do(self):
        sess = _session_with_history(3)
        sess.save_to_db()
        with patch.object(sess, "save_to_db") as save:
            self.assertFalse(sess.save_if_changed())
            sess.positions.append({"trade_id": "X1", "stop_loss": 90.0, "target_price": 120.0, "quantity": 1})
            self.assertTrue(sess.save_if_changed())
        self.assertEqual(save.call_count, 1)

    def test_price_only_state_is_still_saved_periodically(self):
        sess = _session_with_history(3)
        sess.save_to_db()
        sess._last_saved_at = time.time() - 61
        with patch.object(sess, "save_to_db") as save:
            self.assertTrue(sess.save_if_changed())
        save.assert_called_once()


class DatastoreFlushTests(unittest.TestCase):
    def test_disk_writes_are_coalesced(self):
        with patch.object(pe, "save_datastore_to_disk") as write:
            pe.request_datastore_flush(force=True)
            for _ in range(10):
                pe.request_datastore_flush()
            self.assertEqual(write.call_count, 1, "writes within the interval must be coalesced")
            with pe._DATASTORE_LOCK:
                pe._datastore_flush_state["last_flush"] = time.time() - pe.DATASTORE_FLUSH_INTERVAL_SECS - 1
            self.assertTrue(pe.flush_datastore_if_dirty())
            self.assertEqual(write.call_count, 2)


if __name__ == "__main__":
    unittest.main()


def test_health_reports_whether_paper_trades_reach_the_database():
    """A silently disconnected paper engine lost weeks of trades; health must expose it."""
    import fingroww_market_server as srv

    session = pe.PaperTradingSession("HealthProbeProfile", db=FakeDB())
    pe.PAPER_DB_STATUS.update(connected=False, last_write=None, error=None)
    session.save_to_db()
    with patch.object(srv.paper_manager, "db", FakeDB()):
        body = srv.app.test_client().get("/api/v2/health").get_json()
    assert body["paper_db_connected"] is True
    assert body["paper_db_last_write"]
    assert body["paper_db_error"] is None


def test_paper_engine_borrows_auth_database_when_its_own_connect_fails():
    import fingroww_market_server as srv
    from backend.database import db_manager

    client = {"fingroww_db": FakeDB()}
    with patch.object(srv.paper_manager, "db", None), patch.object(db_manager, "init"), \
            patch.object(db_manager, "_mongo_client", client, create=True), \
            patch.object(srv.paper_manager, "set_db") as set_db:
        srv._attach_paper_db_from_auth_layer()
    set_db.assert_called_once_with(client["fingroww_db"])
