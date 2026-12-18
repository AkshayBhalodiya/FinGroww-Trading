"""Admin 'reset all paper profiles': admin-only, keeps each profile's own capital, clears money/history."""
from unittest.mock import patch

import fingroww_market_server as srv
import fingroww_paper_engine as pe


def _client():
    return srv.app.test_client()


def test_requires_admin_and_confirmation():
    c = _client()
    assert c.post("/api/paper/admin/reset-all", json={"confirm": "RESET ALL"}).status_code == 401
    with patch("backend.services.auth_service.get_user_from_access_token", return_value={"role": "trader"}):
        r = c.post("/api/paper/admin/reset-all", json={"confirm": "RESET ALL"}, headers={"Authorization": "Bearer x"})
        assert r.status_code == 403
    with patch("backend.services.auth_service.get_user_from_access_token", return_value={"role": "admin"}), \
         patch.object(srv.paper_manager, "reset_all_profiles") as reset:
        r = c.post("/api/paper/admin/reset-all", json={}, headers={"Authorization": "Bearer x"})
        assert r.status_code == 400
        reset.assert_not_called()


def test_reset_keeps_capital_and_clears_money(monkeypatch):
    mgr = pe.MultiUserPaperSessionManager(db=None)
    sess, _ = mgr.get_session("reset_probe_user")
    sess.reset(initial_capital=250000)
    sess.realized_pnl = 4200.0
    sess.total_pnl = 4200.0
    sess.available_balance = 254200.0
    sess.closed_trades = [{"trade_id": "t1", "pnl": 4200.0}]
    monkeypatch.setattr(mgr, "list_profiles", lambda: [])
    results = mgr.reset_all_profiles()
    row = next(r for r in results if r["user_name"] == "reset_probe_user")
    assert row["ok"] and row["capital"] == 250000.0
    assert row["before"] == {"total_pnl": 4200.0, "trades": 1}
    assert sess.total_pnl == 0 and sess.closed_trades == [] and sess.available_balance == 250000.0
    assert sess.status == "IDLE"


def test_admin_endpoint_runs_reset():
    with patch("backend.services.auth_service.get_user_from_access_token", return_value={"role": "super_admin", "email": "a@b.c"}), \
         patch.object(srv.paper_manager, "reset_all_profiles", return_value=[{"user_name": "u", "ok": True}]):
        r = _client().post("/api/paper/admin/reset-all", json={"confirm": "RESET ALL"}, headers={"Authorization": "Bearer x"})
    assert r.status_code == 200 and r.get_json()["reset"] == 1
