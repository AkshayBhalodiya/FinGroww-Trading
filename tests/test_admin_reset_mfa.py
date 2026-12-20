import uuid
import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_service, mfa_service


def _user(role="trader", mfa=False):
    uid = "USR-RM" + uuid.uuid4().hex[:6].upper()
    doc = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "role": role,
           "password_hash": hash_password("Passw0rd!x"), "account_status": "active"}
    if mfa:
        doc["mfa_enabled"] = True
    db_manager.collection("users").insert_one(doc)
    return doc


def _cleanup(*docs):
    for d in docs:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})
        db_manager.collection("sessions").delete_many({"user_id": d["user_id"]})


def test_reset_clears_mfa_revokes_sessions_and_audits():
    admin, target = _user("admin"), _user("trader")
    try:
        sec = mfa_service.begin_setup(target["user_id"], target["email"])
        mfa_service.enable(target["user_id"], mfa_service.totp_at(sec["secret"]))
        db_manager.collection("sessions").insert_one({"session_id": "S-" + target["user_id"], "user_id": target["user_id"], "is_revoked": False})
        res = admin_service.admin_reset_mfa(admin, target["user_id"], "Verified by video call and ID", "1.2.3.4")
        assert res["ok"] and res["sessions_revoked"] == 1
        u = db_manager.collection("users").find_one({"user_id": target["user_id"]})
        assert not u.get("mfa_enabled") and "mfa_secret" not in u and "mfa_recovery_hashes" not in u
        assert u["mfa_reset_by"] == admin["user_id"]
        s = db_manager.collection("sessions").find_one({"user_id": target["user_id"]})
        assert s["is_revoked"] is True
    finally:
        _cleanup(admin, target)


def test_reset_guards():
    admin, target, sup = _user("admin"), _user("trader", mfa=True), _user("super_admin", mfa=True)
    try:
        with pytest.raises(admin_service.AdminServiceError):  # no real reason
            admin_service.admin_reset_mfa(admin, target["user_id"], "ok")
        with pytest.raises(admin_service.AdminServiceError):  # own account
            admin_service.admin_reset_mfa(target, target["user_id"], "long enough reason here")
        with pytest.raises(admin_service.AdminServiceError) as e:  # admin cannot touch super admin
            admin_service.admin_reset_mfa(admin, sup["user_id"], "long enough reason here")
        assert e.value.status_code == 403
        plain = _user("trader")
        try:
            with pytest.raises(admin_service.AdminServiceError):  # nothing to reset
                admin_service.admin_reset_mfa(admin, plain["user_id"], "long enough reason here")
        finally:
            _cleanup(plain)
    finally:
        _cleanup(admin, target, sup)
