import fingroww_paper_engine  # noqa: F401  (loads the engine package in the right order)
import uuid

import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import trading_control_service as tcs

ADMIN = {"user_id": "USR-ADM-AP", "role": "admin", "email": "adm@example.com"}


def _user(role="trader"):
    uid = "USR-AP" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": "Approval Test", "role": role,
         "password_hash": hash_password("Passw0rd!x"), "account_status": "active", "subscription_plan": "free"}
    db_manager.collection("users").insert_one(d)
    return d


def _exists(uid):
    return db_manager.collection("users").find_one({"user_id": uid}) is not None


def _cleanup(*docs):
    for d in docs:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})
    db_manager.collection("admin_approvals").delete_many({"requested_by": ADMIN["user_id"]})


def test_requires_approval_only_for_non_super():
    assert tcs.requires_approval({"role": "admin"}) is True
    assert tcs.requires_approval({"role": "super_admin"}) is False


def test_super_admin_approval_deletes_user():
    sup, t = _user("super_admin"), _user()
    try:
        row = tcs.create_approval(ADMIN, "user_delete", {"user_id": t["user_id"]}, "Delete user")
        assert _exists(t["user_id"])
        res = tcs.review_approval(sup, row["approval_id"], True)
        assert not _exists(t["user_id"])
        assert res["approval"]["status"] == "approved"
    finally:
        _cleanup(sup, t)


def test_reject_leaves_user():
    sup, t = _user("super_admin"), _user()
    try:
        row = tcs.create_approval(ADMIN, "user_delete", {"user_id": t["user_id"]}, "Delete user")
        res = tcs.review_approval(sup, row["approval_id"], False)
        assert _exists(t["user_id"]) and res["approval"]["status"] == "rejected"
    finally:
        _cleanup(sup, t)


def test_approve_twice_conflicts():
    sup, t = _user("super_admin"), _user()
    try:
        row = tcs.create_approval(ADMIN, "user_delete", {"user_id": t["user_id"]}, "Delete user")
        tcs.review_approval(sup, row["approval_id"], True)
        with pytest.raises(tcs.ControlError) as e:
            tcs.review_approval(sup, row["approval_id"], True)
        assert e.value.status_code == 409
    finally:
        _cleanup(sup, t)


def test_approve_after_target_gone_stays_pending():
    sup, t = _user("super_admin"), _user()
    try:
        row = tcs.create_approval(ADMIN, "user_delete", {"user_id": t["user_id"]}, "Delete user")
        db_manager.collection("users").delete_one({"user_id": t["user_id"]})
        with pytest.raises(tcs.ControlError) as e:
            tcs.review_approval(sup, row["approval_id"], True)
        assert e.value.status_code == 404
        assert db_manager.collection("admin_approvals").find_one({"approval_id": row["approval_id"]})["status"] == "pending"
    finally:
        _cleanup(sup, t)


def test_cannot_approve_delete_of_last_super_admin():
    sup = _user("super_admin")
    others = list(db_manager.collection("users").find({"role": "super_admin", "user_id": {"$ne": sup["user_id"]}}))
    if others:
        pytest.skip("other super admins exist in this database; last-super guard not reachable")
    actor = _user("super_admin")
    try:
        row = tcs.create_approval(ADMIN, "user_delete", {"user_id": sup["user_id"]}, "Delete the only super admin")
        db_manager.collection("users").delete_one({"user_id": actor["user_id"]})
        with pytest.raises(tcs.ControlError) as e:
            tcs.review_approval(actor, row["approval_id"], True)
        assert e.value.status_code in (400, 404)
        assert _exists(sup["user_id"])
    finally:
        _cleanup(sup, actor)


def test_plan_price_approval_updates_price():
    sup = _user("super_admin")
    code = "t" + uuid.uuid4().hex[:6]
    db_manager.collection("plans").insert_one({"plan_code": code, "name": "T", "price_inr": 100.0, "billing_cycle": "monthly", "is_active": True})
    try:
        row = tcs.create_approval(ADMIN, "plan_price", {"plan_code": code, "price_inr": 249.0}, "Price 100 to 249")
        tcs.review_approval(sup, row["approval_id"], True)
        assert db_manager.collection("plans").find_one({"plan_code": code})["price_inr"] == 249.0
    finally:
        db_manager.collection("plans").delete_one({"plan_code": code})
        _cleanup(sup)


# ---- Task 2: routes ----------------------------------------------------------
from unittest.mock import patch

import fingroww_market_server as srv


def _call(actor, method, path, **kw):
    with patch("backend.services.auth_service.get_user_from_access_token", return_value=actor):
        return getattr(srv.app.test_client(), method)(path, headers={"Authorization": "Bearer x"}, **kw)


def _staff(role):
    d = _user(role)
    return {"user_id": d["user_id"], "role": role, "email": d["email"]}, d


def _pending_for(user_id):
    return list(db_manager.collection("admin_approvals").find({"requested_by": user_id, "status": "pending"}))


def test_admin_delete_user_returns_202_and_keeps_user():
    a, ad = _staff("admin"); t = _user()
    try:
        r = _call(a, "delete", f"/api/v2/admin/users/{t['user_id']}")
        assert r.status_code == 202 and r.get_json()["approval_required"] is True
        assert _exists(t["user_id"]) and len(_pending_for(a["user_id"])) == 1
    finally:
        db_manager.collection("admin_approvals").delete_many({"requested_by": a["user_id"]}); _cleanup(ad, t)


def test_super_admin_delete_user_still_deletes():
    s, sd = _staff("super_admin"); t = _user()
    try:
        r = _call(s, "delete", f"/api/v2/admin/users/{t['user_id']}")
        assert r.status_code == 200 and not _exists(t["user_id"])
    finally:
        _cleanup(sd, t)


def test_admin_bulk_delete_returns_202_but_suspend_is_immediate():
    a, ad = _staff("admin"); t = _user()
    try:
        r = _call(a, "post", "/api/v2/admin/users/bulk", json={"user_ids": [t["user_id"]], "action": "delete"})
        assert r.status_code == 202 and _exists(t["user_id"])
        r2 = _call(a, "post", "/api/v2/admin/users/bulk", json={"user_ids": [t["user_id"]], "action": "suspend", "reason": "testing suspension"})
        assert r2.status_code == 200
    finally:
        db_manager.collection("admin_approvals").delete_many({"requested_by": a["user_id"]}); _cleanup(ad, t)


def test_admin_bulk_delete_with_no_ids_creates_nothing():
    a, ad = _staff("admin")
    try:
        r = _call(a, "post", "/api/v2/admin/users/bulk", json={"user_ids": [], "action": "delete"})
        assert r.status_code in (400, 422) and _pending_for(a["user_id"]) == []
    finally:
        _cleanup(ad)


def _plan(price=100.0):
    code = "t" + uuid.uuid4().hex[:6]
    db_manager.collection("plans").insert_one({"plan_code": code, "name": "Test plan", "price_inr": price, "billing_cycle": "monthly", "is_active": True})
    return code


def test_admin_plan_price_change_needs_approval_other_edits_do_not():
    a, ad = _staff("admin"); code = _plan(100.0)
    try:
        r = _call(a, "put", f"/api/v2/admin/plans/{code}", json={"price_inr": 249})
        assert r.status_code == 202
        assert db_manager.collection("plans").find_one({"plan_code": code})["price_inr"] == 100.0
        r2 = _call(a, "put", f"/api/v2/admin/plans/{code}", json={"name": "Renamed plan"})
        assert r2.status_code == 200
        r3 = _call(a, "put", f"/api/v2/admin/plans/{code}", json={"price_inr": 100})
        assert r3.status_code == 200
    finally:
        db_manager.collection("plans").delete_one({"plan_code": code})
        db_manager.collection("admin_approvals").delete_many({"requested_by": a["user_id"]}); _cleanup(ad)


def test_admin_sees_only_own_approvals_super_sees_all():
    a, ad = _staff("admin"); s, sd = _staff("super_admin")
    try:
        mine = tcs.create_approval(a, "user_delete", {"user_id": "x"}, "mine")
        other = tcs.create_approval({"user_id": "USR-OTHER-AP", "role": "admin", "email": "o@example.com"}, "user_delete", {"user_id": "y"}, "theirs")
        ids = {x["approval_id"] for x in _call(a, "get", "/api/v2/admin/approvals").get_json()["approvals"]}
        assert mine["approval_id"] in ids and other["approval_id"] not in ids
        ids2 = {x["approval_id"] for x in _call(s, "get", "/api/v2/admin/approvals").get_json()["approvals"]}
        assert {mine["approval_id"], other["approval_id"]} <= ids2
    finally:
        db_manager.collection("admin_approvals").delete_many({"requested_by": {"$in": [a["user_id"], "USR-OTHER-AP"]}}); _cleanup(ad, sd)


def test_admin_cannot_even_request_delete_of_another_admin():
    a, ad = _staff("admin"); other = _user("admin")
    try:
        r = _call(a, "delete", f"/api/v2/admin/users/{other['user_id']}")
        assert r.status_code == 403 and _pending_for(a["user_id"]) == []
        r2 = _call(a, "post", "/api/v2/admin/users/bulk", json={"user_ids": [other["user_id"]], "action": "delete"})
        assert r2.status_code == 403 and _pending_for(a["user_id"]) == []
    finally:
        _cleanup(ad, other)
