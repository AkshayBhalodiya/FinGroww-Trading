"""
FinGroww SaaS Platform — Flask Parity Blueprint for Phase 4 Admin Control Centre & Support Desk.
"""

from functools import wraps
from flask import Blueprint, Response, jsonify, request
from pydantic import ValidationError

from backend.schemas import (
    AdminBroadcastCreateRequest,
    AdminBulkUserRequest,
    AdminCouponRequest,
    PlanRequestReview,
    AdminCreateUserRequest,
    AdminPaperAccountUpdateRequest,
    AdminPlanCreateRequest,
    AdminPlanUpdateRequest,
    AdminRoleCreateRequest,
    AdminRoleUpdateRequest,
    AdminSignalCreateRequest,
    AdminSignalUpdateRequest,
    AdminSubscriptionUpdateRequest,
    AdminTicketCreateRequest,
    AdminTicketUpdateRequest,
    AdminUserRoleUpdateRequest,
    AdminUserStatusUpdateRequest,
    AdminUserUpdateRequest,
    FeatureFlagCreateRequest,
    FeatureFlagUpdateRequest,
    SupportTicketCreateRequest,
    SupportTicketReplyRequest,
)
from backend.security import has_permission
from backend.services import admin_service, grants_service, role_service, site_config_service, trading_control_service as tcs
from routes.auth_v2_routes import _client_ip, _validation_error_response, require_jwt_auth

admin_v2_bp = Blueprint("admin_v2_api", __name__)
role_service.install()  # registers the loader only; reads the database lazily on first permission check


def require_perm(perm: str):
    def decorator(fn):
        @wraps(fn)
        @require_jwt_auth
        def wrapper(user, *args, **kwargs):
            if not has_permission(user.get("role", "trader"), perm):
                return jsonify({"ok": False, "error": f"Insufficient permissions: {perm} required"}), 403
            return fn(user, *args, **kwargs)
        return wrapper
    return decorator


def require_any_role(*allowed_roles: str):
    allowed = {r.lower() for r in allowed_roles}

    def decorator(fn):
        @wraps(fn)
        @require_jwt_auth
        def wrapper(user, *args, **kwargs):
            role = (user.get("role") or "trader").lower()
            if role != "super_admin" and role not in allowed:
                return jsonify({"ok": False, "error": "Administrative access required"}), 403
            return fn(user, *args, **kwargs)
        return wrapper
    return decorator


@admin_v2_bp.get("/api/v2/admin/stats")
@require_any_role("super_admin", "admin", "analyst")
def v2_admin_stats(user):
    return jsonify(admin_service.get_platform_stats())


@admin_v2_bp.get("/api/v2/admin/users")
@require_perm("users:read")
def v2_admin_list_users(user):
    return jsonify(
        admin_service.list_users_directory(
            search=request.args.get("search", ""),
            role=request.args.get("role", ""),
            status=request.args.get("status", ""),
            page=max(1, int(request.args.get("page", 1))),
            page_size=min(100, max(1, int(request.args.get("page_size", 20)))),
            sort=request.args.get("sort", "registered_at"),
            direction="asc" if request.args.get("dir") == "asc" else "desc",
        )
    )


@admin_v2_bp.get("/api/v2/admin/users/export.csv")
@require_perm("users:read")
def v2_admin_export_users(user):
    body = admin_service.export_users_csv(
        search=request.args.get("search", ""), role=request.args.get("role", ""), status=request.args.get("status", ""),
        sort=request.args.get("sort", "registered_at"), direction="asc" if request.args.get("dir") == "asc" else "desc",
    )
    from backend.services.auth_service import record_audit_log
    record_audit_log(user["user_id"], user.get("role", "admin"), "ADMIN_USERS_EXPORT", "users/export", _client_ip(), {"rows": body.count("\r\n") - 1})
    return Response(body, mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=fingroww-users.csv"})


@admin_v2_bp.post("/api/v2/admin/users/bulk")
@require_jwt_auth
def v2_admin_bulk_users(user):
    try:
        payload = AdminBulkUserRequest.model_validate(request.get_json(silent=True) or {})
        perm = admin_service.bulk_permission(payload.action)
        if not has_permission(user.get("role", "trader"), perm):
            return jsonify({"ok": False, "error": f"Insufficient permissions: {perm} required"}), 403
        return jsonify(admin_service.bulk_user_action(user, payload.user_ids, payload.action, payload.value or "", payload.reason or "", _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/users/<target_user_id>")
@require_perm("users:read")
def v2_admin_get_user(user, target_user_id):
    try:
        return jsonify(admin_service.get_user_detail(target_user_id))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.post("/api/v2/admin/users")
@require_perm("users:write")
def v2_admin_create_user(user):
    try:
        payload = AdminCreateUserRequest.model_validate(request.get_json(silent=True) or {})
        res = admin_service.admin_create_user(user, payload.model_dump(), _client_ip())
        return jsonify(res), 201
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/users/<target_user_id>")
@require_perm("users:write")
def v2_admin_update_user(user, target_user_id):
    try:
        payload = AdminUserUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            admin_service.admin_update_user(
                user, target_user_id, payload.model_dump(exclude_none=True), _client_ip()
            )
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/users/<target_user_id>")
@require_perm("users:delete")
def v2_admin_delete_user(user, target_user_id):
    try:
        return jsonify(admin_service.admin_delete_user(user, target_user_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/sessions")
@require_perm("users:read")
def v2_admin_list_sessions(user):
    return jsonify(admin_service.list_active_sessions())


@admin_v2_bp.delete("/api/v2/admin/sessions/<session_id>")
@require_perm("users:suspend")
def v2_admin_revoke_session(user, session_id):
    try:
        return jsonify(admin_service.revoke_session_by_id(user, session_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/users/<target_user_id>/sessions")
@require_perm("users:suspend")
def v2_admin_revoke_all_user_sessions(user, target_user_id):
    try:
        return jsonify(admin_service.revoke_all_user_sessions(user, target_user_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.post("/api/v2/admin/users/<target_user_id>/reset-mfa")
@require_any_role("super_admin", "admin")
def v2_admin_reset_mfa(user, target_user_id):
    try:
        data = request.get_json(silent=True) or {}
        return jsonify(admin_service.admin_reset_mfa(user, target_user_id, str(data.get("reason") or ""), _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/paper-accounts/<account_id>")
@require_perm("users:write")
def v2_admin_update_paper_account(user, account_id):
    try:
        payload = AdminPaperAccountUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            admin_service.admin_update_paper_account(
                user, account_id, payload.model_dump(exclude_unset=True), _client_ip()
            )
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/users/<target_user_id>/status")
@require_perm("users:suspend")
def v2_admin_update_status(user, target_user_id):
    try:
        payload = AdminUserStatusUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            admin_service.update_user_status(
                user, target_user_id, payload.account_status, payload.reason, _client_ip()
            )
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/users/<target_user_id>/role")
@require_perm("roles:assign")
def v2_admin_update_role(user, target_user_id):
    try:
        payload = AdminUserRoleUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.update_user_role(user, target_user_id, payload.role, _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/users/<target_user_id>/subscription")
@require_perm("users:write")
def v2_admin_override_sub(user, target_user_id):
    try:
        payload = AdminSubscriptionUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            admin_service.admin_update_subscription(
                user, target_user_id, payload.plan_code, payload.reason, _client_ip(), payload.days
            )
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/audit-logs")
@require_perm("audit:read")
def v2_admin_audit_logs(user):
    logs = admin_service.list_audit_logs(
        action_filter=request.args.get("action", ""),
        limit=min(200, int(request.args.get("limit", 50))),
        actor_filter=request.args.get("actor_id", ""),
    )
    return jsonify({"ok": True, "count": len(logs), "logs": logs})


@admin_v2_bp.delete("/api/v2/admin/audit-logs")
@require_any_role("super_admin")
def v2_admin_purge_audit_logs(user):
    return jsonify(admin_service.purge_audit_logs(user, _client_ip()))


@admin_v2_bp.get("/api/v2/admin/email/status")
@require_any_role("super_admin")
def v2_admin_email_status(user):
    from backend.services import email_service
    return jsonify({"ok": True, "status": email_service.last_status()})


@admin_v2_bp.post("/api/v2/admin/email/test")
@require_any_role("super_admin")
def v2_admin_email_test(user):
    """Sends a test mail to the signed-in super admin's own address and reports the exact result."""
    from backend.services import email_service
    to = (user.get("email") or "").strip()
    ok = email_service.send_email(to, "FinGroww email test", "If you can read this, outgoing email works.", background=False)
    return jsonify({"ok": ok, "sent_to": to, "status": email_service.last_status()}), (200 if ok else 502)


@admin_v2_bp.get("/api/v2/admin/feature-flags")
@require_any_role("super_admin", "admin")
def v2_admin_get_flags(user):
    return jsonify({"ok": True, "flags": admin_service.get_feature_flags()})


@admin_v2_bp.post("/api/v2/admin/feature-flags")
@require_any_role("super_admin", "admin")
def v2_admin_create_flag(user):
    try:
        payload = FeatureFlagCreateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.create_feature_flag(user, payload.model_dump(), _client_ip())), 201
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/feature-flags/<key>")
@require_any_role("super_admin", "admin")
def v2_admin_toggle_flag(user, key):
    try:
        payload = FeatureFlagUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.toggle_feature_flag(user, key, payload.enabled, _client_ip(), description=payload.description))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/feature-flags/<key>")
@require_any_role("super_admin")
def v2_admin_delete_flag(user, key):
    try:
        return jsonify(admin_service.delete_feature_flag(user, key, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/tickets")
@require_perm("tickets:manage")
def v2_admin_list_tickets(user):
    tickets = admin_service.admin_list_tickets(status_filter=request.args.get("status", ""))
    return jsonify({"ok": True, "count": len(tickets), "tickets": tickets})


@admin_v2_bp.post("/api/v2/admin/tickets")
@require_perm("tickets:manage")
def v2_admin_create_ticket(user):
    try:
        payload = AdminTicketCreateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.admin_create_ticket(user, payload.model_dump(), _client_ip())), 201
    except ValidationError as exc:
        return _validation_error_response(exc)


@admin_v2_bp.put("/api/v2/admin/tickets/<ticket_id>")
@require_perm("tickets:manage")
def v2_admin_update_ticket(user, ticket_id):
    try:
        payload = AdminTicketUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.admin_update_ticket(user, ticket_id, payload.model_dump(exclude_unset=True), _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.post("/api/v2/admin/tickets/<ticket_id>/reply")
@require_perm("tickets:manage")
def v2_admin_reply_ticket(user, ticket_id):
    try:
        payload = SupportTicketReplyRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(
            admin_service.admin_reply_ticket(user, ticket_id, payload.reply_message, payload.status, _client_ip())
        )
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/tickets/<ticket_id>")
@require_any_role("super_admin", "admin")
def v2_admin_delete_ticket(user, ticket_id):
    try:
        return jsonify(admin_service.admin_delete_ticket(user, ticket_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/signals")
@require_any_role("super_admin", "admin", "analyst")
def v2_admin_list_signals(user):
    items = admin_service.list_admin_signals(
        status_filter=request.args.get("status", ""),
        symbol_filter=request.args.get("symbol", ""),
    )
    return jsonify({"ok": True, "count": len(items), "signals": items})


@admin_v2_bp.post("/api/v2/admin/signals")
@require_any_role("super_admin", "admin", "analyst")
def v2_admin_create_signal(user):
    try:
        payload = AdminSignalCreateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.create_admin_signal(user, payload.model_dump(), _client_ip())), 201
    except ValidationError as exc:
        return _validation_error_response(exc)


@admin_v2_bp.put("/api/v2/admin/signals/<signal_id>")
@require_any_role("super_admin", "admin", "analyst")
def v2_admin_update_signal(user, signal_id):
    try:
        payload = AdminSignalUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.update_admin_signal(user, signal_id, payload.model_dump(exclude_unset=True), _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/signals/<signal_id>")
@require_any_role("super_admin", "admin")
def v2_admin_delete_signal(user, signal_id):
    try:
        return jsonify(admin_service.delete_admin_signal(user, signal_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/plans")
@require_any_role("super_admin", "admin")
def v2_admin_list_plans(user):
    plans = admin_service.list_admin_plans()
    return jsonify({"ok": True, "count": len(plans), "plans": plans})


@admin_v2_bp.post("/api/v2/admin/plans")
@require_any_role("super_admin")
def v2_admin_create_plan(user):
    try:
        payload = AdminPlanCreateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.create_admin_plan(user, payload.model_dump(), _client_ip())), 201
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.put("/api/v2/admin/plans/<plan_code>")
@require_any_role("super_admin", "admin")
def v2_admin_update_plan(user, plan_code):
    try:
        payload = AdminPlanUpdateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.update_admin_plan(user, plan_code, payload.model_dump(exclude_unset=True), _client_ip()))
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/plans/<plan_code>")
@require_any_role("super_admin")
def v2_admin_delete_plan(user, plan_code):
    try:
        return jsonify(admin_service.delete_admin_plan(user, plan_code, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/payments")
@require_perm("revenue:read")
def v2_admin_list_payments(user):
    items = admin_service.list_admin_payments(
        status_filter=request.args.get("status", ""),
        limit=min(200, int(request.args.get("limit", 50))),
    )
    return jsonify({"ok": True, "count": len(items), "payments": items})


@admin_v2_bp.get("/api/v2/admin/broadcasts")
@require_any_role("super_admin", "admin")
def v2_admin_list_broadcasts(user):
    items = admin_service.list_admin_broadcasts(limit=min(100, int(request.args.get("limit", 40))))
    return jsonify({"ok": True, "count": len(items), "broadcasts": items})


@admin_v2_bp.post("/api/v2/admin/broadcasts")
@require_any_role("super_admin", "admin")
def v2_admin_send_broadcast(user):
    try:
        payload = AdminBroadcastCreateRequest.model_validate(request.get_json(silent=True) or {})
        return jsonify(admin_service.send_admin_broadcast(user, payload.model_dump(), _client_ip())), 201
    except ValidationError as exc:
        return _validation_error_response(exc)
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.delete("/api/v2/admin/broadcasts/<broadcast_id>")
@require_any_role("super_admin", "admin")
def v2_admin_delete_broadcast(user, broadcast_id):
    try:
        return jsonify(admin_service.delete_admin_broadcast(user, broadcast_id, _client_ip()))
    except admin_service.AdminServiceError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/rbac-matrix")
@require_any_role("super_admin", "admin", "support", "analyst", "content_manager")
def v2_admin_rbac_matrix(user):
    from backend.security import get_role_permissions
    return jsonify({"ok": True, "actor_role": user.get("role", "trader"),
                    "actor_permissions": sorted(get_role_permissions(user.get("role", "trader"))),
                    "matrix": admin_service.get_rbac_matrix()})


@admin_v2_bp.get("/api/v2/admin/me")
@require_jwt_auth
def v2_admin_me(user):
    """What the signed-in account may do. Any role can ask; it only reports its own permissions."""
    from backend.security import get_role_permissions
    role = (user.get("role") or "trader").lower()
    return jsonify({"ok": True, "role": role, "permissions": sorted(get_role_permissions(role))})


def _role_call(fn, *args):
    try:
        return jsonify(fn(*args))
    except role_service.RoleError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/roles")
@require_any_role("super_admin", "admin")
def v2_admin_list_roles(user):
    return jsonify(role_service.list_roles())


@admin_v2_bp.post("/api/v2/admin/roles")
@require_any_role("super_admin")
def v2_admin_create_role(user):
    try:
        payload = AdminRoleCreateRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return _validation_error_response(exc)
    res = _role_call(role_service.create_role, user, payload.model_dump(), _client_ip())
    return (res, 201) if not isinstance(res, tuple) else res


@admin_v2_bp.put("/api/v2/admin/roles/<role>")
@require_any_role("super_admin")
def v2_admin_update_role_def(user, role):
    try:
        payload = AdminRoleUpdateRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return _validation_error_response(exc)
    return _role_call(role_service.update_role, user, role, payload.model_dump(exclude_none=True), _client_ip())


@admin_v2_bp.post("/api/v2/admin/roles/<role>/reset")
@require_any_role("super_admin")
def v2_admin_reset_role(user, role):
    return _role_call(role_service.reset_role, user, role, _client_ip())


@admin_v2_bp.delete("/api/v2/admin/roles/<role>")
@require_any_role("super_admin")
def v2_admin_delete_role(user, role):
    return _role_call(role_service.delete_role, user, role, _client_ip())


@admin_v2_bp.get("/api/v2/admin/engine-diagnostics")
@require_any_role("super_admin", "admin", "analyst")
def v2_admin_engine_diagnostics(user):
    try:
        import time
        import fingroww_market_server as srv
        diag = srv.paper_manager.get_engine_diagnostics()
        sre_raw = getattr(srv, "_sre_metrics", {}) or {}
        now_t = time.time()
        last_beat = float(sre_raw.get("bg_worker_last_beat") or 0.0)
        sre_telemetry = {
            "uptime_sec": round(now_t - float(sre_raw.get("started_at") or now_t), 1),
            "total_api_requests": int(sre_raw.get("total_api_requests") or 0),
            "error_5xx_count": int(sre_raw.get("error_5xx_count") or 0),
            "bg_worker_ticks": int(sre_raw.get("bg_worker_ticks") or 0),
            "bg_worker_heartbeat_age_sec": round(now_t - last_beat, 1) if last_beat > 0 else None,
        }
        return jsonify({"ok": True, **diag, "sre_telemetry": sre_telemetry})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


@admin_v2_bp.get("/api/v2/support/tickets")
@require_jwt_auth
def v2_user_list_tickets(user):
    items = admin_service.list_user_tickets(user["user_id"])
    return jsonify({"ok": True, "count": len(items), "tickets": items})


@admin_v2_bp.post("/api/v2/support/tickets")
@require_jwt_auth
def v2_user_create_ticket(user):
    try:
        payload = SupportTicketCreateRequest.model_validate(request.get_json(silent=True) or {})
        res = admin_service.create_support_ticket(
            user, payload.subject, payload.message, payload.priority, payload.category
        )
        return jsonify(res), 201
    except ValidationError as exc:
        return _validation_error_response(exc)


# --- Site configuration: launch offer, displayed prices, announcement banner --------------------
@admin_v2_bp.get("/api/v2/public/site-config")
def v2_public_site_config():
    resp = jsonify(site_config_service.public_config())
    resp.headers["Cache-Control"] = "public, max-age=60"
    return resp


@admin_v2_bp.get("/api/v2/admin/site-config")
@require_any_role("super_admin", "admin")
def v2_admin_get_site_config(user):
    return jsonify({"ok": True, "config": site_config_service.get_config(), "public": site_config_service.public_config()})


@admin_v2_bp.put("/api/v2/admin/site-config")
@require_any_role("super_admin", "admin")
def v2_admin_update_site_config(user):
    try:
        return jsonify(site_config_service.update_config(user, request.get_json(silent=True) or {}, _client_ip()))
    except site_config_service.SiteConfigError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


# --- Coupons and the plan-request inbox ---------------------------------------------------------
def _grant_call(fn, *args):
    try:
        return jsonify(fn(*args))
    except grants_service.GrantError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/coupons")
@require_any_role("super_admin", "admin")
def v2_admin_list_coupons(user):
    return jsonify({"ok": True, "coupons": grants_service.list_coupons()})


@admin_v2_bp.post("/api/v2/admin/coupons")
@require_any_role("super_admin", "admin")
def v2_admin_create_coupon(user):
    try:
        payload = AdminCouponRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return _validation_error_response(exc)
    res = _grant_call(grants_service.create_coupon, user, payload.model_dump(exclude_none=True), _client_ip())
    return res if isinstance(res, tuple) else (res, 201)


@admin_v2_bp.put("/api/v2/admin/coupons/<code>")
@require_any_role("super_admin", "admin")
def v2_admin_update_coupon(user, code):
    try:
        payload = AdminCouponRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return _validation_error_response(exc)
    data = payload.model_dump(exclude_none=True)
    data.pop("code", None)
    return _grant_call(grants_service.update_coupon, user, code, data, _client_ip())


@admin_v2_bp.delete("/api/v2/admin/coupons/<code>")
@require_any_role("super_admin", "admin")
def v2_admin_delete_coupon(user, code):
    return _grant_call(grants_service.delete_coupon, user, code, _client_ip())


@admin_v2_bp.get("/api/v2/admin/plan-requests")
@require_any_role("super_admin", "admin")
def v2_admin_list_plan_requests(user):
    return jsonify({"ok": True, "requests": grants_service.list_requests(request.args.get("status", ""))})


@admin_v2_bp.post("/api/v2/admin/plan-requests/<request_id>/review")
@require_any_role("super_admin", "admin")
def v2_admin_review_plan_request(user, request_id):
    try:
        payload = PlanRequestReview.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return _validation_error_response(exc)
    return _grant_call(grants_service.review_request, user, request_id, payload.approve, payload.days, payload.note or "", _client_ip())


# -------------------------------------------------------------------------
# TRADING CONTROLS: AI limits, kill switch, approvals, holidays, leaderboard moderation
# -------------------------------------------------------------------------
def _ctl(fn):
    try:
        return fn()
    except tcs.ControlError as exc:
        return jsonify({"ok": False, "error": exc.message}), exc.status_code


@admin_v2_bp.get("/api/v2/admin/ai/limits")
@require_any_role("super_admin", "admin")
def v2_admin_ai_limits(user):
    return jsonify({"ok": True, "limits": tcs.get_ai_limits(fresh=True)})


@admin_v2_bp.put("/api/v2/admin/ai/limits")
@require_any_role("super_admin", "admin")
def v2_admin_ai_limits_update(user):
    return _ctl(lambda: jsonify(tcs.update_ai_limits(user, request.get_json(silent=True) or {}, _client_ip())))


@admin_v2_bp.post("/api/v2/admin/ai/kill-switch")
@require_any_role("super_admin", "admin")
def v2_admin_kill_switch(user):
    data = request.get_json(silent=True) or {}
    return _ctl(lambda: jsonify(tcs.set_kill_switch(user, bool(data.get("on")), str(data.get("reason") or ""), _client_ip())))


@admin_v2_bp.get("/api/v2/admin/approvals")
@require_any_role("super_admin", "admin")
def v2_admin_approvals(user):
    return jsonify({"ok": True, "approvals": tcs.list_approvals(request.args.get("status", ""))})


@admin_v2_bp.post("/api/v2/admin/approvals/<approval_id>/<decision>")
@require_any_role("super_admin")
def v2_admin_approval_review(user, approval_id, decision):
    if decision not in ("approve", "reject"):
        return jsonify({"ok": False, "error": "Decision must be approve or reject"}), 400
    note = str((request.get_json(silent=True) or {}).get("note") or "")
    return _ctl(lambda: jsonify(tcs.review_approval(user, approval_id, decision == "approve", note, _client_ip())))


@admin_v2_bp.get("/api/v2/admin/holidays")
@require_any_role("super_admin", "admin")
def v2_admin_holidays(user):
    return jsonify({"ok": True, "holidays": tcs.list_holidays()})


@admin_v2_bp.post("/api/v2/admin/holidays")
@require_any_role("super_admin", "admin")
def v2_admin_holiday_add(user):
    data = request.get_json(silent=True) or {}
    return _ctl(lambda: jsonify(tcs.add_holiday(user, str(data.get("date") or ""), str(data.get("note") or ""), _client_ip())))


@admin_v2_bp.delete("/api/v2/admin/holidays/<day>")
@require_any_role("super_admin", "admin")
def v2_admin_holiday_delete(user, day):
    return _ctl(lambda: jsonify(tcs.delete_holiday(user, day, _client_ip())))


@admin_v2_bp.get("/api/v2/admin/leaderboard/hidden")
@require_any_role("super_admin", "admin")
def v2_admin_lb_hidden(user):
    return jsonify({"ok": True, "hidden": tcs.list_hidden()})


@admin_v2_bp.post("/api/v2/admin/leaderboard/hide")
@require_any_role("super_admin", "admin")
def v2_admin_lb_hide(user):
    data = request.get_json(silent=True) or {}
    return _ctl(lambda: jsonify(tcs.hide_from_leaderboard(user, str(data.get("user_name") or ""), str(data.get("reason") or ""), _client_ip())))


@admin_v2_bp.post("/api/v2/admin/leaderboard/unhide")
@require_any_role("super_admin", "admin")
def v2_admin_lb_unhide(user):
    data = request.get_json(silent=True) or {}
    return _ctl(lambda: jsonify(tcs.unhide_from_leaderboard(user, str(data.get("user_name") or ""), _client_ip())))

