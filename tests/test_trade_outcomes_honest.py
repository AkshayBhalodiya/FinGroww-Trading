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


def _rows(n=400, seed=1):
    import random
    random.seed(seed)
    rows, p = [], 100.0
    for i in range(n):
        o = p
        p = p * (1 + random.gauss(0.0004, 0.01))
        rows.append({"t": 1600000000000 + i * 86400000, "o": o, "h": max(o, p) * 1.004, "l": min(o, p) * 0.996, "c": p, "v": 1000})
    return rows


def test_backtest_refuses_invented_prices():
    import pytest
    import fingroww_paper_engine as pe
    with pytest.raises(ValueError):
        pe.PaperTradingEngine.run_backtest("X", "breakout", 100000, [], "MODERATE", 2)


def test_backtest_deterministic_and_wins_match_pnl():
    import fingroww_paper_engine as pe
    a = pe.PaperTradingEngine.run_backtest("X", "80% pullback", 100000, _rows(), "MODERATE", 2)
    b = pe.PaperTradingEngine.run_backtest("X", "80% pullback", 100000, _rows(), "MODERATE", 2)
    assert a["win_rate"] == b["win_rate"] and a["net_profit_loss"] == b["net_profit_loss"]
    assert all(t["is_win"] == (t["net_pnl"] > 0) for t in a["trades_sample"])
