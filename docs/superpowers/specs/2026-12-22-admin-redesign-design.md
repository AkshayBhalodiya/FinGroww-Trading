# Admin console redesign: Super Admin and Admin flows

Status: approved in conversation on 2026-12-22 (design as proposed). Not committed: the owner asks for commits explicitly.

## Intent and why
Today the admin console is one page with 11 flat tabs. Super Admin and Admin see almost the same thing and land on the same Analytics page after login. The owner wants each role to land on what it actually needs to do, a clearer structure like the earlier "Admin Panel Spec", and a proper approval step for dangerous actions.

## Goals
1. Left sidebar grouped into six sections: Home, People, Trading, Money, Content, System. Existing tabs move into these groups; nothing is removed.
2. Role-aware Home:
   - Super Admin: **Control Room**: pending approvals (count, newest first), AI kill-switch status, market-data freshness, recent security events (failed logins, role changes, deletions from the audit log).
   - Admin: **My queue**: open support tickets, suspended/flagged users, the Admin's own pending approval requests and their outcome.
   - Other staff roles (analyst, support, content manager, custom roles) keep their current landing page and only see groups they have permission for.
3. Dangerous actions become "Request approval" for Admin, "Do it now" (with the existing typed confirmation + reason) for Super Admin:
   - delete user, bulk delete users, delete plan, change a plan's price.
   - Pausing AI trading (kill switch) stays immediate for Admin (it is the safe direction); resuming stays as today.
4. One Approvals list (System group) for Super Admin: what is requested, by whom, current vs requested values (the diff view that exists for AI limits), approve / reject with a note. Admin sees only their own requests.

## Non-goals
- Separate admin subdomain, IP allow-list, enforced 2FA (hosting/security work, separate project).
- New permission model or changes to the role editor.
- Redesigning the inside of each tab (users table, signals, plans forms stay as they are).
- Mobile-first rebuild: the sidebar collapses to the existing mobile tab bar.

## Anti-goals
- An Admin must never be able to complete a dangerous action by calling the API directly; the server enforces approval, not just the UI.
- No data loss or behaviour change for roles other than Super Admin and Admin.

## Constraints
- Static HTML + vanilla JS (`admin.html`, `js/components/admin.js`), Flask backend (`routes/admin_v2_routes.py`, `backend/services/trading_control_service.py` holds approvals, `admin_service.py` the actions).
- Existing server rule checks (last super admin, staff target guards) stay as they are.
- Service worker cache must be bumped; tests must stay green (278 at the time of writing).

## Approaches considered
- **A. Reorganise the existing single page (chosen).** New sidebar and two Home views inside `admin.html`; extend the existing approvals module for the new action types. Smallest risk, reuses the tabs, tests and approvals already built.
- **B. Separate pages per section.** Cleaner files, but every tab's shared state (actor, role cache, toasts) would have to be rebuilt; high regression risk.
- **C. New admin app on a subdomain.** Matches the spec's long-term shape but is hosting/DNS work and a rewrite; deferred.

## Design
- Sidebar groups and contents:
  - Home: Control Room (Super Admin) or My queue (Admin), Analytics.
  - People: Users, Sessions, Support tickets, Access, Roles (Super Admin only).
  - Trading: Signals, Controls (kill switch, AI limits, holidays, leaderboard).
  - Money: Plans & billing.
  - Content: Broadcasts.
  - System: Approvals, Audit.
  Groups with no visible item for the current role are hidden.
- Approvals module gets new change types: `user_delete`, `users_bulk_delete`, `plan_delete`, `plan_price`. Each stores the target id, a human summary and the current values. On approve, the server executes the action as the approving Super Admin (audit log records requester, approver, reason).
- Admin-side endpoints for those actions, when called by an Admin, create an approval and answer "sent for approval" (HTTP 202); when called by a Super Admin they execute as today.
- Control Room data comes from existing endpoints (approvals, kill-switch status, audit log filtered to security actions, market-data freshness from the market status endpoint). One small endpoint may be added to aggregate counts.

## Left to the builder
Exact visual styling of the sidebar and the two Home views (reuse the existing `dk-`/`dash-` styles), copy text, and whether the counts endpoint is worth adding or the page calls the existing ones.
