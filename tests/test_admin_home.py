import fingroww_paper_engine  # noqa: F401
import uuid
from unittest.mock import patch

import fingroww_market_server as srv
from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_home_service as home
from backend.services import trading_control_service as tcs


def _user(role="trader", status="active"):
    uid = "USR-HM" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": "Home Test", "role": role,
         "password_hash": hash_password("Passw0rd!x"), "account_status": status, "subscription_plan": "free"}
    db_manager.collection("users").insert_one(d)
    return d


def _actor(d):
    return {"user_id": d["user_id"], "role": d["role"], "email": d["email"]}


def _call(actor, path):
    with patch("backend.services.auth_service.get_user_from_access_token", return_value=actor):
        return srv.app.test_client().get(path, headers={"Authorization": "Bearer x"})


def test_home_for_super_admin_has_control_room_keys():
    d = _user("super_admin")
    try:
        out = home.get_home(_actor(d))
        for k in ("role", "kill_switch", "open_tickets", "suspended_users", "pending_approvals", "security_events", "market_feed"):
            assert k in out
        assert out["role"] == "super_admin" and "my_requests" not in out
        assert set(out["kill_switch"]) == {"on", "reason"} and isinstance(out["security_events"], list)
        assert "status" in out["market_feed"] and "as_of" in out["market_feed"]
    finally:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})


def test_home_for_admin_has_queue_keys_and_no_security_events():
    d = _user("admin"); a = _actor(d)
    try:
        row = tcs.create_approval(a, "user_delete", {"user_id": "nobody"}, "Delete nobody")
        out = home.get_home(a)
        assert out["role"] == "admin" and "security_events" not in out and "pending_approvals" not in out
        assert [r["approval_id"] for r in out["my_requests"]] == [row["approval_id"]]
        assert set(out["my_requests"][0]) == {"approval_id", "summary", "status"}
    finally:
        db_manager.collection("admin_approvals").delete_many({"requested_by": d["user_id"]})
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})


def test_home_counts_suspended_users():
    d = _user("admin"); s = None
    try:
        before = home.get_home(_actor(d))["suspended_users"]
        s = _user("trader", "suspended")
        assert home.get_home(_actor(d))["suspended_users"] == before + 1
    finally:
        for x in (d, s):
            if x:
                db_manager.collection("users").delete_one({"user_id": x["user_id"]})


def test_home_forbidden_for_trader_and_ok_for_admin():
    t = _user("trader"); a = _user("admin")
    try:
        assert _call(_actor(t), "/api/v2/admin/home").status_code == 403
        r = _call(_actor(a), "/api/v2/admin/home")
        assert r.status_code == 200 and r.get_json()["home"]["role"] == "admin"
    finally:
        for x in (t, a):
            db_manager.collection("users").delete_one({"user_id": x["user_id"]})


def test_home_recent_activity_latest_first_for_both_roles():
    d = _user("admin"); marks = []
    try:
        for i, ts in enumerate(("2026-12-01T10:00:00", "2026-12-03T10:00:00", "2026-12-02T10:00:00")):
            aid = f"AUD-HOMETEST{i}"; marks.append(aid)
            db_manager.collection("audit_logs").insert_one({"audit_id": aid, "actor_user_id": "x", "actor_role": "admin", "action": "ADMIN_USER_UPDATE", "resource": f"users/{i}", "timestamp": "2099-01-0%dT00:00:00" % (i + 1)})
        for role in ("admin", "super_admin"):
            out = home.get_home({"user_id": d["user_id"], "role": role, "email": d["email"]})
            acts = out["recent_activity"]
            assert 0 < len(acts) <= 8 and set(acts[0]) == {"action", "resource", "actor_role", "timestamp"}
            assert [a["timestamp"] for a in acts] == sorted((a["timestamp"] for a in acts), reverse=True)
            assert acts[0]["resource"] == "users/2"
    finally:
        for m in marks:
            db_manager.collection("audit_logs").delete_one({"audit_id": m})
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})
