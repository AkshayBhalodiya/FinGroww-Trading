#!/usr/bin/env python3
"""Invite-only access: a new sign-up gets nothing until an admin approves it."""

import os
import tempfile
import unittest
import uuid
from unittest import mock

from backend.database import COLLECTION_NAMES, db_manager
from backend.security import auth_rate_limiter
from backend.services import admin_service, auth_service
import fingroww_market_server as srv

PASSWORD = "InviteOnly123"


class TestSignupApproval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.TemporaryDirectory()
        db_manager._initialized = False
        db_manager._local_path = os.path.join(cls._tmp_dir.name, "approval_store.json")
        db_manager._local_store = {name: [] for name in COLLECTION_NAMES}
        db_manager._local_collections = {}
        db_manager.init(force_local=True)
        srv.app.testing = True
        cls.client = srv.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls._tmp_dir.cleanup()

    def setUp(self):
        auth_rate_limiter._hits.clear()
        patcher = mock.patch.dict(os.environ, {"REQUIRE_SIGNUP_APPROVAL": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.admin = {"user_id": "USR-ADMIN-TEST", "role": "super_admin"}

    def _email(self):
        return f"invite_{uuid.uuid4().hex[:8]}@example.com"

    def _register(self, email, path="/api/v2/auth/register"):
        return self.client.post(path, json={"email": email, "password": PASSWORD, "full_name": "New Person", "name": "New Person"})

    def _login(self, email):
        return self.client.post("/api/v2/auth/login", json={"email": email, "password": PASSWORD})

    def test_signup_waits_for_approval_then_works(self):
        email = self._email()
        reg = self._register(email)
        self.assertEqual(reg.status_code, 201)
        body = reg.get_json()
        self.assertTrue(body["pending_approval"])
        self.assertNotIn("access_token", body)
        self.assertNotIn("refresh_token", body)

        blocked = self._login(email)
        self.assertEqual(blocked.status_code, 403)

        uid = db_manager.collection("users").find_one({"email": email})["user_id"]
        admin_service.update_user_status(self.admin, uid, "active", "approved")

        ok = self._login(email)
        self.assertEqual(ok.status_code, 200)
        self.assertIn("access_token", ok.get_json())

    def test_wrong_password_does_not_reveal_pending(self):
        email = self._email()
        self._register(email)
        r = self.client.post("/api/v2/auth/login", json={"email": email, "password": "not-the-password"})
        self.assertEqual(r.status_code, 401)

    def test_legacy_register_route_gives_no_token(self):
        r = self._register(self._email(), "/api/auth/register")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.get_json()["pending_approval"])
        self.assertNotIn("token", r.get_json())

    def test_google_signup_waits_for_approval(self):
        claims = {"email": self._email(), "name": "Google Person"}
        first = auth_service.google_auth("unused", verified_google_claims=claims)
        self.assertTrue(first["pending_approval"])
        self.assertNotIn("access_token", first)
        with self.assertRaises(auth_service.AuthError) as ctx:
            auth_service.google_auth("unused", verified_google_claims=claims)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_admin_created_user_is_active_at_once(self):
        email = self._email()
        admin_service.admin_create_user(self.admin, {"email": email, "password": PASSWORD, "full_name": "Invited Person"})
        self.assertEqual(self._login(email).status_code, 200)

    def test_removed_user_token_stops_working(self):
        email = self._email()
        admin_service.admin_create_user(self.admin, {"email": email, "password": PASSWORD, "full_name": "Short Lived"})
        token = self._login(email).get_json()["access_token"]
        uid = db_manager.collection("users").find_one({"email": email})["user_id"]
        admin_service.admin_delete_user(self.admin, uid)
        r = self.client.get("/api/v2/users/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
