import time
import fingroww_market_server as srv
from routes import market_routes as mr


def _quote(price, pch):
    return {"lastPrice": price, "pChange": pch, "volume": 1000, "source": "NSE"}


def test_slow_quotes_keep_the_set_stable(monkeypatch):
    monkeypatch.setattr(srv.app, "testing", True)
    monkeypatch.setattr(mr, "_movers_cache", {"ts": 0.0, "payload": None})
    mr._mover_quotes.clear()
    syms = list(mr._MOVERS_SECTOR_MAP)[:6]
    # first refresh: only 3 symbols answer in time
    monkeypatch.setattr(srv, "resolve_quote", lambda s: _quote(100, 1.0) if s in syms[:3] else None)
    d1 = srv.app.test_client().get("/api/market/movers?force=1").get_json()
    assert d1["count"] == 3
    # next refresh: the other 3 answer, the first 3 time out -> the earlier quotes are still used
    monkeypatch.setattr(srv, "resolve_quote", lambda s: _quote(200, -1.0) if s in syms[3:] else None)
    d2 = srv.app.test_client().get("/api/market/movers?force=1").get_json()
    assert d2["count"] == 6
    assert d2["tracked"] == len(mr._MOVERS_SECTOR_MAP)
    assert {s["symbol"] for s in d2["stocks"]} == set(syms)


def test_old_quotes_expire(monkeypatch):
    monkeypatch.setattr(srv.app, "testing", True)
    monkeypatch.setattr(mr, "_movers_cache", {"ts": 0.0, "payload": None})
    mr._mover_quotes.clear()
    sym = next(iter(mr._MOVERS_SECTOR_MAP))
    mr._mover_quotes[sym] = (time.time() - mr._MOVER_MAX_AGE_S - 5, {"symbol": sym, "sector": "X", "lastPrice": 1, "change": 0, "pChange": 0, "dayHigh": 1, "dayLow": 1, "volume": 1, "turnoverCr": 0, "source": "NSE"})
    monkeypatch.setattr(srv, "resolve_quote", lambda s: None)
    d = srv.app.test_client().get("/api/market/movers?force=1").get_json()
    assert d.get("count", 0) == 0 or sym not in {s["symbol"] for s in d.get("stocks", [])}
