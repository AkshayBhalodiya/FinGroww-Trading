"""One aggregate for the admin Home screen: Control Room (super admin) or My queue (admin)."""
from typing import Any, Dict

from backend.database import db_manager
from backend.services import trading_control_service as tcs

SECURITY_ACTIONS = {
    "ADMIN_USER_DELETE", "ACCOUNT_DELETED", "ADMIN_ROLE_ASSIGN", "ADMIN_ROLE_DELETE", "ADMIN_MFA_RESET",
    "ADMIN_PLAN_DELETE", "AI_KILL_SWITCH_ON", "AI_KILL_SWITCH_OFF", "APPROVAL_APPROVED", "APPROVAL_REJECTED",
}


def _market_feed() -> Dict[str, Any]:
    try:
        import fingroww_market_server as srv
        m = srv.get_nse_market_status() or {}
        return {"status": str(m.get("market_status") or "UNKNOWN"), "as_of": m.get("trade_date")}
    except Exception:
        return {"status": "UNKNOWN", "as_of": None}


def get_home(actor: Dict[str, Any]) -> Dict[str, Any]:
    role = (actor.get("role") or "").lower()
    limits = tcs.get_ai_limits(fresh=True)
    out: Dict[str, Any] = {
        "role": role,
        "kill_switch": {"on": bool(limits.get("kill_switch")), "reason": str(limits.get("kill_reason") or "")},
        "open_tickets": db_manager.collection("support_tickets").count_documents({"status": {"$in": ["open", "investigating"]}}),
        "pending_users": db_manager.collection("users").count_documents({"account_status": "pending"}),
        "suspended_users": db_manager.collection("users").count_documents({"account_status": "suspended"}),
    }
    recent = list(db_manager.collection("audit_logs").find({}, {"_id": 0}))
    recent.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
    out["recent_activity"] = [{"action": r.get("action"), "resource": r.get("resource"), "actor_role": r.get("actor_role"), "timestamp": r.get("timestamp")} for r in recent[:8]]
    if role == "super_admin":
        out["pending_approvals"] = len(tcs.list_approvals("pending"))
        logs = list(db_manager.collection("audit_logs").find({"action": {"$in": sorted(SECURITY_ACTIONS)}}, {"_id": 0}))
        logs.sort(key=lambda r: r.get("timestamp", ""), reverse=True)
        out["security_events"] = [{"action": r.get("action"), "resource": r.get("resource"), "timestamp": r.get("timestamp")} for r in logs[:5]]
        out["market_feed"] = _market_feed()
    else:
        mine = [r for r in tcs.list_approvals() if r.get("requested_by") == actor.get("user_id")][:5]
        out["my_requests"] = [{"approval_id": r["approval_id"], "summary": r.get("summary", ""), "status": r.get("status", "")} for r in mine]
    return out
