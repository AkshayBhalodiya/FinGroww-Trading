import uuid
import pytest

from backend.database import db_manager
from backend.security import hash_password
from backend.services import admin_service


def _u(role="trader", name="Plain Name"):
    uid = "USR-BK" + uuid.uuid4().hex[:6].upper()
    d = {"user_id": uid, "email": f"{uid.lower()}@example.com", "username": uid.lower(), "full_name": name, "role": role,
         "password_hash": hash_password("Passw0rd!x"), "account_status": "active", "subscription_plan": "free"}
    db_manager.collection("users").insert_one(d)
    return d


def _rm(*ds):
    for d in ds:
        db_manager.collection("users").delete_one({"user_id": d["user_id"]})


def test_bulk_suspend_reports_each_user_and_keeps_guards():
    admin, a, b, sup = _u("admin"), _u(), _u(), _u("super_admin")
    try:
        res = admin_service.bulk_user_action(admin, [a["user_id"], b["user_id"], sup["user_id"], admin["user_id"], "USR-NOPE"], "suspend", reason="Spam signups")
        by = {r["user_id"]: r for r in res["results"]}
        assert by[a["user_id"]]["ok"] and by[b["user_id"]]["ok"]
        assert not by[sup["user_id"]]["ok"]       # admin may not touch a super admin
        assert not by[admin["user_id"]]["ok"]     # not yourself
        assert not by["USR-NOPE"]["ok"]
        assert res["succeeded"] == 2 and res["failed"] == 3
        assert db_manager.collection("users").find_one({"user_id": a["user_id"]})["account_status"] == "suspended"
        assert db_manager.collection("users").find_one({"user_id": sup["user_id"]})["account_status"] == "active"
        res2 = admin_service.bulk_user_action(admin, [a["user_id"]], "activate")
        assert res2["succeeded"] == 1
    finally:
        _rm(admin, a, b, sup)


def test_bulk_validation_and_limits():
    admin, a = _u("admin"), _u()
    try:
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.bulk_user_action(admin, [], "suspend", reason="Spam signups")
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.bulk_user_action(admin, [a["user_id"]], "suspend", reason="no")
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.bulk_user_action(admin, [a["user_id"]], "explode")
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.bulk_user_action(admin, [a["user_id"]], "set_role")  # no value
        with pytest.raises(admin_service.AdminServiceError):
            admin_service.bulk_user_action(admin, [f"U{i}" for i in range(201)], "activate")
        assert admin_service.bulk_permission("delete") == "users:delete"
    finally:
        _rm(admin, a)


def test_bulk_role_and_plan_and_delete():
    sup, a, b = _u("super_admin"), _u(), _u()
    try:
        r = admin_service.bulk_user_action(sup, [a["user_id"], b["user_id"]], "set_role", "support")
        assert r["succeeded"] == 2
        assert db_manager.collection("users").find_one({"user_id": a["user_id"]})["role"] == "support"
        r = admin_service.bulk_user_action(sup, [a["user_id"]], "set_role", "ghost")
        assert r["failed"] == 1
        r = admin_service.bulk_user_action(sup, [a["user_id"], b["user_id"]], "delete")
        assert r["succeeded"] == 2
        assert db_manager.collection("users").find_one({"user_id": a["user_id"]}) is None
    finally:
        _rm(sup, a, b)


def test_export_csv_is_safe_and_filtered():
    evil = _u(name='=HYPERLINK("http://x")')
    try:
        csv_text = admin_service.export_users_csv(search=evil["user_id"])
        lines = csv_text.strip().split("\r\n")
        assert len(lines) == 2 and lines[0].startswith("user_id,")
        assert "password" not in csv_text.lower()
        assert "\"'=HYPERLINK" in lines[1]          # formula neutralised
        assert evil["email"] in lines[1]
    finally:
        _rm(evil)


def test_sorting():
    a, b = _u(name="Zed Sort"), _u(name="Abe Sort")
    try:
        res = admin_service.list_users_directory(search="Sort", sort="name", direction="asc", page_size=50)
        names = [u["full_name"] for u in res["users"] if "Sort" in u["full_name"]]
        assert names == sorted(names)
    finally:
        _rm(a, b)
