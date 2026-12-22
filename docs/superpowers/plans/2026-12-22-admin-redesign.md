# Admin Console Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Super Admin and Admin their own Home, a grouped sidebar, and a server-enforced approval step for dangerous admin actions.

**Architecture:** Keep the single `admin.html` page and the existing tabs. Backend: extend the approvals module in `trading_control_service.py` with new action types that execute existing `admin_service` functions when a Super Admin approves; Admin-called endpoints create an approval (HTTP 202) instead of acting. Frontend: regroup the sidebar, add two Home views fed by one aggregate endpoint, add an Approvals tab.

**Tech Stack:** Flask routes, `backend/services/*`, vanilla JS (`js/components/admin.js`), pytest, Playwright (Chrome) for smoke checks.

**Spec:** `docs/superpowers/specs/2026-12-22-admin-redesign-design.md`

## Global Constraints
- Nothing is committed unless the owner asks; the `git commit` steps below are run only on that request.
- Roles other than `super_admin` and `admin` keep today's tabs and landing page.
- Existing guards stay: `_guard_staff_target`, last-super-admin protection, typed confirmation + reason for Super Admin.
- Service worker `CACHE_NAME` in `sw.js` is bumped (currently `fingroww-v3.32`); `admin.js` query version in `admin.html` is bumped (currently `?v=16`).
- Full `python -m pytest -q` stays green (278 passed, 9 skipped at plan time).
- Spec deviation (builder's call): deleting a plan is already Super Admin-only on the server (`@require_any_role("super_admin")`), so it gets no approval type; the approval types are `user_delete`, `users_bulk_delete`, `plan_price`.

## Review Focus
- Admin calls `DELETE /api/v2/admin/users/<id>` directly: must not delete; answers 202 and creates a pending approval.
- Admin calls bulk delete with 0 or unknown ids: validation error, no approval created.
- Admin changes a plan field other than `price_inr`, or sends the same price: executes immediately, no approval.
- Super Admin approves a request whose target user is already deleted: 404-style error, request stays reviewable, nothing crashes.
- Approving the same request twice: second call answers 409 (existing behaviour must hold for new types).
- Approval that would delete the last Super Admin or an Admin target: still refused at execution by the existing guards.
- Admin lists approvals: sees only their own requests; Super Admin sees all.

## File Structure
- Modify `backend/services/trading_control_service.py`: new approval types, `requires_approval`, execution on approve, scoped listing.
- Create `backend/services/admin_home_service.py`: `get_home(actor) -> dict` aggregate for the two Home views.
- Modify `routes/admin_v2_routes.py`: 202 path for Admin on three endpoints, `GET /api/v2/admin/home`, scoped approvals list.
- Modify `admin.html`, `js/components/admin.js`: grouped sidebar, Home views, Approvals tab, 202 handling.
- Tests: `tests/test_admin_approvals.py` (new), `tests/test_admin_home.py` (new).

---
### Task 1: Approval types for dangerous actions

**Files:** Modify `backend/services/trading_control_service.py`; Test `tests/test_admin_approvals.py`

**Interfaces:**
- Produces: `requires_approval(actor: dict) -> bool` (True unless `actor["role"] == "super_admin"`); `create_approval` (existing) accepts modules `user_delete` (`change={"user_id"}`), `users_bulk_delete` (`change={"user_ids": [...]}`), `plan_price` (`change={"plan_code", "price_inr"}`); `review_approval` (existing) executes them on approve.
- Consumes: `admin_service.admin_delete_user(actor, user_id, ip)`, `admin_service.bulk_user_action(actor, ids, "delete", "", reason, ip)`, `admin_service.update_admin_plan(actor, code, {"price_inr": x}, ip)`.

- [ ] **Step 1: Failing tests** in `tests/test_admin_approvals.py` (import `fingroww_paper_engine` first, then `db_manager`, `tcs`, `admin_service`; helper `_u(role)` as in `tests/test_admin_guards.py`):
  - `test_requires_approval_only_for_non_super`: `requires_approval({"role":"admin"})` is True, `{"role":"super_admin"}` False.
  - `test_super_admin_approval_deletes_user`: admin creates `user_delete` for a trader; before approve the trader exists; `review_approval(super, id, True)` removes the trader and marks the request `approved`.
  - `test_reject_leaves_user`: reject keeps the trader, status `rejected`.
  - `test_approve_twice_conflicts`: second `review_approval` raises `ControlError` with `status_code == 409`.
  - `test_approve_after_target_gone`: delete the trader first, then approve: raises an error with `status_code == 404`, approval status stays `pending`.
  - `test_cannot_approve_delete_of_last_super_admin`: approve fails with status 400 and the super admin remains.
  - `test_plan_price_approval_updates_price`: create plan via `db_manager.collection("subscription_plans")` fixture (look at `tests/test_trading_controls.py`/admin plan tests for the plan collection name), approve, assert new `price_inr`.
- [ ] **Step 2:** Run `python -m pytest tests/test_admin_approvals.py -q`; expect FAIL (unknown change type / missing function).
- [ ] **Step 3:** Implement `requires_approval`; in `review_approval` replace the `else: raise ControlError("Unknown change type", 400)` branch with a dispatch on `row["module"]` for the three new types, each calling the `admin_service` function above as the approving Super Admin; map `AdminServiceError` to `ControlError(msg, status_code)` and do not update the approval status when execution fails.
- [ ] **Step 4:** Run the same tests; expect PASS. Then full `python -m pytest -q`; expect green.
- [ ] **Step 5:** Commit (on request): `git add backend/services/trading_control_service.py tests/test_admin_approvals.py`.

### Task 2: Admin endpoints answer 202 and create approvals

**Files:** Modify `routes/admin_v2_routes.py`; Test `tests/test_admin_approvals.py`

**Interfaces:**
- Consumes: `tcs.requires_approval`, `tcs.create_approval(actor, module, change, summary, ip)`.
- Produces: HTTP 202 `{"ok": true, "approval_required": true, "approval_id": str, "message": str}` from `DELETE /api/v2/admin/users/<id>`, `POST /api/v2/admin/users/bulk` (action `delete` only), `PUT /api/v2/admin/plans/<code>` (only when `price_inr` is present and differs from the stored price). Super Admin keeps today's behaviour. `GET /api/v2/admin/approvals` returns only `requested_by == user["user_id"]` rows for non-super roles.

- [ ] **Step 1: Failing tests** using the Flask test client pattern already used in `tests/test_admin_guards.py`/e2e tests (look for how they obtain a JWT for a seeded user): 
  - `test_admin_delete_user_returns_202_and_keeps_user`.
  - `test_super_admin_delete_user_still_deletes`.
  - `test_admin_bulk_delete_returns_202`; `test_admin_bulk_suspend_still_immediate`.
  - `test_admin_plan_price_change_needs_approval`; `test_admin_plan_name_change_is_immediate`; `test_admin_same_price_is_immediate`.
  - `test_admin_sees_only_own_approvals`; `test_super_admin_sees_all`.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement in the three route functions: if `tcs.requires_approval(user)` and the action is a dangerous one, call `create_approval` with a plain-language summary (e.g. "Delete user a@b.c") and return 202. Filter the approvals list for non-super roles.
- [ ] **Step 4:** Run tests; expect PASS; full suite green.
- [ ] **Step 5:** Commit (on request).

### Task 3: Home aggregate endpoint

**Files:** Create `backend/services/admin_home_service.py`; Modify `routes/admin_v2_routes.py`; Test `tests/test_admin_home.py`

**Interfaces:**
- Produces: `get_home(actor: dict) -> dict` and `GET /api/v2/admin/home` (roles `super_admin`, `admin`). Keys, always present: `role`, `kill_switch: {"on": bool, "reason": str}`, `open_tickets: int`, `suspended_users: int`. Super Admin adds `pending_approvals: int`, `security_events: list[{action, resource, timestamp}]` (latest 5 audit entries whose action is in `{"LOGIN_FAILED","ADMIN_USER_DELETE","ROLE_CHANGE","APPROVAL_APPROVED","APPROVAL_REJECTED"}`; confirm the real action names by grepping `record_audit_log(` before coding), `market_feed: {"status": str, "as_of": str|None}`. Admin adds `my_requests: list[{approval_id, summary, status}]` (own, latest 5).

- [ ] **Step 1: Failing tests:** `test_home_for_super_admin_has_control_room_keys`, `test_home_for_admin_has_queue_keys_and_no_security_events`, `test_home_counts_suspended_users` (seed one suspended user, count increases by 1), `test_home_forbidden_for_trader` (route returns 403).
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement with existing collections (`users`, `support_tickets`, `admin_approvals`, `audit_logs`) and `tcs.get_kill_switch`-equivalent (find the real function name in `trading_control_service.py`); market feed from the existing market-status helper used by `/api/market-status`. Keep each query small (limit 5).
- [ ] **Step 4:** Run tests; expect PASS.
- [ ] **Step 5:** Commit (on request).

### Task 4: Grouped sidebar

**Files:** Modify `admin.html`, `js/components/admin.js` (`applyRoleUI`, nav markup); bump `admin.js?v=` and `sw.js`.

**Interfaces:** Groups and members exactly as in the spec: Home (Home, Analytics), People (Users, Sessions, Support tickets, Access, Roles), Trading (Signals, Controls), Money (Plans & billing), Content (Broadcasts), System (Approvals, Audit). Existing `data-tab` ids unchanged; new ids `home` and `approvals`.

- [ ] **Step 1:** Replace the flat `dash-nav-btn` list (desktop nav and the mobile bar) with group headings plus the same buttons; reuse `.dash-nav-group-title`.
- [ ] **Step 2:** In `applyRoleUI`, after hiding buttons the role cannot use, hide any group heading whose buttons are all hidden. Add `home`/`approvals` to `TAB_ROLES` (`home`: super_admin, admin; `approvals`: super_admin, admin).
- [ ] **Step 3:** Playwright smoke (mock `/api/**`, role set to `super_admin`, then `admin`, then `support`): assert group headings visible per role (support sees no Money/Trading/Content group), no page errors.
- [ ] **Step 4:** Commit (on request).

### Task 5: Home views and Approvals tab

**Files:** Modify `admin.html` (new `tab-home`, `tab-approvals`), `js/components/admin.js`.

**Interfaces:** Consumes `GET /api/v2/admin/home`, `GET /api/v2/admin/approvals`, `POST /api/v2/admin/approvals/<id>/approve|reject`. Produces `AdminController.loadHome()`, `AdminController.loadApprovals()`; default landing tab is `home` for `super_admin` and `admin`.

- [ ] **Step 1:** Control Room (Super Admin): cards for pending approvals (click opens Approvals), kill-switch status (On/Off + reason), market-data freshness, and the latest security events list. My queue (Admin): open tickets, suspended users, own requests with status chips. Empty states say what is empty and why.
- [ ] **Step 2:** Approvals tab lists requests with the current-vs-requested diff (reuse `approvalDiff`; for the three new types show the summary and target), Approve/Reject with a note for Super Admin, read-only status for Admin. Move the existing approvals list out of the Controls tab (leave a link there).
- [ ] **Step 3:** In the existing delete-user, bulk-delete and plan-save handlers, treat HTTP 202 with `approval_required` as success: toast "Sent for Super Admin approval" and reload the Admin's requests; do not show the typed-confirm reason prompt twice.
- [ ] **Step 4:** Playwright smoke with mocked responses: Super Admin lands on Control Room with the four blocks; Admin lands on My queue; delete as Admin shows the approval toast and no user row removed; Approve as Super Admin calls the approve endpoint.
- [ ] **Step 5:** Run full `python -m pytest -q`; expect green. Commit (on request).

### Task 6: Verification sweep

- [ ] Run the all-pages Chrome sweep used earlier (all `*.html` except none excluded now that admin loads with a mocked admin user) at 1280px and 390px; expect no page errors and no horizontal scroll on `admin.html`.
- [ ] Report to the owner what was verified with mocks and what only a real login on the deployed site can show.

## Self-Review
- Spec coverage: sidebar groups (Task 4), role-aware Home (Tasks 3, 5), approvals for dangerous actions with server enforcement (Tasks 1, 2), single Approvals list with diff (Task 5), non-goals untouched.
- Spec deviation recorded in Global Constraints (plan delete).
- Names used across tasks: `requires_approval`, `create_approval`, `review_approval`, `get_home`, `loadHome`, `loadApprovals`, tab ids `home`, `approvals`.
