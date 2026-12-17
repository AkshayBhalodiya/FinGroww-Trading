"""CORS allowlist, client IP, per-account auth limits, SSE stream tickets, profile-name validation."""
import time
from types import SimpleNamespace

import pytest

from backend import net_security as ns


def _req(xff=None, remote="10.0.0.9"):
    headers = {"X-Forwarded-For": xff} if xff else {}
    return SimpleNamespace(headers=headers, remote_addr=remote)


def test_allowed_origin_allowlist():
    assert ns.allowed_origin("https://fin-groww-trading.vercel.app") == "https://fin-groww-trading.vercel.app"
    assert ns.allowed_origin("http://localhost:8787")
    assert ns.allowed_origin("https://fin-groww-trading-git-dev-abc.vercel.app")
    assert ns.allowed_origin("https://evil.example.com") is None
    assert ns.allowed_origin("https://fin-groww-trading.vercel.app.evil.com") is None
    assert ns.allowed_origin(None) is None


@pytest.mark.parametrize("origin", [
    "https://fingroww.tech", "https://www.fingroww.tech", "https://api.fingroww.tech",
    "https://fin-groww-trading.vercel.app", "https://fingroww-trading.onrender.com",
])
def test_every_production_frontend_is_allowed(origin, client):
    r = client.options("/api/paper/state", headers={"Origin": origin})
    assert r.headers.get("Access-Control-Allow-Origin") == origin


def test_lookalike_domains_rejected():
    for origin in ("https://fingroww.tech.evil.com", "https://evilfingroww.tech", "http://fingroww.tech"):
        assert ns.allowed_origin(origin) is None


def test_allowed_origin_env_extra(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://staging.example.com")
    assert ns.allowed_origin("https://staging.example.com")


def test_client_ip_trusted_hops(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    assert ns.client_ip(_req("1.1.1.1, 2.2.2.2")) == "1.1.1.1"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert ns.client_ip(_req("spoofed, 2.2.2.2")) == "2.2.2.2"
    monkeypatch.delenv("TRUSTED_PROXY_HOPS")
    assert ns.client_ip(_req("<img src=x onerror=alert(1)>")) == "10.0.0.9"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    assert ns.client_ip(_req()) == "10.0.0.9"


def test_limiter_blocks_over_limit():
    lim = ns.SlidingWindowLimiter()
    assert all(lim.hit("k", 3, 60) for _ in range(3))
    assert lim.hit("k", 3, 60) is False
    assert lim.hit("other", 3, 60) is True


def test_stream_ticket_roundtrip_and_expiry(monkeypatch):
    t = ns.issue_stream_ticket("jwt-abc")
    assert ns.resolve_stream_ticket(t) == "jwt-abc"
    assert ns.resolve_stream_ticket("bogus") is None
    real = time.time
    monkeypatch.setattr(ns.time, "time", lambda: real() + ns.STREAM_TICKET_TTL + 1)
    assert ns.resolve_stream_ticket(t) is None


@pytest.fixture
def client():
    import fingroww_market_server as srv
    srv.app.testing = True
    return srv.app.test_client()


def test_cors_headers_only_for_allowed_origins(client):
    ok = client.options("/api/health", headers={"Origin": "https://fin-groww-trading.vercel.app"})
    assert ok.headers.get("Access-Control-Allow-Origin") == "https://fin-groww-trading.vercel.app"
    bad = client.options("/api/paper/state", headers={"Origin": "https://evil.example.com"})
    assert "Access-Control-Allow-Origin" not in bad.headers
    r = client.get("/api/market-status", headers={"Origin": "https://evil.example.com"})
    assert "Access-Control-Allow-Origin" not in r.headers
    assert "frame-ancestors" in r.headers.get("Content-Security-Policy", "")


def test_stream_ticket_requires_auth(client):
    assert client.post("/api/paper/stream-ticket").status_code == 401
    r = client.post("/api/paper/stream-ticket", headers={"Authorization": "Bearer some.jwt.value"})
    data = r.get_json()
    assert data["ok"] and ns.resolve_stream_ticket(data["ticket"]) == "some.jwt.value"


def test_per_account_login_limit(client):
    import fingroww_market_server as srv
    srv.app.testing = False
    try:
        email = f"limit_{time.time_ns()}@example.com"

        def attempt(ip):
            return client.post("/api/v2/auth/login", json={"email": email, "password": "wrong"},
                               headers={"X-Forwarded-For": ip}).status_code

        attacker = [attempt("9.9.9.9") for _ in range(12)]
        assert attacker.count(429) == 2
        assert attempt("7.7.7.7") != 429  # the real owner is not locked out
    finally:
        srv.app.testing = True


def test_account_limit_bounds_ip_rotation():
    email = f"rotate_{time.time_ns()}@example.com"
    allowed = [ns.account_allowed("/api/v2/auth/login", email, f"1.2.{i}.1") for i in range(60)]
    assert allowed.count(True) == 50


def test_profile_name_validation():
    from fingroww_paper_engine import MultiUserPaperSessionManager
    mgr = MultiUserPaperSessionManager()
    _, err = mgr.create_profile('<img src=x onerror=alert(1)>')
    assert err and "may only contain" in err
    _, err = mgr.create_profile("x" * 65)
    assert err and "may only contain" in err
