import uuid
import pytest

from backend import security
from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_service, role_service


def _user(role="trader"):
    uid = "USR-RE" + uuid.uuid4().hex[:6].upper()
    doc = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "role": role,
           "password_hash": hash_password("Passw0rd!x"), "account_status": "active"}
    db_manager.collection("users").insert_one(doc)
    return doc


def _rm(*docs):
    for d in docs:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})


@pytest.fixture(autouse=True)
def _installed():
    role_service.install()
    yield
    for k in list(security._ROLE_CACHE):
        pass
    for r in ("qa_desk", "qa_two"):
        db_manager.collection("roles").delete_one({"role": r})
    db_manager.collection("roles").update_one({"role": "support"}, {"$set": {"customized": False}})
    security.invalidate_role_cache()


def test_custom_role_permissions_are_enforced_and_audited():
    sup = _user("super_admin")
    try:
        role_service.create_role(sup, {"role": "qa_desk", "permissions": ["users:read", "tickets:manage"]}, "1.1.1.1")
        assert security.has_permission("qa_desk", "users:read")
        assert not security.has_permission("qa_desk", "users:write")
        role_service.update_role(sup, "qa_desk", {"permissions": ["users:read", "users:write"]})
        assert security.has_permission("qa_desk", "users:write") and not security.has_permission("qa_desk", "tickets:manage")
        logs = admin_service.list_audit_logs(action_filter="ADMIN_ROLE_UPDATE")
        assert any("users:write" in (l.get("details") or {}).get("added", []) for l in logs)
    finally:
        _rm(sup)


def test_validation_and_locks():
    sup = _user("super_admin")
    try:
        with pytest.raises(role_service.RoleError):
            role_service.create_role(sup, {"role": "Bad Key", "permissions": []})
        with pytest.raises(role_service.RoleError):  # admin:* reserved
            role_service.create_role(sup, {"role": "qa_two", "permissions": ["admin:*"]})
        with pytest.raises(role_service.RoleError):  # unknown permission
            role_service.create_role(sup, {"role": "qa_two", "permissions": ["nope:x"]})
        with pytest.raises(role_service.RoleError) as e:
            role_service.update_role(sup, "super_admin", {"permissions": []})
        assert e.value.status_code == 400
        with pytest.raises(role_service.RoleError):
            role_service.delete_role(sup, "admin")
        with pytest.raises(role_service.RoleError):  # admin must keep the console
            role_service.update_role(sup, "admin", {"permissions": ["tickets:manage"]})
        assert security.has_permission("super_admin", "users:delete")  # still locked
    finally:
        _rm(sup)


def test_cannot_delete_role_in_use_then_can_after_reassign():
    sup, holder = _user("super_admin"), None
    try:
        role_service.create_role(sup, {"role": "qa_desk", "permissions": ["users:read"]})
        holder = _user("qa_desk")
        with pytest.raises(role_service.RoleError) as e:
            role_service.delete_role(sup, "qa_desk")
        assert e.value.status_code == 409
        admin_service.update_user_role(sup, holder["user_id"], "trader")
        role_service.delete_role(sup, "qa_desk")
        assert not role_service.role_exists("qa_desk")
    finally:
        _rm(sup, *( [holder] if holder else []))


def test_builtin_edit_and_reset():
    sup = _user("super_admin")
    try:
        before = set(security.ROLE_PERMISSIONS["support"])
        role_service.update_role(sup, "support", {"permissions": ["users:read"]})
        assert security.get_role_permissions("support") == {"users:read"}
        role_service.reset_role(sup, "support")
        assert security.get_role_permissions("support") == before
    finally:
        _rm(sup)


def test_assignment_guards():
    sup, adm, t = _user("super_admin"), _user("admin"), _user("trader")
    try:
        role_service.create_role(sup, {"role": "qa_desk", "permissions": ["users:read"]})
        with pytest.raises(admin_service.AdminServiceError):  # unknown role
            admin_service.update_user_role(sup, t["user_id"], "ghost_role")
        with pytest.raises(admin_service.AdminServiceError) as e:  # admin cannot grant admin
            admin_service.admin_update_user(adm, t["user_id"], {"role": "admin"})
        assert e.value.status_code == 403
        admin_service.admin_update_user(adm, t["user_id"], {"role": "qa_desk"})  # subset of admin's powers
        assert db_manager.collection("users").find_one({"user_id": t["user_id"]})["role"] == "qa_desk"
        with pytest.raises(admin_service.AdminServiceError):  # not your own role
            admin_service.update_user_role(sup, sup["user_id"], "trader")
    finally:
        _rm(sup, adm, t)


def test_last_super_admin_cannot_be_demoted():
    others = db_manager.collection("users").count_documents({"role": "super_admin", "account_status": {"$ne": "deleted"}})
    sup, actor = _user("super_admin"), _user("super_admin")
    try:
        if others == 0:
            with pytest.raises(admin_service.AdminServiceError):
                admin_service.update_user_role(actor, sup["user_id"], "trader")
        else:
            admin_service.update_user_role(actor, sup["user_id"], "trader")  # allowed while others remain
    finally:
        _rm(sup, actor)
