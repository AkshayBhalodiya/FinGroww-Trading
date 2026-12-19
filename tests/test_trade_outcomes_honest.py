import fingroww_market_server as srv


def test_trade_outcomes_never_fabricated(monkeypatch):
    monkeypatch.setattr(srv.app, "testing", True)
    monkeypatch.setattr(srv, "mongo_db", None, raising=False)
    monkeypatch.setitem(srv.local_datastore, "signals", [])
    monkeypatch.setattr(srv, "get_scanner_live_quotes", lambda: {}, raising=False)
    res = srv.app.test_client().get("/api/trade-outcomes")
    d = res.get_json()
    assert d["recent_outcomes"] == []
    assert d["win_rate_percent"] is None
    assert d["profit_factor"] is None
    assert d["total_evaluated_trades"] == 0


def test_trade_outcomes_counts_real_closed(monkeypatch):
    monkeypatch.setattr(srv.app, "testing", True)
    sigs = [
        {"signal_id": "a", "symbol": "X", "status": "TARGET_HIT", "pnl": 10, "entry_price": 100},
        {"signal_id": "b", "symbol": "Y", "status": "SL_HIT", "pnl": -5, "entry_price": 100},
        {"signal_id": "c", "symbol": "Z", "status": "TARGET_HIT", "pnl": 10, "entry_price": 100},
    ]
    monkeypatch.setattr(srv, "mongo_db", None, raising=False)
    monkeypatch.setitem(srv.local_datastore, "signals", sigs)
    monkeypatch.setattr(srv, "get_scanner_live_quotes", lambda: {}, raising=False)
    d = srv.app.test_client().get("/api/trade-outcomes").get_json()
    assert d["total_evaluated_trades"] == 3
    assert d["win_rate_percent"] == 66.7
    assert d["profit_factor"] == 4.0
