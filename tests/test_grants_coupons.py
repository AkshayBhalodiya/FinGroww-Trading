import uuid
from datetime import datetime, timedelta, timezone
import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_service, grants_service as g

ADMIN = {"user_id": "USR-GADM", "role": "admin"}


def _u(role="trader"):
    uid = "USR-GR" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": "Grant Test", "role": role,
         "password_hash": hash_password("Passw0rd!x"), "account_status": "active", "subscription_plan": "free"}
    db_manager.collection("users").insert_one(d)
    return d


def _get(uid):
    return db_manager.collection("users").find_one({"user_id": uid})


@pytest.fixture(autouse=True)
def _clean():
    yield
    for c in ("coupons", "coupon_redemptions", "plan_requests"):
        db_manager.collection(c).delete_many({"code": "TESTCODE"} if c != "plan_requests" else {"full_name": "Grant Test"})
    db_manager.collection("coupons").delete_many({"code": {"$in": ["TESTCODE", "ONEUSE", "OLDCODE"]}})
    db_manager.collection("coupon_redemptions").delete_many({"code": {"$in": ["TESTCODE", "ONEUSE", "OLDCODE"]}})


def test_grant_with_expiry_then_auto_downgrade():
    u = _u()
    try:
        g.grant_plan(ADMIN, u["user_id"], "pro_algo_swarm", 30, "Launch tester")
        doc = _get(u["user_id"])
        assert doc["subscription_plan"] == "pro_algo_swarm" and doc["role"] == "pro_trader" and doc["subscription_expires_at"]
        # force the end date into the past, then run the expiry
        db_manager.collection("users").update_one({"user_id": u["user_id"]}, {"$set": {"subscription_expires_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}})
        assert g.expire_due(force=True) >= 1
        doc = _get(u["user_id"])
        assert doc["subscription_plan"] == "free" and doc["role"] == "trader" and "subscription_expires_at" not in doc
        assert admin_service.list_audit_logs(action_filter="SUBSCRIPTION_EXPIRED")
    finally:
        db_manager.collection("users").delete_one({"user_id": u["user_id"]})


def test_grant_without_expiry_and_validation():
    u = _u()
    try:
        g.grant_plan(ADMIN, u["user_id"], "pro_algo_swarm", None, "Founder")
        assert "subscription_expires_at" not in _get(u["user_id"])
        with pytest.raises(g.GrantError):
            g.grant_plan(ADMIN, u["user_id"], "no_such_plan", 5, "x")
        with pytest.raises(g.GrantError):
            g.grant_plan(ADMIN, u["user_id"], "pro_algo_swarm", 99999, "x")
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.admin_update_subscription(ADMIN, u["user_id"], "no_such_plan", "x")
    finally:
        db_manager.collection("users").delete_one({"user_id": u["user_id"]})


def test_coupon_flow_limits_and_single_use():
    a, b = _u(), _u()
    try:
        g.create_coupon(ADMIN, {"code": "oneuse", "plan_code": "pro_algo_swarm", "days": 14, "max_uses": 1})
        out = g.redeem_coupon(a, "ONEUSE")
        assert out["plan_code"] == "pro_algo_swarm" and _get(a["user_id"])["subscription_plan"] == "pro_algo_swarm"
        with pytest.raises(g.GrantError):           # limit reached for the next person
            g.redeem_coupon(b, "oneuse")
        assert db_manager.collection("coupons").find_one({"code": "ONEUSE"})["used_count"] == 1
        with pytest.raises(g.GrantError):
            g.create_coupon(ADMIN, {"code": "ONEUSE", "plan_code": "pro_algo_swarm", "days": 3})  # duplicate
        for bad in ({"code": "x", "plan_code": "pro_algo_swarm", "days": 3}, {"code": "GOODONE", "plan_code": "ghost", "days": 3}, {"code": "GOODONE", "plan_code": "pro_algo_swarm", "days": 0}):
            with pytest.raises(g.GrantError):
                g.create_coupon(ADMIN, bad)
    finally:
        for x in (a, b):
            db_manager.collection("users").delete_one({"user_id": x["user_id"]})


def test_coupon_expired_inactive_and_paid_users_are_refused_with_one_message():
    a = _u()
    try:
        g.create_coupon(ADMIN, {"code": "OLDCODE", "plan_code": "pro_algo_swarm", "days": 5, "valid_until": "2020-01-01"})
        msgs = set()
        for code in ("OLDCODE", "NOPE1234"):
            with pytest.raises(g.GrantError) as e:
                g.redeem_coupon(a, code)
            msgs.add(e.value.message)
        assert len(msgs) == 1                        # an expired code looks the same as a code that never existed
        g.create_coupon(ADMIN, {"code": "TESTCODE", "plan_code": "pro_algo_swarm", "days": 5})
        g.update_coupon(ADMIN, "TESTCODE", {"is_active": False})
        with pytest.raises(g.GrantError):
            g.redeem_coupon(a, "TESTCODE")
        g.update_coupon(ADMIN, "TESTCODE", {"is_active": True})
        g.redeem_coupon(a, "TESTCODE")
        with pytest.raises(g.GrantError):            # same user, paid already
            g.redeem_coupon(a, "TESTCODE")
    finally:
        db_manager.collection("users").delete_one({"user_id": a["user_id"]})


def test_plan_request_inbox_approve_and_reject():
    a, b = _u(), _u()
    try:
        r1 = g.create_request(a, "pro_algo_swarm", "please")["request"]
        with pytest.raises(g.GrantError):
            g.create_request(a, "pro_algo_swarm")     # already pending
        r2 = g.create_request(b, "pro_algo_swarm")["request"]
        g.review_request(ADMIN, r1["request_id"], True, 60, "ok")
        assert _get(a["user_id"])["subscription_plan"] == "pro_algo_swarm"
        g.review_request(ADMIN, r2["request_id"], False, None, "not now")
        assert _get(b["user_id"])["subscription_plan"] == "free"
        with pytest.raises(g.GrantError):
            g.review_request(ADMIN, r1["request_id"], True, 60, "again")
        assert {r["status"] for r in g.list_requests() if r["request_id"] in (r1["request_id"], r2["request_id"])} == {"approved", "rejected"}
    finally:
        for x in (a, b):
            db_manager.collection("users").delete_one({"user_id": x["user_id"]})
