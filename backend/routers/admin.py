"""
FinGroww SaaS Platform — FastAPI v2 Admin Control Centre & Support Centre Router.
Strict RBAC enforcement on every endpoint.
"""

from typing import Any, Dict
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from backend.dependencies import get_client_ip, get_current_user, require_permission, require_roles
from backend.schemas import (
    AdminBroadcastCreateRequest,
    AdminCreateUserRequest,
    AdminPaperAccountUpdateRequest,
    AdminPlanCreateRequest,
    AdminPlanUpdateRequest,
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
from backend.services import admin_service

router = APIRouter(prefix="/api/v2", tags=["Admin & Support v2"])


# -------------------------------------------------------------------------
# ADMIN CONTROL CENTRE ENDPOINTS (/api/v2/admin/*)
# -------------------------------------------------------------------------
@router.get("/admin/stats")
def get_admin_stats(
    user: Dict[str, Any] = Depends(require_roles("super_admin", "admin", "analyst")),
) -> Dict[str, Any]:
    return admin_service.get_platform_stats()


@router.get("/admin/users")
def admin_list_users(
    search: str = Query(default=""),
    role: str = Query(default=""),
    status: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: Dict[str, Any] = Depends(require_permission("users:read")),
) -> Dict[str, Any]:
    return admin_service.list_users_directory(search=search, role=role, status=status, page=page, page_size=page_size)


@router.post("/admin/users", status_code=201)
def admin_create_user(
    payload: AdminCreateUserRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:write")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_create_user(actor, payload.model_dump(), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/users/{target_user_id}")
def admin_get_user_detail(
    target_user_id: str,
    user: Dict[str, Any] = Depends(require_permission("users:read")),
) -> Dict[str, Any]:
    try:
        return admin_service.get_user_detail(target_user_id)
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/users/{target_user_id}")
def admin_update_user(
    target_user_id: str,
    payload: AdminUserUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:write")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_update_user(
            actor, target_user_id, payload.model_dump(exclude_unset=True), get_client_ip(request)
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/users/{target_user_id}")
def admin_delete_user(
    target_user_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:delete")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_delete_user(actor, target_user_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/sessions")
def admin_list_sessions(
    actor: Dict[str, Any] = Depends(require_permission("users:read")),
) -> Dict[str, Any]:
    return admin_service.list_active_sessions()


@router.delete("/admin/sessions/{session_id}")
def admin_revoke_session(
    session_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:suspend")),
) -> Dict[str, Any]:
    try:
        return admin_service.revoke_session_by_id(actor, session_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/users/{target_user_id}/sessions")
def admin_revoke_all_user_sessions(
    target_user_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:suspend")),
) -> Dict[str, Any]:
    try:
        return admin_service.revoke_all_user_sessions(actor, target_user_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/paper-accounts/{account_id}")
def admin_update_paper_account_route(
    account_id: str,
    payload: AdminPaperAccountUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:write")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_update_paper_account(
            actor, account_id, payload.model_dump(exclude_unset=True), get_client_ip(request)
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/users/{target_user_id}/status")
def admin_update_user_status(
    target_user_id: str,
    payload: AdminUserStatusUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:suspend")),
) -> Dict[str, Any]:
    try:
        return admin_service.update_user_status(
            actor, target_user_id, payload.account_status, payload.reason, get_client_ip(request)
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/users/{target_user_id}/role")
def admin_update_user_role(
    target_user_id: str,
    payload: AdminUserRoleUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("roles:assign")),
) -> Dict[str, Any]:
    try:
        return admin_service.update_user_role(actor, target_user_id, payload.role, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/users/{target_user_id}/subscription")
def admin_override_subscription(
    target_user_id: str,
    payload: AdminSubscriptionUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("users:write")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_update_subscription(
            actor, target_user_id, payload.plan_code, payload.reason, get_client_ip(request)
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/audit-logs")
def admin_get_audit_logs(
    action: str = Query(default=""),
    actor_id: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Dict[str, Any] = Depends(require_permission("audit:read")),
) -> Dict[str, Any]:
    logs = admin_service.list_audit_logs(action_filter=action, limit=limit, actor_filter=actor_id)
    return {"ok": True, "count": len(logs), "logs": logs}


@router.delete("/admin/audit-logs")
def admin_purge_audit_logs(
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin")),
) -> Dict[str, Any]:
    return admin_service.purge_audit_logs(actor, get_client_ip(request))


@router.get("/admin/feature-flags")
def admin_get_feature_flags(
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    flags = admin_service.get_feature_flags()
    return {"ok": True, "flags": flags}


@router.post("/admin/feature-flags", status_code=201)
def admin_create_feature_flag(
    payload: FeatureFlagCreateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.create_feature_flag(actor, payload.model_dump(), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/feature-flags/{key}")
def admin_toggle_feature_flag(
    key: str,
    payload: FeatureFlagUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.toggle_feature_flag(
            actor, key, payload.enabled, get_client_ip(request), description=payload.description
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/feature-flags/{key}")
def admin_delete_feature_flag(
    key: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.delete_feature_flag(actor, key, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/tickets")
def admin_list_support_tickets(
    status: str = Query(default=""),
    actor: Dict[str, Any] = Depends(require_permission("tickets:manage")),
) -> Dict[str, Any]:
    tickets = admin_service.admin_list_tickets(status_filter=status)
    return {"ok": True, "count": len(tickets), "tickets": tickets}


@router.post("/admin/tickets", status_code=201)
def admin_create_support_ticket(
    payload: AdminTicketCreateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("tickets:manage")),
) -> Dict[str, Any]:
    return admin_service.admin_create_ticket(actor, payload.model_dump(), get_client_ip(request))


@router.put("/admin/tickets/{ticket_id}")
def admin_update_support_ticket(
    ticket_id: str,
    payload: AdminTicketUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("tickets:manage")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_update_ticket(actor, ticket_id, payload.model_dump(exclude_unset=True), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/admin/tickets/{ticket_id}/reply")
def admin_reply_support_ticket(
    ticket_id: str,
    payload: SupportTicketReplyRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_permission("tickets:manage")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_reply_ticket(
            actor, ticket_id, payload.reply_message, payload.status, get_client_ip(request)
        )
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/tickets/{ticket_id}")
def admin_delete_support_ticket(
    ticket_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.admin_delete_ticket(actor, ticket_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


# Signals CRUD
@router.get("/admin/signals")
def admin_get_signals(
    status: str = Query(default=""),
    symbol: str = Query(default=""),
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin", "analyst")),
) -> Dict[str, Any]:
    items = admin_service.list_admin_signals(status_filter=status, symbol_filter=symbol)
    return {"ok": True, "count": len(items), "signals": items}


@router.post("/admin/signals", status_code=201)
def admin_post_signal(
    payload: AdminSignalCreateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin", "analyst")),
) -> Dict[str, Any]:
    return admin_service.create_admin_signal(actor, payload.model_dump(), get_client_ip(request))


@router.put("/admin/signals/{signal_id}")
def admin_put_signal(
    signal_id: str,
    payload: AdminSignalUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin", "analyst")),
) -> Dict[str, Any]:
    try:
        return admin_service.update_admin_signal(actor, signal_id, payload.model_dump(exclude_unset=True), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/signals/{signal_id}")
def admin_del_signal(
    signal_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.delete_admin_signal(actor, signal_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


# Plans CRUD & Payments
@router.get("/admin/plans")
def admin_get_plans(
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    plans = admin_service.list_admin_plans()
    return {"ok": True, "count": len(plans), "plans": plans}


@router.post("/admin/plans", status_code=201)
def admin_post_plan(
    payload: AdminPlanCreateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.create_admin_plan(actor, payload.model_dump(), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.put("/admin/plans/{plan_code}")
def admin_put_plan(
    plan_code: str,
    payload: AdminPlanUpdateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.update_admin_plan(actor, plan_code, payload.model_dump(exclude_unset=True), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/plans/{plan_code}")
def admin_del_plan(
    plan_code: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.delete_admin_plan(actor, plan_code, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/payments")
def admin_get_payments(
    status: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Dict[str, Any] = Depends(require_permission("revenue:read")),
) -> Dict[str, Any]:
    items = admin_service.list_admin_payments(status_filter=status, limit=limit)
    return {"ok": True, "count": len(items), "payments": items}


# Broadcasts CRUD & RBAC Matrix
@router.get("/admin/broadcasts")
def admin_get_broadcasts(
    limit: int = Query(default=40, ge=1, le=100),
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    items = admin_service.list_admin_broadcasts(limit=limit)
    return {"ok": True, "count": len(items), "broadcasts": items}


@router.post("/admin/broadcasts", status_code=201)
def admin_post_broadcast(
    payload: AdminBroadcastCreateRequest,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.send_admin_broadcast(actor, payload.model_dump(), get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.delete("/admin/broadcasts/{broadcast_id}")
def admin_del_broadcast(
    broadcast_id: str,
    request: Request,
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin")),
) -> Dict[str, Any]:
    try:
        return admin_service.delete_admin_broadcast(actor, broadcast_id, get_client_ip(request))
    except admin_service.AdminServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/admin/rbac-matrix")
def admin_get_rbac_matrix(
    actor: Dict[str, Any] = Depends(require_roles("super_admin", "admin", "support", "analyst", "content_manager")),
) -> Dict[str, Any]:
    return {"ok": True, "actor_role": actor.get("role", "trader"), "matrix": admin_service.get_rbac_matrix()}


# -------------------------------------------------------------------------
# USER SUPPORT CENTRE ENDPOINTS (/api/v2/support/*)
# -------------------------------------------------------------------------
@router.get("/support/tickets")
def list_my_tickets(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    items = admin_service.list_user_tickets(user["user_id"])
    return {"ok": True, "count": len(items), "tickets": items}


@router.post("/support/tickets", status_code=201)
def create_my_ticket(
    payload: SupportTicketCreateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return admin_service.create_support_ticket(
        user, payload.subject, payload.message, payload.priority, payload.category
    )
