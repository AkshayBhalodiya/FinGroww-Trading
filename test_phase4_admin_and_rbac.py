#!/usr/bin/env python3
"""
FinGroww SaaS Modernisation (Phase 4) — Super Admin Control Centre, RBAC & Support Desk Tests.
"""

import os
import tempfile
import unittest
import uuid

from backend.database import COLLECTION_NAMES, db_manager
from backend.security import auth_rate_limiter
import fingroww_market_server as srv


class TestPhase4AdminRBACAndSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        auth_rate_limiter._hits.clear()
        cls._tmp_dir = tempfile.TemporaryDirectory()
        cls._store_file = os.path.join(cls._tmp_dir.name, "test_phase4_store.json")
        db_manager._initialized = False
        db_manager._local_path = cls._store_file
        db_manager._local_store = {name: [] for name in COLLECTION_NAMES}
        db_manager._local_collections = {}
        db_manager.init(force_local=True)

        srv.app.testing = True
        cls.client = srv.app.test_client()

    def setUp(self):
        auth_rate_limiter._hits.clear()

    @classmethod
    def tearDownClass(cls):
        cls._tmp_dir.cleanup()

    def _create_user_with_role(self, prefix: str, role: str = "trader"):
        email = f"{prefix}_{uuid.uuid4().hex[:6]}@fingroww.tech"
        pw = "AdminTest123"
        r = self.client.post("/api/v2/auth/register", json={
            "email": email,
            "password": pw,
            "full_name": f"{prefix.title()} User",
            "username": f"{prefix}_{uuid.uuid4().hex[:5]}",
        })
        self.assertEqual(r.status_code, 201)
        uid = r.get_json()["user"]["user_id"]
        if role != "trader":
            db_manager.collection("users").update_one({"user_id": uid}, {"$set": {"role": role}})
        # Log in cleanly so JWT carries updated role claim
        login_res = self.client.post("/api/v2/auth/login", json={"email": email, "password": pw}).get_json()
        return uid, email, pw, {"Authorization": f"Bearer {login_res['access_token']}"}

    def test_01_rbac_strictly_blocks_normal_users_and_scopes_roles(self):
        uid_trader, _, _, hdr_trader = self._create_user_with_role("trd", "trader")
        _, _, _, hdr_support = self._create_user_with_role("sup", "support")
        _, _, _, hdr_admin = self._create_user_with_role("adm", "admin")
        _, _, _, hdr_super = self._create_user_with_role("sadm", "super_admin")

        # 1. Unauthenticated -> 401
        self.assertEqual(self.client.get("/api/v2/admin/stats").status_code, 401)

        # 2. Normal trader -> 403 across all admin routes
        for ep in ["/api/v2/admin/stats", "/api/v2/admin/users", "/api/v2/admin/audit-logs", "/api/v2/admin/feature-flags", "/api/v2/admin/tickets"]:
            self.assertEqual(self.client.get(ep, headers=hdr_trader).status_code, 403)

        # 3. Support agent -> allowed users:read & tickets:manage, denied users:suspend & roles:assign
        self.assertEqual(self.client.get("/api/v2/admin/users", headers=hdr_support).status_code, 200)
        self.assertEqual(self.client.get("/api/v2/admin/tickets", headers=hdr_support).status_code, 200)
        self.assertEqual(
            self.client.put(f"/api/v2/admin/users/{uid_trader}/status", headers=hdr_support, json={"account_status": "suspended"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(f"/api/v2/admin/users/{uid_trader}/role", headers=hdr_support, json={"role": "admin"}).status_code,
            403,
        )

        # 4. Admin -> allowed stats, flags, audit, suspend, subscription override; denied roles:assign
        self.assertEqual(self.client.get("/api/v2/admin/stats", headers=hdr_admin).status_code, 200)
        self.assertEqual(self.client.get("/api/v2/admin/audit-logs", headers=hdr_admin).status_code, 200)
        self.assertEqual(
            self.client.put(f"/api/v2/admin/users/{uid_trader}/role", headers=hdr_admin, json={"role": "analyst"}).status_code,
            403,
        )

        # 5. Super Admin -> succeeds on role assignment
        r_role = self.client.put(f"/api/v2/admin/users/{uid_trader}/role", headers=hdr_super, json={"role": "analyst"})
        self.assertEqual(r_role.status_code, 200)
        self.assertEqual(r_role.get_json()["user"]["role"], "analyst")

    def test_02_suspension_immediately_revokes_active_jwt_sessions(self):
        uid, email, pw, hdr_u = self._create_user_with_role("susp_target", "trader")
        _, _, _, hdr_admin = self._create_user_with_role("susp_adm", "admin")

        # User can access /users/me before suspension
        self.assertEqual(self.client.get("/api/v2/users/me", headers=hdr_u).status_code, 200)

        # Admin suspends user
        r_susp = self.client.put(f"/api/v2/admin/users/{uid}/status", headers=hdr_admin, json={
            "account_status": "suspended",
            "reason": "Abuse policy violation test",
        })
        self.assertEqual(r_susp.status_code, 200)
        self.assertEqual(r_susp.get_json()["user"]["account_status"], "suspended")

        # Existing token is immediately rejected (401), new login blocked (403)
        self.assertEqual(self.client.get("/api/v2/users/me", headers=hdr_u).status_code, 401)
        self.assertEqual(self.client.post("/api/v2/auth/login", json={"email": email, "password": pw}).status_code, 403)

        # Admin reinstates user -> login succeeds again
        r_act = self.client.put(f"/api/v2/admin/users/{uid}/status", headers=hdr_admin, json={"account_status": "active"})
        self.assertEqual(r_act.status_code, 200)
        self.assertEqual(self.client.post("/api/v2/auth/login", json={"email": email, "password": pw}).status_code, 200)

    def test_03_subscription_override_feature_flags_and_stats(self):
        uid, _, _, _ = self._create_user_with_role("sub_target", "trader")
        _, _, _, hdr_admin = self._create_user_with_role("sub_adm", "admin")

        r_sub = self.client.put(f"/api/v2/admin/users/{uid}/subscription", headers=hdr_admin, json={
            "plan_code": "pro_algo_swarm",
            "reason": "VIP Promotional Upgrade",
        })
        self.assertEqual(r_sub.status_code, 200)
        self.assertEqual(r_sub.get_json()["user"]["subscription_plan"], "pro_algo_swarm")

        # Record a verified payment & check stats
        db_manager.collection("payments").insert_one({
            "payment_id": "PAY-TEST-001",
            "user_id": uid,
            "amount_inr": 1499.0,
            "status": "SUCCEEDED",
            "paid_at": "2026-11-27T12:00:00+00:00",
        })
        stats = self.client.get("/api/v2/admin/stats", headers=hdr_admin).get_json()
        self.assertGreaterEqual(stats["kpis"]["pro_users"], 1)
        self.assertEqual(stats["kpis"]["total_revenue_inr"], 1499.0)

        # Feature flag toggle + audit check
        r_flag = self.client.put("/api/v2/admin/feature-flags/enable_academy_lms", headers=hdr_admin, json={"enabled": False})
        self.assertEqual(r_flag.status_code, 200)
        self.assertFalse(r_flag.get_json()["flag"]["enabled"])

        logs = self.client.get("/api/v2/admin/audit-logs?action=FEATURE_FLAG_TOGGLE", headers=hdr_admin).get_json()["logs"]
        self.assertGreaterEqual(len(logs), 1)

    def test_04_support_ticket_user_to_admin_resolution_workflow(self):
        _, _, _, hdr_user = self._create_user_with_role("tkt_u", "trader")
        _, _, _, hdr_sup = self._create_user_with_role("tkt_sup", "support")

        r_open = self.client.post("/api/v2/support/tickets", headers=hdr_user, json={
            "subject": "Need help connecting Upstox",
            "message": "Where do I paste the redirect URI?",
            "priority": "urgent",
            "category": "account",
        })
        self.assertEqual(r_open.status_code, 201)
        tid = r_open.get_json()["ticket"]["ticket_id"]

        r_rep = self.client.post(f"/api/v2/admin/tickets/{tid}/reply", headers=hdr_sup, json={
            "reply_message": "Use https://api.fingroww.tech/api/real-algo/upstox/callback.",
            "status": "resolved",
        })
        self.assertEqual(r_rep.status_code, 200)
        self.assertEqual(r_rep.get_json()["ticket"]["status"], "resolved")

        # User sees updated resolved ticket & notification
        u_tickets = self.client.get("/api/v2/support/tickets", headers=hdr_user).get_json()["tickets"]
        self.assertEqual(u_tickets[0]["status"], "resolved")
        self.assertEqual(len(u_tickets[0]["messages"]), 2)

    def test_05_fastapi_openapi_and_admin_html_serving(self):
        from backend.app import app as fastapi_app
        paths = set(fastapi_app.openapi().get("paths", {}).keys())
        self.assertIn("/api/v2/admin/stats", paths)
        self.assertIn("/api/v2/admin/users", paths)
        self.assertIn("/api/v2/admin/audit-logs", paths)
        self.assertIn("/api/v2/support/tickets", paths)
        self.assertIn("/api/v2/admin/signals", paths)
        self.assertIn("/api/v2/admin/plans", paths)
        self.assertIn("/api/v2/admin/payments", paths)
        self.assertIn("/api/v2/admin/broadcasts", paths)
        self.assertIn("/api/v2/admin/rbac-matrix", paths)

        self.assertEqual(self.client.get("/admin.html").status_code, 200)
        self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_06_full_admin_and_super_admin_crud_lifecycle(self):
        _, _, _, hdr_admin = self._create_user_with_role("crud_adm", "admin")
        _, _, _, hdr_super = self._create_user_with_role("crud_sadm", "super_admin")

        # 1. Admin cannot create admin/super_admin (403), but Super Admin CAN create & delete admin
        bad_create = self.client.post("/api/v2/admin/users", headers=hdr_admin, json={
            "email": f"denied_{uuid.uuid4().hex[:6]}@fingroww.tech",
            "password": "StrongPass123",
            "full_name": "Denied Admin",
            "role": "admin",
        })
        self.assertEqual(bad_create.status_code, 403)

        sup_create = self.client.post("/api/v2/admin/users", headers=hdr_super, json={
            "email": f"subadmin_{uuid.uuid4().hex[:6]}@fingroww.tech",
            "password": "StrongPass123",
            "full_name": "Sub Admin One",
            "role": "admin",
            "virtual_capital": 250000,
        })
        self.assertEqual(sup_create.status_code, 201)
        created_admin_uid = sup_create.get_json()["user"]["user_id"]

        # Update user including paper capital + mobile number
        upd = self.client.put(f"/api/v2/admin/users/{created_admin_uid}", headers=hdr_super, json={
            "full_name": "Sub Admin Updated",
            "mobile_number": "+919876543210",
            "virtual_capital": 500000,
        })
        self.assertEqual(upd.status_code, 200)
        detail = self.client.get(f"/api/v2/admin/users/{created_admin_uid}", headers=hdr_super).get_json()
        self.assertEqual(detail["user"]["full_name"], "Sub Admin Updated")
        self.assertEqual(detail["paper_accounts"][0]["virtual_capital"], 500000.0)

        # Paper account adjustment + revoke all sessions
        acc_id = detail["paper_accounts"][0]["account_id"]
        pa_upd = self.client.put(f"/api/v2/admin/paper-accounts/{acc_id}", headers=hdr_admin, json={
            "virtual_capital": 750000,
            "reset_positions": True,
        })
        self.assertEqual(pa_upd.status_code, 200)
        self.assertEqual(pa_upd.get_json()["paper_account"]["virtual_capital"], 750000.0)

        rev_all = self.client.delete(f"/api/v2/admin/users/{created_admin_uid}/sessions", headers=hdr_super)
        self.assertEqual(rev_all.status_code, 200)

        # Admin cannot delete another admin (403); Super Admin can delete
        self.assertEqual(self.client.delete(f"/api/v2/admin/users/{created_admin_uid}", headers=hdr_admin).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/v2/admin/users/{created_admin_uid}", headers=hdr_super).status_code, 200)

        # 2. Feature Flags FULL CRUD
        f_key = f"enable_test_{uuid.uuid4().hex[:6]}"
        r_fc = self.client.post("/api/v2/admin/feature-flags", headers=hdr_admin, json={
            "key": f_key, "enabled": True, "description": "Test toggle",
        })
        self.assertEqual(r_fc.status_code, 201)
        r_fu = self.client.put(f"/api/v2/admin/feature-flags/{f_key}", headers=hdr_admin, json={
            "enabled": False, "description": "Updated desc",
        })
        self.assertEqual(r_fu.status_code, 200)
        self.assertEqual(r_fu.get_json()["flag"]["description"], "Updated desc")
        self.assertEqual(self.client.delete(f"/api/v2/admin/feature-flags/{f_key}", headers=hdr_admin).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/v2/admin/feature-flags/{f_key}", headers=hdr_super).status_code, 200)

        # 3. Signals FULL CRUD
        r_sc = self.client.post("/api/v2/admin/signals", headers=hdr_admin, json={
            "symbol": "RELIANCE", "side": "BUY", "timeframe": "15m",
            "entry_price": 1375.5, "stop_loss": 1350.0, "target_1": 1420.0,
            "strategy": "15m Fib Golden Zone", "confidence": 88,
        })
        self.assertEqual(r_sc.status_code, 201)
        sig_id = r_sc.get_json()["signal"]["signal_id"]
        self.assertGreaterEqual(self.client.get("/api/v2/admin/signals?symbol=RELIANCE", headers=hdr_admin).get_json()["count"], 1)
        r_su = self.client.put(f"/api/v2/admin/signals/{sig_id}", headers=hdr_admin, json={"status": "WIN"})
        self.assertEqual(r_su.status_code, 200)
        self.assertEqual(r_su.get_json()["signal"]["status"], "WIN")
        self.assertEqual(self.client.delete(f"/api/v2/admin/signals/{sig_id}", headers=hdr_admin).status_code, 200)

        # 4. Plans FULL CRUD + Payments
        p_code = f"vip_{uuid.uuid4().hex[:5]}"
        self.assertEqual(self.client.post("/api/v2/admin/plans", headers=hdr_admin, json={
            "plan_code": p_code, "name": "VIP", "price_inr": 2999,
        }).status_code, 403)
        r_pc = self.client.post("/api/v2/admin/plans", headers=hdr_super, json={
            "plan_code": p_code, "name": "VIP Desk", "price_inr": 2999, "billing_cycle": "monthly", "features": ["Algo Swarm"],
        })
        self.assertEqual(r_pc.status_code, 201)
        r_pu = self.client.put(f"/api/v2/admin/plans/{p_code}", headers=hdr_admin, json={"price_inr": 3499})
        # A price change by an Admin is queued for a Super Admin; nothing changes until it is approved
        self.assertEqual(r_pu.status_code, 202)
        self.assertEqual(r_pu.get_json()["approval_required"], True)
        r_pu2 = self.client.put(f"/api/v2/admin/plans/{p_code}", headers=hdr_super, json={"price_inr": 3499})
        self.assertEqual(r_pu2.status_code, 200)
        self.assertEqual(r_pu2.get_json()["plan"]["price_inr"], 3499.0)
        self.assertEqual(self.client.delete("/api/v2/admin/plans/free", headers=hdr_super).status_code, 400)
        self.assertEqual(self.client.delete(f"/api/v2/admin/plans/{p_code}", headers=hdr_super).status_code, 200)
        self.assertEqual(self.client.get("/api/v2/admin/payments", headers=hdr_admin).status_code, 200)

        # 5. Tickets CRUD + Broadcasts CRUD + RBAC Matrix + Audit Purge
        r_tc = self.client.post("/api/v2/admin/tickets", headers=hdr_admin, json={
            "subject": "Admin Created Ticket", "message": "Verify API credentials", "priority": "urgent",
        })
        self.assertEqual(r_tc.status_code, 201)
        tid = r_tc.get_json()["ticket"]["ticket_id"]
        self.assertEqual(self.client.put(f"/api/v2/admin/tickets/{tid}", headers=hdr_admin, json={"status": "resolved"}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v2/admin/tickets/{tid}", headers=hdr_admin).status_code, 200)

        r_bc = self.client.post("/api/v2/admin/broadcasts", headers=hdr_admin, json={
            "title": "Market Notice", "message": "RBI Policy at 10 AM IST", "category": "announcement",
        })
        self.assertEqual(r_bc.status_code, 201)
        bid = r_bc.get_json()["broadcast"]["broadcast_id"]
        self.assertGreaterEqual(self.client.get("/api/v2/admin/broadcasts", headers=hdr_admin).get_json()["count"], 1)
        self.assertEqual(self.client.delete(f"/api/v2/admin/broadcasts/{bid}", headers=hdr_admin).status_code, 200)

        self.assertEqual(self.client.get("/api/v2/admin/rbac-matrix", headers=hdr_admin).status_code, 200)
        self.assertEqual(self.client.delete("/api/v2/admin/audit-logs", headers=hdr_admin).status_code, 403)
        self.assertEqual(self.client.delete("/api/v2/admin/audit-logs", headers=hdr_super).status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
