import fingroww_paper_engine  # noqa: F401
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import fingroww_market_server as srv
from backend.services import entitlements_service as ent


def _u(plan="free", role="trader", expires=None):
    return {"user_id": "USR-ENT", "role": role, "email": "e@example.com", "subscription_plan": plan, "subscription_expires_at": expires}


def _call(user, method, path, **kw):
    with patch("backend.services.auth_service.get_user_from_access_token", return_value=user):
        return getattr(srv.app.test_client(), method)(path, headers={"Authorization": "Bearer x"}, **kw)


def test_tier_by_plan_role_and_expiry():
    assert ent.user_tier(_u("free")) == 0
    assert ent.user_tier(_u("pro_algo_swarm")) == 1
    assert ent.user_tier(_u("elite_master")) == 2
    assert ent.user_tier(_u("free", role="admin")) == 2 and ent.user_tier(_u("free", role="super_admin")) == 2
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    assert ent.user_tier(_u("elite_master", expires=past)) == 0
    assert ent.user_tier(_u("elite_master", expires=future)) == 2


def test_get_entitlements_lists_locked_features_with_plan_names():
    free = ent.get_entitlements(_u("free"))
    assert free["plan_name"] == "Free Starter" and free["features"]["backtest"] == {"allowed": False, "required_plan": "Pro Trader Algo"}
    assert free["features"]["broker"]["required_plan"] == "Elite Master"
    pro = ent.get_entitlements(_u("pro_algo_swarm"))
    assert pro["features"]["backtest"]["allowed"] is True and pro["features"]["broker"]["allowed"] is False
    assert all(f["allowed"] for f in ent.get_entitlements(_u("elite_master"))["features"].values())


def test_entitlements_endpoint():
    r = _call(_u("free"), "get", "/api/v2/me/entitlements")
    assert r.status_code == 200 and r.get_json()["entitlements"]["features"]["backtest"]["allowed"] is False


def test_free_user_blocked_from_pro_and_elite_routes_with_plan_required():
    r = _call(_u("free"), "post", "/api/paper/backtest", json={"symbol": "NIFTY 50"})
    j = r.get_json()
    assert r.status_code == 403 and j["error"] == "plan_required" and j["required_plan"] == "Pro Trader Algo" and j["feature"] == "backtest"
    r2 = _call(_u("free"), "get", "/api/broker/status")
    assert r2.status_code == 403 and r2.get_json()["required_plan"] == "Elite Master"
    assert _call(_u("free"), "get", "/api/agents/status").status_code == 403


def test_pro_user_passes_pro_gate_but_not_elite_gate():
    assert ent.check(_u("pro_algo_swarm"), "backtest") is None
    r = _call(_u("pro_algo_swarm"), "get", "/api/broker/status")
    assert r.status_code == 403 and r.get_json()["required_plan"] == "Elite Master"
    assert ent.check(_u("elite_master"), "broker") is None and ent.check(_u("free", role="admin"), "ai_swarm") is None


def test_anonymous_gets_401_on_gated_route():
    assert srv.app.test_client().get("/api/broker/status").status_code == 401


def test_free_user_cannot_start_auto_trading_or_use_setup_scanner_or_radar_signals():
    for method, path, feature in (
        ("post", "/api/paper/session/start", "auto_trading"),
        ("post", "/api/paper/start", "auto_trading"),
        ("get", "/api/paper/session/scan", "setup_alerts"),
        ("get", "/api/paper/scan", "setup_alerts"),
        ("get", "/api/signals?status=ACTIVE&limit=5", "setup_alerts"),
    ):
        r = _call(_u("free"), method, path)
        j = r.get_json()
        assert r.status_code == 403 and j["error"] == "plan_required" and j["feature"] == feature and j["required_plan"] == "Pro Trader Algo", path


def test_pro_and_staff_pass_these_gates_and_manual_paper_trading_stays_open_for_free():
    for feature in ("auto_trading", "setup_alerts"):
        assert ent.check(_u("pro_algo_swarm"), feature) is None and ent.check(_u("free", role="admin"), feature) is None
    hist = _call(_u("free"), "get", "/api/signals?limit=5")  # history (the Live Arena's saved-signals table) stays open
    assert hist.status_code == 200
    r = _call(_u("free"), "post", "/api/paper/manual-order", json={})
    assert not (r.status_code == 403 and (r.get_json() or {}).get("error") == "plan_required")
    assert not (_call(_u("free"), "get", "/api/paper/session/state").status_code == 403)


def test_cagr_for_an_account_that_goes_to_zero_or_below_is_minus_100_not_a_crash():
    from paper_engine.engine import _cagr_pct
    assert _cagr_pct(-5000.0, 100000.0, 5.0) == -100.0
    assert _cagr_pct(0.0, 100000.0, 5.0) == -100.0
    assert _cagr_pct(200000.0, 100000.0, 1.0) == 100.0
