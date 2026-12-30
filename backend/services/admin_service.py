"""
FinGroww SaaS Platform — Administrative Control Centre & Support Ticket Service (Phase 4).
Provides verifiable platform KPIs, user directory, moderation, RBAC role assignments,
subscription administration, audit logging, feature flags, and support desk operations.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.database import db_manager
from backend.security import hash_password
from backend.services import auth_service
from backend.services.auth_service import (
    _resolve_unique_trading_name,
    _sanitize_user,
    ensure_paper_and_broker_user,
    record_audit_log,
)


class AdminServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat()


def _check_assignable_role(actor: Dict[str, Any], new_role: str) -> None:
    """The role must exist, and nobody can hand out more power than they hold themselves."""
    from backend import security
    from backend.services import role_service
    if not role_service.role_exists(new_role):
        raise AdminServiceError(f"Unknown role '{new_role}'", 400)
    actor_role = (actor.get("role") or "trader").lower()
    if actor_role == "super_admin":
        return
    if new_role in ("super_admin", "admin"):
        raise AdminServiceError("Only Super Admin can assign Admin or Super Admin role", 403)
    extra = security.get_role_permissions(new_role) - security.get_role_permissions(actor_role)
    if extra and "admin:*" not in security.get_role_permissions(actor_role):
        raise AdminServiceError("You cannot assign a role with permissions you do not have yourself", 403)


def _guard_staff_target(actor: Dict[str, Any], target: Dict[str, Any], allow_self: bool = False) -> None:
    """Only a Super Admin may act on Admin or Super Admin accounts (resetting their password, changing
    status or role). An Admin could otherwise take over another Admin by resetting that password."""
    actor_role = (actor.get("role") or "trader").lower()
    target_role = (target.get("role") or "trader").lower()
    if actor_role == "super_admin" or target_role not in ("admin", "super_admin"):
        return
    if allow_self and actor.get("user_id") == target.get("user_id"):
        return
    raise AdminServiceError("Only a Super Admin can change an Admin or Super Admin account", 403)


def _would_remove_last_super_admin(target: Dict[str, Any]) -> bool:
    if (target.get("role") or "").lower() != "super_admin":
        return False
    others = db_manager.collection("users").count_documents(
        {"role": "super_admin", "account_status": "active", "user_id": {"$ne": target.get("user_id")}})
    return others == 0


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


# -------------------------------------------------------------------------
# PLATFORM ANALYTICS & HEALTH
# -------------------------------------------------------------------------
def get_platform_stats() -> Dict[str, Any]:
    from backend.services import grants_service
    grants_service.expire_due()
    now = _now_utc()
    cutoff_24h = now - timedelta(hours=24)
    cutoff_7d = now - timedelta(days=7)
    cutoff_30d = now - timedelta(days=30)

    users = list(db_manager.collection("users").find({"account_status": {"$ne": "deleted"}}, {"_id": 0, "password_hash": 0}))
    total_users = len(users)
    free_users = 0
    pro_users = 0
    new_24h = 0
    new_7d = 0
    dau_24h = 0
    mau_30d = 0

    for u in users:
        plan = u.get("subscription_plan", "free")
        if plan == "free":
            free_users += 1
        else:
            pro_users += 1

        reg_dt = _parse_iso(u.get("registered_at") or u.get("created_at"))
        if reg_dt:
            if reg_dt >= cutoff_24h:
                new_24h += 1
            if reg_dt >= cutoff_7d:
                new_7d += 1

        login_dt = _parse_iso(u.get("last_login_at"))
        if login_dt:
            if login_dt >= cutoff_24h:
                dau_24h += 1
            if login_dt >= cutoff_30d:
                mau_30d += 1

    # Verified revenue strictly from completed payments
    payments = list(db_manager.collection("payments").find({"status": "SUCCEEDED"}, {"_id": 0}))
    total_revenue = round(sum(float(p.get("amount_inr", 0.0)) for p in payments), 2)
    monthly_revenue = 0.0
    for p in payments:
        p_dt = _parse_iso(p.get("paid_at") or p.get("created_at"))
        if p_dt and p_dt >= cutoff_30d:
            monthly_revenue += float(p.get("amount_inr", 0.0))
    monthly_revenue = round(monthly_revenue, 2)

    # Conversion & Churn strictly computed from subscriptions
    subs = list(db_manager.collection("subscriptions").find({}, {"_id": 0}))
    cancelled_subs = sum(1 for s in subs if s.get("status") == "cancelled")
    paid_subs_total = sum(1 for s in subs if s.get("plan_code") != "free")
    conversion_rate_pct = round((pro_users / total_users) * 100.0, 2) if total_users > 0 else 0.0
    churn_rate_pct = round((cancelled_subs / paid_subs_total) * 100.0, 2) if paid_subs_total > 0 else 0.0

    open_tickets = db_manager.collection("support_tickets").count_documents({"status": {"$in": ["open", "investigating"]}})
    total_trades = db_manager.collection("paper_trades").count_documents({})
    active_sessions = db_manager.collection("sessions").count_documents({"is_revoked": False})

    return {
        "ok": True,
        "kpis": {
            "total_users": total_users,
            "dau_24h": dau_24h,
            "mau_30d": mau_30d,
            "new_registrations_24h": new_24h,
            "new_registrations_7d": new_7d,
            "free_users": free_users,
            "pro_users": pro_users,
            "conversion_rate_pct": conversion_rate_pct,
            "churn_rate_pct": churn_rate_pct,
            "total_revenue_inr": total_revenue,
            "monthly_revenue_inr": monthly_revenue,
            "open_support_tickets": open_tickets,
            "total_paper_trades": total_trades,
            "active_sessions": active_sessions,
        },
        "platform_health": {
            "status": "healthy",
            "db_mode": db_manager.mode,
            "timestamp": _now_iso(),
        },
    }


# -------------------------------------------------------------------------
# USER DIRECTORY & MODERATION
# -------------------------------------------------------------------------
def list_users_directory(
    search: str = "",
    role: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    sort: str = "registered_at",
    direction: str = "desc",
) -> Dict[str, Any]:
    from backend.services import grants_service
    grants_service.expire_due()
    users = list(db_manager.collection("users").find({}, {"_id": 0, "password_hash": 0}).sort("registered_at", -1))
    active_sessions = list(db_manager.collection("sessions").find({"is_revoked": False}, {"_id": 0, "user_id": 1, "last_used_at": 1}))
    sessions_by_uid: Dict[str, int] = {}
    for s in active_sessions:
        uid = s.get("user_id")
        if uid:
            sessions_by_uid[uid] = sessions_by_uid.get(uid, 0) + 1

    paper_accs = list(db_manager.collection("paper_accounts").find({}, {"_id": 0, "user_id": 1, "virtual_capital": 1, "available_balance": 1, "is_default": 1}))
    paper_by_uid: Dict[str, Dict[str, Any]] = {}
    for pa in paper_accs:
        uid = pa.get("user_id")
        if uid and (uid not in paper_by_uid or pa.get("is_default")):
            paper_by_uid[uid] = pa

    q = search.strip().lower()
    filtered = []
    for u in users:
        st_val = (u.get("account_status") or "active").lower()
        if not status and st_val == "deleted":
            continue
        if role and (u.get("role") or "").lower() != role.lower():
            continue
        if status and st_val != status.lower():
            continue
        if q:
            haystack = " ".join([
                str(u.get("user_id") or ""),
                str(u.get("email") or ""),
                str(u.get("username") or ""),
                str(u.get("full_name") or ""),
                str(u.get("trading_profile_name") or ""),
            ]).lower()
            if q not in haystack:
                continue
        clean = _sanitize_user(u)
        uid = clean.get("user_id", "")
        ses_cnt = sessions_by_uid.get(uid, 0)
        pa = paper_by_uid.get(uid, {})
        clean["active_sessions_count"] = ses_cnt
        clean["is_online"] = ses_cnt > 0
        clean["paper_capital"] = float(pa.get("virtual_capital", 100000.0))
        clean["paper_balance"] = float(pa.get("available_balance", 100000.0))
        filtered.append(clean)

    sort_keys = {"registered_at": "registered_at", "email": "email", "name": "full_name", "role": "role",
                 "status": "account_status", "plan": "subscription_plan", "last_login": "last_login_at"}
    field = sort_keys.get(sort, "registered_at")
    filtered.sort(key=lambda r: str(r.get(field) or "").lower(), reverse=(direction != "asc"))
    total = len(filtered)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "ok": True,
        "total": total,
        "page": page,
        "page_size": page_size,
        "users": filtered[start:end],
    }


def get_user_detail(target_user_id: str) -> Dict[str, Any]:
    user_doc = db_manager.collection("users").find_one({"user_id": target_user_id}, {"_id": 0, "password_hash": 0})
    if not user_doc:
        raise AdminServiceError("Target user not found", 404)

    accounts = list(db_manager.collection("paper_accounts").find({"user_id": target_user_id}, {"_id": 0}))
    sessions = list(db_manager.collection("sessions").find({"user_id": target_user_id, "is_revoked": False}, {"_id": 0, "refresh_token_hash": 0}))
    history = list(db_manager.collection("login_history").find({"user_id": target_user_id}, {"_id": 0}).sort("logged_in_at", -1).limit(10))
    tickets = list(db_manager.collection("support_tickets").find({"user_id": target_user_id}, {"_id": 0}).sort("created_at", -1))

    return {
        "ok": True,
        "user": _sanitize_user(user_doc),
        "paper_accounts": accounts,
        "active_sessions": len(sessions),
        "login_history": history,
        "support_tickets": tickets,
    }


def update_user_status(actor: Dict[str, Any], target_user_id: str, new_status: str, reason: str, ip: str = "unknown") -> Dict[str, Any]:
    if actor["user_id"] == target_user_id and new_status != "active":
        raise AdminServiceError("Administrators cannot suspend or ban their own account", 400)

    col = db_manager.collection("users")
    target = col.find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)

    _guard_staff_target(actor, target)
    if new_status != "active" and _would_remove_last_super_admin(target):
        raise AdminServiceError("Cannot suspend the last active Super Admin", 400)

    col.update_one(
        {"user_id": target_user_id},
        {"$set": {"account_status": new_status, "status_reason": reason, "status_updated_at": _now_iso()}},
    )

    if new_status in ("pending", "suspended", "banned"):
        # Immediately invalidate all JWT refresh/access sessions
        db_manager.collection("sessions").update_many(
            {"user_id": target_user_id},
            {"$set": {"is_revoked": True, "revoked_at": _now_iso()}},
        )
        try:
            from backend.services.auth_service import invalidate_user_token_cache
            invalidate_user_token_cache(target_user_id)
        except Exception:
            pass

    record_audit_log(
        actor["user_id"],
        actor.get("role", "admin"),
        f"ADMIN_USER_STATUS_{new_status.upper()}",
        f"users/{target_user_id}",
        ip,
        {"reason": reason},
    )
    updated = col.find_one({"user_id": target_user_id}, {"_id": 0, "password_hash": 0})
    return {"ok": True, "user": _sanitize_user(updated)}


def update_user_role(actor: Dict[str, Any], target_user_id: str, new_role: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("users")
    target = col.find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)

    old_role = target.get("role", "trader")
    new_role = str(new_role).lower()
    _check_assignable_role(actor, new_role)
    if actor["user_id"] == target_user_id and new_role != old_role:
        raise AdminServiceError("You cannot change your own role", 400)
    if old_role == "super_admin" and new_role != "super_admin":
        if col.count_documents({"role": "super_admin", "account_status": {"$ne": "deleted"}}) <= 1:
            raise AdminServiceError("Cannot demote the last remaining Super Admin", 400)
    col.update_one({"user_id": target_user_id}, {"$set": {"role": new_role, "role_updated_at": _now_iso()}})
    if new_role != old_role:
        db_manager.collection("sessions").update_many({"user_id": target_user_id}, {"$set": {"is_revoked": True, "revoked_at": _now_iso()}})

    record_audit_log(
        actor["user_id"],
        actor.get("role", "super_admin"),
        "ADMIN_ROLE_ASSIGN",
        f"users/{target_user_id}",
        ip,
        {"old_role": old_role, "new_role": new_role},
    )
    updated = col.find_one({"user_id": target_user_id}, {"_id": 0, "password_hash": 0})
    return {"ok": True, "user": _sanitize_user(updated)}


def admin_update_subscription(actor: Dict[str, Any], target_user_id: str, plan_code: str, reason: str, ip: str = "unknown", days: Optional[int] = None) -> Dict[str, Any]:
    from backend.services import grants_service
    try:
        grants_service.grant_plan(actor, target_user_id, plan_code, days, reason, source="admin", ip=ip)
    except grants_service.GrantError as exc:
        raise AdminServiceError(exc.message, exc.status_code)
    updated = db_manager.collection("users").find_one({"user_id": target_user_id}, {"_id": 0, "password_hash": 0})
    return {"ok": True, "user": _sanitize_user(updated)}


# -------------------------------------------------------------------------
# AUDIT LOGS & FEATURE FLAGS (FULL CRUD)
# -------------------------------------------------------------------------
def list_audit_logs(action_filter: str = "", limit: int = 50, actor_filter: str = "") -> List[Dict[str, Any]]:
    filt: Dict[str, Any] = {}
    if action_filter.strip():
        filt["action"] = action_filter.strip().upper()
    if actor_filter.strip():
        filt["actor_user_id"] = {"$regex": actor_filter.strip(), "$options": "i"}
    return list(
        db_manager.collection("audit_logs")
        .find(filt, {"_id": 0})
        .sort("timestamp", -1)
        .limit(min(limit, 200))
    )


AUDIT_RETENTION_DAYS = 365


def purge_audit_logs(actor: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    """The audit trail is kept for a year. This only removes entries older than that; recent ones can never be erased."""
    col = db_manager.collection("audit_logs")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=AUDIT_RETENTION_DAYS)).isoformat()
    deleted = col.delete_many({"timestamp": {"$lt": cutoff}}).deleted_count
    record_audit_log(
        actor["user_id"],
        actor.get("role", "super_admin"),
        "ADMIN_AUDIT_PURGE",
        "audit_logs",
        ip,
        {"purged_count": deleted},
    )
    return {"ok": True, "purged_count": deleted}


def get_feature_flags() -> List[Dict[str, Any]]:
    return list(db_manager.collection("feature_flags").find({}, {"_id": 0}))


def create_feature_flag(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("feature_flags")
    key = str(data.get("key") or "").strip().lower()
    if col.find_one({"key": key}):
        raise AdminServiceError(f"Feature flag '{key}' already exists", 409)
    now_iso = _now_iso()
    doc = {
        "key": key,
        "enabled": bool(data.get("enabled", True)),
        "description": str(data.get("description") or "").strip(),
        "updated_at": now_iso,
        "updated_by": actor["user_id"],
    }
    col.insert_one(doc)
    doc.pop("_id", None)
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_FEATURE_FLAG_CREATE", f"feature_flags/{key}", ip, {"enabled": doc["enabled"]})
    return {"ok": True, "flag": doc}


def toggle_feature_flag(
    actor: Dict[str, Any],
    key: str,
    enabled: Optional[bool] = None,
    ip: str = "unknown",
    description: Optional[str] = None,
) -> Dict[str, Any]:
    col = db_manager.collection("feature_flags")
    existing = col.find_one({"key": key})
    if not existing:
        raise AdminServiceError(f"Feature flag '{key}' not found", 404)

    updates: Dict[str, Any] = {"updated_at": _now_iso(), "updated_by": actor["user_id"]}
    if enabled is not None:
        updates["enabled"] = bool(enabled)
    if description is not None:
        updates["description"] = str(description).strip()
    col.update_one({"key": key}, {"$set": updates})
    record_audit_log(
        actor["user_id"],
        actor.get("role", "admin"),
        "FEATURE_FLAG_TOGGLE",
        f"feature_flags/{key}",
        ip,
        {"enabled": updates.get("enabled", existing.get("enabled"))},
    )
    return {"ok": True, "flag": col.find_one({"key": key}, {"_id": 0})}


def delete_feature_flag(actor: Dict[str, Any], key: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("feature_flags")
    existing = col.find_one({"key": key})
    if not existing:
        raise AdminServiceError(f"Feature flag '{key}' not found", 404)
    col.delete_one({"key": key})
    record_audit_log(actor["user_id"], actor.get("role", "super_admin"), "ADMIN_FEATURE_FLAG_DELETE", f"feature_flags/{key}", ip, {})
    return {"ok": True, "deleted_key": key}


# -------------------------------------------------------------------------
# SUPPORT TICKETS (USER & ADMIN DESK)
# -------------------------------------------------------------------------
def create_support_ticket(user: Dict[str, Any], subject: str, message: str, priority: str = "medium", category: str = "other") -> Dict[str, Any]:
    now_iso = _now_iso()
    ticket = {
        "ticket_id": f"TKT-{uuid.uuid4().hex[:8].upper()}",
        "user_id": user["user_id"],
        "user_email": user.get("email"),
        "subject": subject.strip(),
        "priority": priority,
        "category": category,
        "status": "open",
        "messages": [
            {
                "sender_id": user["user_id"],
                "sender_role": user.get("role", "trader"),
                "body": message.strip(),
                "sent_at": now_iso,
            }
        ],
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    db_manager.collection("support_tickets").insert_one(ticket)
    ticket.pop("_id", None)
    return {"ok": True, "ticket": ticket}


def list_user_tickets(user_id: str) -> List[Dict[str, Any]]:
    return list(db_manager.collection("support_tickets").find({"user_id": user_id}, {"_id": 0}).sort("updated_at", -1))


def admin_list_tickets(status_filter: str = "") -> List[Dict[str, Any]]:
    filt: Dict[str, Any] = {}
    if status_filter.strip():
        filt["status"] = status_filter.strip().lower()
    return list(db_manager.collection("support_tickets").find(filt, {"_id": 0}).sort("updated_at", -1))


def admin_reply_ticket(actor: Dict[str, Any], ticket_id: str, reply_message: str, new_status: Optional[str] = None, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("support_tickets")
    ticket = col.find_one({"ticket_id": ticket_id})
    if not ticket:
        raise AdminServiceError("Support ticket not found", 404)

    now_iso = _now_iso()
    msg_obj = {
        "sender_id": actor["user_id"],
        "sender_role": actor.get("role", "support"),
        "body": reply_message.strip(),
        "sent_at": now_iso,
    }
    update_doc: Dict[str, Any] = {
        "$push": {"messages": msg_obj},
        "$set": {"updated_at": now_iso, "status": new_status or ticket.get("status", "investigating")},
    }
    col.update_one({"ticket_id": ticket_id}, update_doc)

    # Notify ticket owner
    db_manager.collection("notifications").insert_one({
        "notification_id": f"NTF-{uuid.uuid4().hex[:8].upper()}",
        "user_id": ticket["user_id"],
        "title": f"Support Update ({ticket_id})",
        "message": f"FinGroww Support replied to '{ticket['subject']}'. Status: {new_status or ticket.get('status')}",
        "category": "support",
        "is_read": False,
        "created_at": now_iso,
    })

    record_audit_log(actor["user_id"], actor.get("role", "support"), "TICKET_REPLY", f"support_tickets/{ticket_id}", ip, {"status": new_status})
    return {"ok": True, "ticket": col.find_one({"ticket_id": ticket_id}, {"_id": 0})}


# -------------------------------------------------------------------------
# COMPLETE SUPER ADMIN USER & SESSION CRUD MANAGEMENT
# -------------------------------------------------------------------------
def admin_create_user(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    """Creates a new Trader or Admin user directly from the Super Admin / Admin Control Centre."""
    target_role = (data.get("role") or "trader").lower()
    actor_role = (actor.get("role") or "trader").lower()
    _check_assignable_role(actor, target_role)

    try:
        reg_res = auth_service.register_user(
            email=data["email"],
            password=data["password"],
            full_name=data["full_name"],
            username=data.get("username"),
            mobile_number=data.get("mobile_number"),
            role=target_role,
            approved=True,
            ip_address=f"admin_create:{actor['user_id']}",
            user_agent="FinGroww Admin Console",
        )
    except auth_service.AuthError as exc:
        raise AdminServiceError(exc.message, exc.status_code)

    created = reg_res["user"]
    uid = created["user_id"]
    now_iso = _now_iso()
    plan_code = (data.get("subscription_plan") or "free").lower()
    is_verified = bool(data.get("is_email_verified", True))
    req_trading_name = (data.get("trading_profile_name") or "").strip()

    updates: Dict[str, Any] = {
        "is_email_verified": is_verified,
        "subscription_plan": plan_code,
        "updated_at": now_iso,
    }
    if req_trading_name:
        updates["trading_profile_name"] = _resolve_unique_trading_name(req_trading_name, created["username"], uid)

    db_manager.collection("users").update_one({"user_id": uid}, {"$set": updates})

    cap = float(data.get("virtual_capital") or 100000.0)
    db_manager.collection("paper_accounts").update_many(
        {"user_id": uid, "is_default": True},
        {"$set": {"virtual_capital": cap, "available_balance": cap}},
    )
    if plan_code != "free":
        db_manager.collection("subscriptions").update_many(
            {"user_id": uid, "status": "active"},
            {"$set": {"status": "replaced", "ended_at": now_iso}},
        )
        db_manager.collection("subscriptions").insert_one({
            "subscription_id": f"SUB-{uuid.uuid4().hex[:8].upper()}",
            "user_id": uid,
            "plan_code": plan_code,
            "status": "active",
            "granted_by_admin": actor["user_id"],
            "reason": "Created via Admin Control Centre",
            "started_at": now_iso,
        })

    # Clean up the initial admin-creation synthetic session so user sessions reflect real logins
    db_manager.collection("sessions").delete_many({"user_id": uid})

    user_doc = db_manager.collection("users").find_one({"user_id": uid}, {"_id": 0, "password_hash": 0})
    ensure_paper_and_broker_user(user_doc)
    record_audit_log(
        actor["user_id"],
        actor_role,
        "ADMIN_USER_CREATE",
        f"users/{uid}",
        ip,
        {"email": user_doc.get("email"), "role": target_role, "plan": plan_code},
    )
    return {"ok": True, "user": _sanitize_user(user_doc)}


def admin_update_user(actor: Dict[str, Any], target_user_id: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    """Updates user details, trading profile, role, status, plan, or password."""
    col = db_manager.collection("users")
    target = col.find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)

    actor_role = (actor.get("role") or "trader").lower()
    target_current_role = (target.get("role") or "trader").lower()
    _guard_staff_target(actor, target, allow_self=True)
    revoke_sessions = False

    updates: Dict[str, Any] = {}
    if data.get("role") is not None:
        new_role = str(data["role"]).lower()
        if new_role != target_current_role:
            _check_assignable_role(actor, new_role)
            if actor["user_id"] == target_user_id and actor_role == "super_admin" and new_role != "super_admin":
                raise AdminServiceError("Super Admin cannot demote their own active account", 400)
            if target_current_role == "super_admin" and _would_remove_last_super_admin(target):
                raise AdminServiceError("Cannot demote the last active Super Admin", 400)
            updates["role"] = new_role
            revoke_sessions = True

    if data.get("account_status") is not None:
        new_status = str(data["account_status"]).lower()
        if actor["user_id"] == target_user_id and new_status != "active":
            raise AdminServiceError("Administrators cannot suspend or ban their own account", 400)
        if new_status != "active" and _would_remove_last_super_admin(target):
            raise AdminServiceError("Cannot suspend the last active Super Admin", 400)
        updates["account_status"] = new_status
        if new_status in ("pending", "suspended", "banned"):
            db_manager.collection("sessions").update_many(
                {"user_id": target_user_id},
                {"$set": {"is_revoked": True, "revoked_at": _now_iso()}},
            )

    if data.get("full_name"):
        updates["full_name"] = str(data["full_name"]).strip()
        updates["name"] = updates["full_name"]

    if data.get("username"):
        uname = str(data["username"]).strip().lower()
        clash = col.find_one({"username": uname})
        if clash and clash.get("user_id") != target_user_id:
            raise AdminServiceError("Username is already taken", 409)
        updates["username"] = uname

    if data.get("trading_profile_name"):
        updates["trading_profile_name"] = _resolve_unique_trading_name(
            str(data["trading_profile_name"]).strip(),
            updates.get("username", target.get("username", "trader")),
            target_user_id,
        )

    if data.get("mobile_number") is not None:
        updates["mobile_number"] = data["mobile_number"]

    if data.get("is_email_verified") is not None:
        updates["is_email_verified"] = bool(data["is_email_verified"])

    if data.get("new_password"):
        updates["password_hash"] = hash_password(str(data["new_password"]))
        revoke_sessions = True  # a password reset signs the user out everywhere

    if data.get("subscription_plan") is not None:
        new_plan = str(data["subscription_plan"]).lower()
        if new_plan != target.get("subscription_plan"):
            now_iso = _now_iso()
            updates["subscription_plan"] = new_plan
            db_manager.collection("subscriptions").update_many(
                {"user_id": target_user_id, "status": "active"},
                {"$set": {"status": "replaced", "ended_at": now_iso}},
            )
            db_manager.collection("subscriptions").insert_one({
                "subscription_id": f"SUB-{uuid.uuid4().hex[:8].upper()}",
                "user_id": target_user_id,
                "plan_code": new_plan,
                "status": "active",
                "granted_by_admin": actor["user_id"],
                "reason": "Updated via Admin Edit Modal",
                "started_at": now_iso,
            })

    if updates:
        updates["updated_at"] = _now_iso()
        col.update_one({"user_id": target_user_id}, {"$set": updates})
    if revoke_sessions and actor["user_id"] != target_user_id:
        db_manager.collection("sessions").update_many({"user_id": target_user_id}, {"$set": {"is_revoked": True, "revoked_at": _now_iso()}})
        auth_service.invalidate_user_token_cache(target_user_id)

    if data.get("virtual_capital") is not None:
        new_cap = float(data["virtual_capital"])
        pa_col = db_manager.collection("paper_accounts")
        default_pa = pa_col.find_one({"user_id": target_user_id, "is_default": True}) or pa_col.find_one({"user_id": target_user_id})
        if default_pa:
            old_cap = float(default_pa.get("virtual_capital") or 100000.0)
            old_bal = float(default_pa.get("available_balance") or old_cap)
            delta = new_cap - old_cap
            new_bal = max(0.0, round(old_bal + delta, 2))
            pa_col.update_one(
                {"account_id": default_pa["account_id"]},
                {"$set": {"virtual_capital": new_cap, "available_balance": new_bal, "updated_at": _now_iso()}},
            )

    updated_doc = col.find_one({"user_id": target_user_id}, {"_id": 0, "password_hash": 0})
    ensure_paper_and_broker_user(updated_doc)
    record_audit_log(
        actor["user_id"],
        actor_role,
        "ADMIN_USER_UPDATE",
        f"users/{target_user_id}",
        ip,
        {"fields": sorted([k for k in updates.keys() if k != "password_hash"] + (["virtual_capital"] if data.get("virtual_capital") is not None else []))},
    )
    return {"ok": True, "user": _sanitize_user(updated_doc)}


def admin_delete_user(actor: Dict[str, Any], target_user_id: str, ip: str = "unknown") -> Dict[str, Any]:
    """Deletes a user account and cleans up sessions/data safely."""
    if actor["user_id"] == target_user_id:
        raise AdminServiceError("Administrators cannot delete their own account", 400)

    col = db_manager.collection("users")
    target = col.find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)

    actor_role = (actor.get("role") or "trader").lower()
    if (target.get("role") or "").lower() in ("super_admin", "admin") and actor_role != "super_admin":
        raise AdminServiceError("Only Super Admin can delete Admin or Super Admin accounts", 403)

    if (target.get("role") or "").lower() == "super_admin":
        active_supers = col.count_documents({"role": "super_admin", "account_status": {"$ne": "deleted"}})
        if active_supers <= 1:
            raise AdminServiceError("Cannot delete the last remaining Super Admin account", 400)

    for coll_name in (
        "sessions",
        "preferences",
        "watchlists",
        "saved_signals",
        "notifications",
        "paper_accounts",
        "paper_orders",
        "paper_positions",
        "paper_trades",
        "subscriptions",
        "support_tickets",
        "trading_journals",
        "academy_progress",
    ):
        db_manager.collection(coll_name).delete_many({"user_id": target_user_id})
    col.delete_one({"user_id": target_user_id})
    from backend.services.auth_service import invalidate_user_token_cache
    invalidate_user_token_cache(target_user_id)

    record_audit_log(
        actor["user_id"],
        actor_role,
        "ADMIN_USER_DELETE",
        f"users/{target_user_id}",
        ip,
        {"deleted_email": target.get("email"), "deleted_role": target.get("role")},
    )
    return {"ok": True, "deleted_user_id": target_user_id, "message": f"User {target.get('email')} deleted."}


def list_active_sessions() -> Dict[str, Any]:
    """Returns all currently logged-in users & active non-revoked JWT sessions."""
    sessions = list(
        db_manager.collection("sessions")
        .find({"is_revoked": False}, {"_id": 0, "refresh_token_hash": 0, "refresh_jti": 0})
        .sort("last_used_at", -1)
    )
    users_col = db_manager.collection("users")
    all_users = {u.get("user_id"): _sanitize_user(u) for u in users_col.find({}, {"_id": 0, "password_hash": 0})}

    enriched = []
    unique_online_users: Dict[str, Dict[str, Any]] = {}
    for s in sessions:
        uid = s.get("user_id", "")
        u = all_users.get(uid, {})
        row = {
            "session_id": s.get("session_id"),
            "user_id": uid,
            "email": u.get("email", "—"),
            "full_name": u.get("full_name", "Unknown User"),
            "username": u.get("username", ""),
            "trading_profile_name": u.get("trading_profile_name", ""),
            "role": u.get("role", "trader"),
            "subscription_plan": u.get("subscription_plan", "free"),
            "ip_address": s.get("ip_address", "unknown"),
            "user_agent": s.get("user_agent", "unknown"),
            "created_at": s.get("created_at"),
            "last_used_at": s.get("last_used_at"),
        }
        enriched.append(row)
        if uid and uid not in unique_online_users:
            unique_online_users[uid] = row

    return {
        "ok": True,
        "active_sessions_count": len(enriched),
        "logged_in_users_count": len(unique_online_users),
        "logged_in_users": list(unique_online_users.values()),
        "sessions": enriched,
    }


def revoke_session_by_id(actor: Dict[str, Any], session_id: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("sessions")
    target = col.find_one({"session_id": session_id, "is_revoked": False})
    if not target:
        raise AdminServiceError("Active session not found", 404)

    col.update_one(
        {"session_id": session_id},
        {"$set": {"is_revoked": True, "revoked_at": _now_iso(), "revoked_by": actor["user_id"]}},
    )
    from backend.services.auth_service import _invalidate_token_cache
    _invalidate_token_cache(session_id=session_id)
    record_audit_log(
        actor["user_id"],
        actor.get("role", "admin"),
        "ADMIN_SESSION_REVOKE",
        f"sessions/{session_id}",
        ip,
        {"target_user_id": target.get("user_id")},
    )
    return {"ok": True, "revoked_session_id": session_id}


def revoke_all_user_sessions(actor: Dict[str, Any], target_user_id: str, ip: str = "unknown") -> Dict[str, Any]:
    target = db_manager.collection("users").find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)
    if (target.get("role") or "").lower() == "super_admin" and (actor.get("role") or "").lower() != "super_admin":
        raise AdminServiceError("Only Super Admin can force-logout a Super Admin", 403)
    res = db_manager.collection("sessions").update_many(
        {"user_id": target_user_id, "is_revoked": False},
        {"$set": {"is_revoked": True, "revoked_at": _now_iso(), "revoked_by": actor["user_id"]}},
    )
    from backend.services.auth_service import invalidate_user_token_cache
    invalidate_user_token_cache(target_user_id)
    record_audit_log(
        actor["user_id"],
        actor.get("role", "admin"),
        "ADMIN_USER_SESSIONS_REVOKE_ALL",
        f"users/{target_user_id}/sessions",
        ip,
        {"revoked_count": res.modified_count},
    )
    return {"ok": True, "user_id": target_user_id, "revoked_count": res.modified_count}


def admin_reset_mfa(actor: Dict[str, Any], target_user_id: str, reason: str, ip: str = "unknown") -> Dict[str, Any]:
    """Turn off 2FA for a user who lost their device. Sensitive: needs a written reason, signs the user out
    everywhere, notifies them by email and is written to the audit log."""
    reason = (reason or "").strip()
    if len(reason) < 8:
        raise AdminServiceError("Write a reason (at least 8 characters) describing how the user's identity was verified.", 400)
    if actor.get("user_id") == target_user_id:
        raise AdminServiceError("Use your own profile to turn off your two-step verification.", 400)
    users = db_manager.collection("users")
    target = users.find_one({"user_id": target_user_id})
    if not target:
        raise AdminServiceError("Target user not found", 404)
    if (target.get("role") or "").lower() == "super_admin" and (actor.get("role") or "").lower() != "super_admin":
        raise AdminServiceError("Only Super Admin can reset a Super Admin's two-step verification", 403)
    if not target.get("mfa_enabled"):
        raise AdminServiceError("This user has not turned on two-step verification.", 400)
    users.update_one(
        {"user_id": target_user_id},
        {"$set": {"mfa_enabled": False, "mfa_reset_at": _now_iso(), "mfa_reset_by": actor["user_id"]},
         "$unset": {"mfa_secret": "", "mfa_pending_secret": "", "mfa_recovery_hashes": "", "mfa_last_step": ""}},
    )
    revoked = db_manager.collection("sessions").update_many(
        {"user_id": target_user_id, "is_revoked": False},
        {"$set": {"is_revoked": True, "revoked_at": _now_iso(), "revoked_by": actor["user_id"]}},
    )
    auth_service.invalidate_user_token_cache(target_user_id)
    record_audit_log(
        actor["user_id"], actor.get("role", "admin"), "ADMIN_MFA_RESET", f"users/{target_user_id}", ip,
        {"reason": reason[:300], "sessions_revoked": revoked.modified_count},
    )
    try:
        from backend.services import email_service
        email_service.send_mfa_reset_notice(target.get("email"))
    except Exception:
        pass
    return {"ok": True, "user_id": target_user_id, "sessions_revoked": revoked.modified_count}


def admin_update_paper_account(actor: Dict[str, Any], account_id: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("paper_accounts")
    pa = col.find_one({"account_id": account_id})
    if not pa:
        raise AdminServiceError("Paper account not found", 404)

    updates: Dict[str, Any] = {"updated_at": _now_iso()}
    if data.get("name"):
        updates["name"] = str(data["name"]).strip()
    if data.get("virtual_capital") is not None:
        updates["virtual_capital"] = float(data["virtual_capital"])
        if data.get("available_balance") is None:
            updates["available_balance"] = float(data["virtual_capital"])
    if data.get("available_balance") is not None:
        updates["available_balance"] = float(data["available_balance"])

    if data.get("reset_positions"):
        db_manager.collection("paper_positions").delete_many({"account_id": account_id})
        if data.get("virtual_capital") is None and data.get("available_balance") is None:
            updates["available_balance"] = float(pa.get("virtual_capital") or 100000.0)

    col.update_one({"account_id": account_id}, {"$set": updates})
    record_audit_log(
        actor["user_id"],
        actor.get("role", "admin"),
        "ADMIN_PAPER_ACCOUNT_UPDATE",
        f"paper_accounts/{account_id}",
        ip,
        {"fields": sorted(list(updates.keys())), "reset_positions": bool(data.get("reset_positions"))},
    )
    return {"ok": True, "paper_account": col.find_one({"account_id": account_id}, {"_id": 0})}


# -------------------------------------------------------------------------
# ADMIN SUPPORT TICKETS EXTRA CRUD (CREATE / UPDATE / DELETE)
# -------------------------------------------------------------------------
def admin_create_ticket(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    now_iso = _now_iso()
    target_uid = (data.get("user_id") or "").strip() or actor["user_id"]
    target_email = (data.get("user_email") or "").strip().lower()
    if target_email and not data.get("user_id"):
        u = db_manager.collection("users").find_one({"email": target_email})
        if u:
            target_uid = u["user_id"]
    elif not target_email:
        u = db_manager.collection("users").find_one({"user_id": target_uid})
        target_email = (u or {}).get("email") or actor.get("email", "")

    ticket = {
        "ticket_id": f"TKT-{uuid.uuid4().hex[:8].upper()}",
        "user_id": target_uid,
        "user_email": target_email,
        "subject": str(data["subject"]).strip(),
        "priority": str(data.get("priority") or "medium").lower(),
        "category": str(data.get("category") or "other").lower(),
        "status": str(data.get("status") or "open").lower(),
        "messages": [
            {
                "sender_id": actor["user_id"],
                "sender_role": actor.get("role", "admin"),
                "body": str(data["message"]).strip(),
                "sent_at": now_iso,
            }
        ],
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    db_manager.collection("support_tickets").insert_one(ticket)
    ticket.pop("_id", None)
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_TICKET_CREATE", f"support_tickets/{ticket['ticket_id']}", ip, {"subject": ticket["subject"]})
    return {"ok": True, "ticket": ticket}


def admin_update_ticket(actor: Dict[str, Any], ticket_id: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("support_tickets")
    ticket = col.find_one({"ticket_id": ticket_id})
    if not ticket:
        raise AdminServiceError("Support ticket not found", 404)
    updates: Dict[str, Any] = {"updated_at": _now_iso()}
    for k in ("status", "priority", "subject"):
        if data.get(k) is not None:
            updates[k] = str(data[k]).strip().lower() if k in ("status", "priority") else str(data[k]).strip()
    col.update_one({"ticket_id": ticket_id}, {"$set": updates})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_TICKET_UPDATE", f"support_tickets/{ticket_id}", ip, updates)
    return {"ok": True, "ticket": col.find_one({"ticket_id": ticket_id}, {"_id": 0})}


def admin_delete_ticket(actor: Dict[str, Any], ticket_id: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("support_tickets")
    if not col.find_one({"ticket_id": ticket_id}):
        raise AdminServiceError("Support ticket not found", 404)
    col.delete_one({"ticket_id": ticket_id})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_TICKET_DELETE", f"support_tickets/{ticket_id}", ip, {})
    return {"ok": True, "deleted_ticket_id": ticket_id}


# -------------------------------------------------------------------------
# CURATED TRADING SIGNALS FULL CRUD (/api/v2/admin/signals)
# -------------------------------------------------------------------------
def list_admin_signals(status_filter: str = "", symbol_filter: str = "") -> List[Dict[str, Any]]:
    filt: Dict[str, Any] = {}
    if status_filter.strip():
        filt["status"] = status_filter.strip().upper()
    if symbol_filter.strip():
        filt["symbol"] = {"$regex": symbol_filter.strip().upper(), "$options": "i"}
    return list(db_manager.collection("signals").find(filt, {"_id": 0}).sort("created_at", -1))


def create_admin_signal(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    now_iso = _now_iso()
    sig_id = f"SIG-{uuid.uuid4().hex[:8].upper()}"
    doc = {
        "signal_id": sig_id,
        "symbol": str(data["symbol"]).strip().upper(),
        "side": str(data.get("side") or "BUY").upper(),
        "timeframe": str(data.get("timeframe") or "15m"),
        "entry_price": round(float(data["entry_price"]), 2),
        "stop_loss": round(float(data["stop_loss"]), 2),
        "target_1": round(float(data["target_1"]), 2),
        "target_2": round(float(data["target_2"]), 2) if data.get("target_2") is not None else None,
        "strategy": str(data.get("strategy") or "15m Fib Golden Zone").strip(),
        "confidence": int(data.get("confidence", 80)),
        "status": str(data.get("status") or "ACTIVE").upper(),
        "notes": str(data.get("notes") or "").strip(),
        "created_by": actor["user_id"],
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    db_manager.collection("signals").insert_one(doc)
    doc.pop("_id", None)
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_SIGNAL_CREATE", f"signals/{sig_id}", ip, {"symbol": doc["symbol"], "side": doc["side"]})
    return {"ok": True, "signal": doc}


def update_admin_signal(actor: Dict[str, Any], signal_id: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("signals")
    existing = col.find_one({"signal_id": signal_id})
    if not existing:
        raise AdminServiceError("Signal not found", 404)
    updates: Dict[str, Any] = {"updated_at": _now_iso(), "updated_by": actor["user_id"]}
    for k in ("symbol", "side", "status"):
        if data.get(k) is not None:
            updates[k] = str(data[k]).strip().upper()
    for k in ("timeframe", "strategy", "notes"):
        if data.get(k) is not None:
            updates[k] = str(data[k]).strip()
    for k in ("entry_price", "stop_loss", "target_1", "target_2"):
        if data.get(k) is not None:
            updates[k] = round(float(data[k]), 2)
    if data.get("confidence") is not None:
        updates["confidence"] = int(data["confidence"])
    col.update_one({"signal_id": signal_id}, {"$set": updates})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_SIGNAL_UPDATE", f"signals/{signal_id}", ip, {"fields": sorted(list(updates.keys()))})
    return {"ok": True, "signal": col.find_one({"signal_id": signal_id}, {"_id": 0})}


def delete_admin_signal(actor: Dict[str, Any], signal_id: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("signals")
    if not col.find_one({"signal_id": signal_id}):
        raise AdminServiceError("Signal not found", 404)
    col.delete_one({"signal_id": signal_id})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_SIGNAL_DELETE", f"signals/{signal_id}", ip, {})
    return {"ok": True, "deleted_signal_id": signal_id}


# -------------------------------------------------------------------------
# SUBSCRIPTION PLANS FULL CRUD & PAYMENTS (/api/v2/admin/plans, /payments)
# -------------------------------------------------------------------------
def list_admin_plans() -> List[Dict[str, Any]]:
    return list(db_manager.collection("plans").find({}, {"_id": 0}))


def create_admin_plan(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("plans")
    code = str(data["plan_code"]).strip().lower()
    if col.find_one({"plan_code": code}):
        raise AdminServiceError(f"Plan '{code}' already exists", 409)
    now_iso = _now_iso()
    doc = {
        "plan_code": code,
        "name": str(data["name"]).strip(),
        "price_inr": round(float(data.get("price_inr", 0.0)), 2),
        "billing_cycle": str(data.get("billing_cycle") or "monthly").lower(),
        "max_paper_accounts": int(data.get("max_paper_accounts", 5)),
        "features": [str(x).strip() for x in (data.get("features") or []) if str(x).strip()],
        "is_active": bool(data.get("is_active", True)),
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    col.insert_one(doc)
    doc.pop("_id", None)
    record_audit_log(actor["user_id"], actor.get("role", "super_admin"), "ADMIN_PLAN_CREATE", f"plans/{code}", ip, {"price_inr": doc["price_inr"]})
    return {"ok": True, "plan": doc}


def update_admin_plan(actor: Dict[str, Any], plan_code: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("plans")
    code = plan_code.strip().lower()
    if not col.find_one({"plan_code": code}):
        raise AdminServiceError(f"Plan '{code}' not found", 404)
    updates: Dict[str, Any] = {"updated_at": _now_iso()}
    if data.get("name") is not None:
        updates["name"] = str(data["name"]).strip()
    if data.get("price_inr") is not None:
        updates["price_inr"] = round(float(data["price_inr"]), 2)
    if data.get("billing_cycle") is not None:
        updates["billing_cycle"] = str(data["billing_cycle"]).lower()
    if data.get("max_paper_accounts") is not None:
        updates["max_paper_accounts"] = int(data["max_paper_accounts"])
    if data.get("features") is not None:
        updates["features"] = [str(x).strip() for x in data["features"] if str(x).strip()]
    if data.get("is_active") is not None:
        updates["is_active"] = bool(data["is_active"])
    col.update_one({"plan_code": code}, {"$set": updates})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_PLAN_UPDATE", f"plans/{code}", ip, {"fields": sorted(list(updates.keys()))})
    return {"ok": True, "plan": col.find_one({"plan_code": code}, {"_id": 0})}


def delete_admin_plan(actor: Dict[str, Any], plan_code: str, ip: str = "unknown") -> Dict[str, Any]:
    code = plan_code.strip().lower()
    if code == "free":
        raise AdminServiceError("Default 'free' plan cannot be deleted", 400)
    col = db_manager.collection("plans")
    if not col.find_one({"plan_code": code}):
        raise AdminServiceError(f"Plan '{code}' not found", 404)
    col.delete_one({"plan_code": code})
    record_audit_log(actor["user_id"], actor.get("role", "super_admin"), "ADMIN_PLAN_DELETE", f"plans/{code}", ip, {})
    return {"ok": True, "deleted_plan_code": code}


def list_admin_payments(status_filter: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    filt: Dict[str, Any] = {}
    if status_filter.strip():
        filt["status"] = status_filter.strip().upper()
    return list(
        db_manager.collection("payments")
        .find(filt, {"_id": 0})
        .sort("created_at", -1)
        .limit(min(limit, 200))
    )


# -------------------------------------------------------------------------
# SYSTEM BROADCAST NOTIFICATIONS CRUD (/api/v2/admin/broadcasts)
# -------------------------------------------------------------------------
def list_admin_broadcasts(limit: int = 40) -> List[Dict[str, Any]]:
    docs = list(
        db_manager.collection("notifications")
        .find({"broadcast_id": {"$ne": None}}, {"_id": 0})
        .sort("created_at", -1)
    )
    seen: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        bid = d.get("broadcast_id")
        if not bid:
            continue
        if bid not in seen:
            seen[bid] = {
                "broadcast_id": bid,
                "title": d.get("title"),
                "message": d.get("message"),
                "category": d.get("category", "announcement"),
                "sent_by": d.get("sent_by", "admin"),
                "target_scope": d.get("target_scope", "all"),
                "recipient_count": 1,
                "created_at": d.get("created_at"),
            }
        else:
            seen[bid]["recipient_count"] += 1
    return list(seen.values())[:limit]


def send_admin_broadcast(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    now_iso = _now_iso()
    bid = f"BRD-{uuid.uuid4().hex[:8].upper()}"
    target_uid = (data.get("target_user_id") or "").strip()
    if target_uid:
        u = db_manager.collection("users").find_one({"user_id": target_uid})
        if not u:
            raise AdminServiceError("Target user not found", 404)
        recipients = [target_uid]
        scope = target_uid
    else:
        users = list(db_manager.collection("users").find({"account_status": {"$ne": "deleted"}}, {"_id": 0, "user_id": 1}))
        recipients = [u["user_id"] for u in users if u.get("user_id")]
        scope = "all"

    notif_col = db_manager.collection("notifications")
    for uid in recipients:
        notif_col.insert_one({
            "notification_id": f"NTF-{uuid.uuid4().hex[:8].upper()}",
            "broadcast_id": bid,
            "user_id": uid,
            "title": str(data["title"]).strip(),
            "message": str(data["message"]).strip(),
            "category": str(data.get("category") or "announcement").lower(),
            "target_scope": scope,
            "sent_by": actor["user_id"],
            "is_read": False,
            "created_at": now_iso,
        })

    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_BROADCAST_SEND", f"broadcasts/{bid}", ip, {"recipients": len(recipients), "scope": scope})
    return {
        "ok": True,
        "broadcast": {
            "broadcast_id": bid,
            "title": str(data["title"]).strip(),
            "message": str(data["message"]).strip(),
            "category": str(data.get("category") or "announcement").lower(),
            "target_scope": scope,
            "recipient_count": len(recipients),
            "created_at": now_iso,
        },
    }


def delete_admin_broadcast(actor: Dict[str, Any], broadcast_id: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("notifications")
    res = col.delete_many({"broadcast_id": broadcast_id})
    if res.deleted_count == 0:
        raise AdminServiceError("Broadcast not found", 404)
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_BROADCAST_DELETE", f"broadcasts/{broadcast_id}", ip, {"deleted": res.deleted_count})
    return {"ok": True, "deleted_broadcast_id": broadcast_id, "deleted_notifications": res.deleted_count}


def get_rbac_matrix() -> Dict[str, List[str]]:
    from backend import security
    from backend.services import role_service
    return {role: sorted(security.get_role_permissions(role)) for role in role_service.known_roles()}



# -------------------------------------------------------------------------
# BULK ACTIONS AND CSV EXPORT
# -------------------------------------------------------------------------
BULK_ACTIONS = {
    "suspend": "users:suspend",
    "activate": "users:suspend",
    "set_role": "roles:assign",
    "set_plan": "users:write",
    "delete": "users:delete",
}
BULK_MAX = 200


def bulk_permission(action: str) -> str:
    perm = BULK_ACTIONS.get(action)
    if not perm:
        raise AdminServiceError(f"Unknown bulk action '{action}'", 400)
    return perm


def bulk_user_action(actor: Dict[str, Any], user_ids: List[str], action: str, value: str = "", reason: str = "", ip: str = "unknown") -> Dict[str, Any]:
    """Runs one action over many users through the same single-user functions, so every guard still applies.
    A user that fails a guard is reported and skipped; the rest still go through."""
    bulk_permission(action)
    ids = []
    for uid in user_ids or []:
        uid = str(uid).strip()
        if uid and uid not in ids:
            ids.append(uid)
    if not ids:
        raise AdminServiceError("Select at least one user", 400)
    if len(ids) > BULK_MAX:
        raise AdminServiceError(f"At most {BULK_MAX} users per bulk action", 400)
    if action == "suspend" and len(reason.strip()) < 5:
        raise AdminServiceError("Give a reason of at least 5 characters", 400)
    if action in ("set_role", "set_plan") and not value:
        raise AdminServiceError("A value (role or plan code) is required", 400)

    results = []
    for uid in ids:
        try:
            if action == "suspend":
                update_user_status(actor, uid, "suspended", reason.strip(), ip)
            elif action == "activate":
                update_user_status(actor, uid, "active", reason.strip() or "Bulk reactivation", ip)
            elif action == "set_role":
                update_user_role(actor, uid, value, ip)
            elif action == "set_plan":
                admin_update_subscription(actor, uid, value, reason.strip() or "Bulk plan change", ip)
            elif action == "delete":
                admin_delete_user(actor, uid, ip)
            results.append({"user_id": uid, "ok": True})
        except AdminServiceError as exc:
            results.append({"user_id": uid, "ok": False, "error": exc.message})
        except Exception as exc:  # a role_service / unexpected failure must not abort the batch
            results.append({"user_id": uid, "ok": False, "error": str(exc)})
    done = sum(1 for r in results if r["ok"])
    record_audit_log(actor["user_id"], actor.get("role", "admin"), f"ADMIN_BULK_{action.upper()}", "users/bulk", ip,
                     {"requested": len(ids), "succeeded": done, "value": value, "reason": reason.strip()[:200]})
    return {"ok": True, "action": action, "requested": len(ids), "succeeded": done, "failed": len(ids) - done, "results": results}


_CSV_COLUMNS = ["user_id", "full_name", "email", "username", "role", "account_status", "subscription_plan", "registered_at", "last_login_at", "mobile_number"]


def _csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text  # stops a spreadsheet from running a cell as a formula
    return '"' + text.replace('"', '""') + '"'


def export_users_csv(search: str = "", role: str = "", status: str = "", sort: str = "registered_at", direction: str = "desc") -> str:
    data = list_users_directory(search=search, role=role, status=status, page=1, page_size=1_000_000, sort=sort, direction=direction)
    lines = [",".join(_CSV_COLUMNS)]
    for u in data["users"]:
        lines.append(",".join(_csv_cell(u.get(c)) for c in _CSV_COLUMNS))
    return "\r\n".join(lines) + "\r\n"
