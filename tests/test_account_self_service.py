import uuid
import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import auth_service


def _user():
    uid = "USR-CP" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": "Self Service",
         "role": "trader", "password_hash": hash_password("OldPassw0rd"), "account_status": "active"}
    db_manager.collection("users").insert_one(d)
    return d


def test_change_password_needs_current_and_signs_out_other_sessions():
    u = _user()
    try:
        for tag in ("keep", "other"):
            db_manager.collection("sessions").insert_one({"session_id": f"S-{tag}-" + u["user_id"], "user_id": u["user_id"], "is_revoked": False})
        with pytest.raises(auth_service.AuthError):
            auth_service.change_password({"user_id": u["user_id"]}, "wrong", "NewPassw0rd1")
        auth_service.change_password({"user_id": u["user_id"], "session_id": "S-keep-" + u["user_id"]}, "OldPassw0rd", "NewPassw0rd1")
        assert db_manager.collection("sessions").find_one({"session_id": "S-keep-" + u["user_id"]})["is_revoked"] is False
        assert db_manager.collection("sessions").find_one({"session_id": "S-other-" + u["user_id"]})["is_revoked"] is True
        ok, _ = auth_service.verify_password("NewPassw0rd1", db_manager.collection("users").find_one({"user_id": u["user_id"]})["password_hash"])
        assert ok
    finally:
        db_manager.collection("users").delete_one({"user_id": u["user_id"]})
        db_manager.collection("sessions").delete_many({"user_id": u["user_id"]})


def test_export_has_profile_without_password_hash():
    u = _user()
    try:
        data = auth_service.export_my_data(u["user_id"])
        assert data["profile"]["email"] == u["email"]
        assert "password_hash" not in str(data)
    finally:
        db_manager.collection("users").delete_one({"user_id": u["user_id"]})
