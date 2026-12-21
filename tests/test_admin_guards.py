import uuid
import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_service as svc


def _u(role="trader"):
    uid = "USR-AG" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": "Guard Test", "role": role,
         "password_hash": hash_password("Passw0rd!x"), "account_status": "active", "subscription_plan": "free"}
    db_manager.collection("users").insert_one(d)
    return d


def _rm(*ds):
    for d in ds:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})
        db_manager.collection("sessions").delete_many({"user_id": d["user_id"]})


def test_admin_cannot_take_over_another_admin():
    a1, a2, sup = _u("admin"), _u("admin"), _u("super_admin")
    try:
        with pytest.raises(svc.AdminServiceError) as e:
            svc.admin_update_user(a1, a2["user_id"], {"new_password": "NewPassw0rd!x"})
        assert e.value.status_code == 403
        with pytest.raises(svc.AdminServiceError):
            svc.update_user_status(a1, a2["user_id"], "suspended", "no reason really")
        svc.admin_update_user(sup, a2["user_id"], {"full_name": "Changed By Super"})   # super admin may
        svc.admin_update_user(a1, a1["user_id"], {"full_name": "My Own Name"})         # own profile is fine
    finally:
        _rm(a1, a2, sup)


def test_password_or_role_change_signs_the_user_out():
    sup, t = _u("super_admin"), _u("trader")
    try:
        db_manager.collection("sessions").insert_one({"session_id": "S-" + t["user_id"], "user_id": t["user_id"], "is_revoked": False})
        svc.admin_update_user(sup, t["user_id"], {"new_password": "NewPassw0rd!x"})
        assert db_manager.collection("sessions").find_one({"user_id": t["user_id"]})["is_revoked"] is True
        db_manager.collection("sessions").update_one({"user_id": t["user_id"]}, {"$set": {"is_revoked": False}})
        svc.admin_update_user(sup, t["user_id"], {"role": "support"})
        assert db_manager.collection("sessions").find_one({"user_id": t["user_id"]})["is_revoked"] is True
    finally:
        _rm(sup, t)


def test_last_super_admin_is_protected_everywhere():
    existing = db_manager.collection("users").count_documents({"role": "super_admin", "account_status": "active"})
    if existing:
        pytest.skip("other super admins exist in this store")
    only, other = _u("super_admin"), _u("super_admin")
    try:
        db_manager.collection("users").update_one({"user_id": other["user_id"]}, {"$set": {"account_status": "suspended"}})
        with pytest.raises(svc.AdminServiceError):
            svc.update_user_status(other, only["user_id"], "suspended", "testing the guard")
        with pytest.raises(svc.AdminServiceError):
            svc.admin_update_user(other, only["user_id"], {"role": "trader"})
    finally:
        _rm(only, other)
