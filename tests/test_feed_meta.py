import time
from routes import market_routes as mr


def test_feed_meta_flags_delayed_yahoo_source():
    ts = time.time() - 30
    m = mr._feed_meta([{"source": "NSE Live"}, {"source": "Yahoo Finance"}], ts)
    assert m["delayed"] is True
    assert 25 <= m["age_s"] <= 40
    assert m["as_of"] == int(ts)


def test_feed_meta_live_sources_not_delayed():
    m = mr._feed_meta([{"source": "NSE Live"}, {"source": "Groww Live"}], time.time())
    assert m["delayed"] is False


def test_feed_meta_empty_is_safe():
    m = mr._feed_meta([], 0)
    assert m["as_of"] is None and m["delayed"] is False


def test_ticker_payload_has_meta(monkeypatch):
    monkeypatch.setitem(mr._ticker_cache, "ts", time.time())
    p = mr._ticker_payload([{"source": "NSE Live", "symbol": "X"}])
    assert p["ok"] and p["rows"] and "as_of" in p and p["delayed"] is False
