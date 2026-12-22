"""
Trading controls for the admin console.

- AI limits and the kill switch (the engine reads these before every automatic entry)
- A maker-checker queue: an Admin proposes a risky change, a Super Admin approves it
- Market holidays (the market-open check reads these)
- Leaderboard moderation (hide or disqualify a user)
"""

import time
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from backend.database import db_manager
from backend.services.auth_service import record_audit_log


class ControlError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# AI limits and kill switch
# ---------------------------------------------------------------------------
LIMIT_DEFAULTS: Dict[str, Any] = {"kill_switch": False, "kill_reason": "", "min_score": 75, "max_exposure_pct": 30.0, "max_positions": 5}
LIMIT_RANGES = {"min_score": (50, 100), "max_exposure_pct": (5.0, 100.0), "max_positions": (1, 20)}
_limits_cache: Dict[str, Any] = {"at": 0.0, "data": dict(LIMIT_DEFAULTS)}


def _limits_doc() -> Dict[str, Any]:
    doc = db_manager.collection("ai_global_limits").find_one({"key": "global"}) or {}
    out = dict(LIMIT_DEFAULTS)
    for k in LIMIT_DEFAULTS:
        if k in doc:
            out[k] = doc[k]
    return out


def get_ai_limits(fresh: bool = False) -> Dict[str, Any]:
    """Cached for 10 seconds so the engine can call it on every tick."""
    now = time.time()
    if fresh or now - _limits_cache["at"] > 10.0:
        try:
            _limits_cache["data"] = _limits_doc()
        except Exception:
            pass
        _limits_cache["at"] = now
    return dict(_limits_cache["data"])


def _clean_limits(change: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, (lo, hi) in LIMIT_RANGES.items():
        if key in change and change[key] is not None:
            try:
                val = float(change[key])
            except (TypeError, ValueError):
                raise ControlError(f"{key} must be a number")
            if not lo <= val <= hi:
                raise ControlError(f"{key} must be between {lo} and {hi}")
            out[key] = int(val) if key != "max_exposure_pct" else round(val, 1)
    if not out:
        raise ControlError("Nothing to change")
    return out


def _save_limits(changes: Dict[str, Any], actor: Dict[str, Any]) -> None:
    col = db_manager.collection("ai_global_limits")
    doc = {**changes, "key": "global", "updated_by": actor["user_id"], "updated_at": _now_iso()}
    if col.find_one({"key": "global"}):
        col.update_one({"key": "global"}, {"$set": doc})
    else:
        col.insert_one({**LIMIT_DEFAULTS, **doc})
    get_ai_limits(fresh=True)


def update_ai_limits(actor: Dict[str, Any], change: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    """Super Admin applies at once. An Admin's change waits in the approval queue."""
    clean = _clean_limits(change)
    if actor.get("role") == "super_admin":
        _save_limits(clean, actor)
        record_audit_log(actor["user_id"], actor["role"], "AI_LIMITS_UPDATE", "ai_global_limits/global", ip, {"change": clean})
        return {"ok": True, "applied": True, "limits": get_ai_limits(fresh=True)}
    appr = create_approval(actor, "ai_limits", clean, f"AI limits: {clean}", ip)
    return {"ok": True, "applied": False, "approval": appr, "message": "Sent for Super Admin approval"}


def set_kill_switch(actor: Dict[str, Any], on: bool, reason: str, ip: str = "unknown") -> Dict[str, Any]:
    reason = (reason or "").strip()
    if on and len(reason) < 3:
        raise ControlError("A reason is required to turn the kill switch on")
    _save_limits({"kill_switch": bool(on), "kill_reason": reason if on else ""}, actor)
    record_audit_log(actor["user_id"], actor["role"], "AI_KILL_SWITCH_ON" if on else "AI_KILL_SWITCH_OFF", "ai_global_limits/global", ip, {"reason": reason})
    return {"ok": True, "limits": get_ai_limits(fresh=True)}


# ---------------------------------------------------------------------------
# Maker-checker approvals
# ---------------------------------------------------------------------------
def create_approval(actor: Dict[str, Any], module: str, change: Dict[str, Any], summary: str, ip: str = "unknown") -> Dict[str, Any]:
    doc = {
        "approval_id": "APR-" + uuid.uuid4().hex[:8].upper(), "module": module, "change": change, "summary": summary[:300],
        "status": "pending", "requested_by": actor["user_id"], "requested_by_email": actor.get("email", ""),
        "requested_at": _now_iso(), "reviewed_by": None, "reviewed_at": None, "review_note": "",
    }
    db_manager.collection("admin_approvals").insert_one(dict(doc))
    record_audit_log(actor["user_id"], actor.get("role", ""), "APPROVAL_REQUESTED", f"admin_approvals/{doc['approval_id']}", ip, {"module": module})
    return doc


def list_approvals(status: str = "") -> List[Dict[str, Any]]:
    filt = {"status": status} if status else {}
    rows = list(db_manager.collection("admin_approvals").find(filt, {"_id": 0}))
    rows.sort(key=lambda r: r.get("requested_at", ""), reverse=True)
    rows = rows[:200]
    try:
        now = get_ai_limits(fresh=True)
    except Exception:
        now = {}
    for r in rows:
        if r.get("module") == "ai_limits" and r.get("status") == "pending":
            r["current"] = {k: now.get(k) for k in (r.get("change") or {})}
    return rows


# ---------------------------------------------------------------------------
# Dangerous admin actions: an Admin asks, a Super Admin approves and the action runs as the approver
# ---------------------------------------------------------------------------
ACTION_MODULES = {"user_delete", "users_bulk_delete", "plan_price"}


def requires_approval(actor: Dict[str, Any]) -> bool:
    return (actor.get("role") or "") != "super_admin"


def _execute_action(row: Dict[str, Any], actor: Dict[str, Any], ip: str) -> None:
    from backend.services import admin_service as adm
    change = row.get("change") or {}
    try:
        if row["module"] == "user_delete":
            adm.admin_delete_user(actor, str(change.get("user_id") or ""), ip)
        elif row["module"] == "users_bulk_delete":
            adm.bulk_user_action(actor, list(change.get("user_ids") or []), "delete", "", f"Approved request {row.get('approval_id')}", ip)
        elif row["module"] == "plan_price":
            adm.update_admin_plan(actor, str(change.get("plan_code") or ""), {"price_inr": change.get("price_inr")}, ip)
    except adm.AdminServiceError as exc:
        raise ControlError(exc.message, exc.status_code)


def review_approval(actor: Dict[str, Any], approval_id: str, approve: bool, note: str = "", ip: str = "unknown") -> Dict[str, Any]:
    if actor.get("role") != "super_admin":
        raise ControlError("Only a Super Admin can approve or reject changes", 403)
    col = db_manager.collection("admin_approvals")
    row = col.find_one({"approval_id": approval_id})
    if not row:
        raise ControlError("Approval not found", 404)
    if row.get("status") != "pending":
        raise ControlError("This request was already reviewed", 409)
    if approve:
        if row["module"] == "ai_limits":
            _save_limits(_clean_limits(row["change"]), actor)
        elif row["module"] in ACTION_MODULES:
            _execute_action(row, actor, ip)
        else:
            raise ControlError("Unknown change type", 400)
    col.update_one({"approval_id": approval_id}, {"$set": {
        "status": "approved" if approve else "rejected", "reviewed_by": actor["user_id"], "reviewed_at": _now_iso(), "review_note": (note or "")[:300]}})
    record_audit_log(actor["user_id"], actor["role"], "APPROVAL_APPROVED" if approve else "APPROVAL_REJECTED", f"admin_approvals/{approval_id}", ip, {"module": row["module"]})
    return {"ok": True, "approval": col.find_one({"approval_id": approval_id}, {"_id": 0})}


# ---------------------------------------------------------------------------
# Market holidays
# ---------------------------------------------------------------------------
_holiday_cache: Dict[str, Any] = {"at": 0.0, "dates": set()}


def list_holidays() -> List[Dict[str, Any]]:
    rows = list(db_manager.collection("market_holidays").find({}, {"_id": 0}))
    rows.sort(key=lambda r: r.get("date", ""))
    return rows


def add_holiday(actor: Dict[str, Any], day: str, note: str = "", ip: str = "unknown") -> Dict[str, Any]:
    try:
        date.fromisoformat(str(day))
    except ValueError:
        raise ControlError("Date must look like 2027-01-26")
    col = db_manager.collection("market_holidays")
    if col.find_one({"date": day}):
        raise ControlError("That date is already a holiday", 409)
    col.insert_one({"date": day, "note": (note or "").strip()[:100], "created_by": actor["user_id"], "created_at": _now_iso()})
    _holiday_cache["at"] = 0.0
    record_audit_log(actor["user_id"], actor["role"], "MARKET_HOLIDAY_ADD", f"market_holidays/{day}", ip, {"note": note})
    return {"ok": True, "holidays": list_holidays()}


def delete_holiday(actor: Dict[str, Any], day: str, ip: str = "unknown") -> Dict[str, Any]:
    res = db_manager.collection("market_holidays").delete_one({"date": day})
    if not res.deleted_count:
        raise ControlError("Holiday not found", 404)
    _holiday_cache["at"] = 0.0
    record_audit_log(actor["user_id"], actor["role"], "MARKET_HOLIDAY_DELETE", f"market_holidays/{day}", ip)
    return {"ok": True, "holidays": list_holidays()}


def is_market_holiday(day: date) -> bool:
    now = time.time()
    if now - _holiday_cache["at"] > 60.0:
        try:
            _holiday_cache["dates"] = {r.get("date") for r in db_manager.collection("market_holidays").find({}, {"_id": 0})}
        except Exception:
            pass
        _holiday_cache["at"] = now
    return day.isoformat() in _holiday_cache["dates"]


# ---------------------------------------------------------------------------
# Leaderboard moderation
# ---------------------------------------------------------------------------
def hidden_leaderboard_names() -> set:
    try:
        return {r.get("user_name") for r in db_manager.collection("leaderboard_hidden").find({}, {"_id": 0})}
    except Exception:
        return set()


def list_hidden() -> List[Dict[str, Any]]:
    return list(db_manager.collection("leaderboard_hidden").find({}, {"_id": 0}))


def hide_from_leaderboard(actor: Dict[str, Any], user_name: str, reason: str, ip: str = "unknown") -> Dict[str, Any]:
    user_name, reason = (user_name or "").strip(), (reason or "").strip()
    if not user_name:
        raise ControlError("Profile name is required")
    if len(reason) < 3:
        raise ControlError("A reason is required")
    col = db_manager.collection("leaderboard_hidden")
    if not col.find_one({"user_name": user_name}):
        col.insert_one({"user_name": user_name, "reason": reason[:200], "hidden_by": actor["user_id"], "hidden_at": _now_iso()})
    record_audit_log(actor["user_id"], actor["role"], "LEADERBOARD_HIDE", f"leaderboard_hidden/{user_name}", ip, {"reason": reason})
    return {"ok": True, "hidden": list_hidden()}


def unhide_from_leaderboard(actor: Dict[str, Any], user_name: str, ip: str = "unknown") -> Dict[str, Any]:
    res = db_manager.collection("leaderboard_hidden").delete_one({"user_name": user_name})
    if not res.deleted_count:
        raise ControlError("That profile is not hidden", 404)
    record_audit_log(actor["user_id"], actor["role"], "LEADERBOARD_UNHIDE", f"leaderboard_hidden/{user_name}", ip)
    return {"ok": True, "hidden": list_hidden()}
