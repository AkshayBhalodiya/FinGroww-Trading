"""
Plan grants with an expiry, coupon codes, and the plan-request inbox.

A grant is how an admin (or an approved request, or a redeemed coupon) puts a user on a plan without
a payment. It can carry an end date; once that passes the user goes back to Free.
"""

import re
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.database import db_manager
from backend.services.auth_service import record_audit_log


class GrantError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ------------------------------------------------------------------------- grants
def _plan(plan_code: str) -> Dict[str, Any]:
    doc = db_manager.collection("plans").find_one({"plan_code": plan_code}, {"_id": 0})
    if not doc:
        raise GrantError(f"Plan '{plan_code}' does not exist", 404)
    if doc.get("is_active") is False:
        raise GrantError(f"Plan '{plan_code}' is switched off", 400)
    return doc


def grant_plan(actor: Dict[str, Any], user_id: str, plan_code: str, days: Optional[int], reason: str,
               source: str = "admin", ip: str = "unknown", audit_action: str = "ADMIN_SUBSCRIPTION_OVERRIDE") -> Dict[str, Any]:
    plan_code = (plan_code or "").strip().lower()
    _plan(plan_code)
    if days is not None and not (1 <= int(days) <= 3650):
        raise GrantError("Days must be between 1 and 3650", 400)
    users = db_manager.collection("users")
    target = users.find_one({"user_id": user_id})
    if not target:
        raise GrantError("Target user not found", 404)

    now = _now()
    expires = _iso(now + timedelta(days=int(days))) if days else None
    upd: Dict[str, Any] = {"subscription_plan": plan_code, "plan_updated_at": _iso(now)}
    unset: Dict[str, Any] = {}
    if expires:
        upd["subscription_expires_at"] = expires
    else:
        unset["subscription_expires_at"] = ""
    role = (target.get("role") or "trader").lower()
    if plan_code != "free" and role == "trader":
        upd["role"] = "pro_trader"
        upd["role_promoted_by_grant"] = True
    ops: Dict[str, Any] = {"$set": upd}
    if unset:
        ops["$unset"] = unset
    users.update_one({"user_id": user_id}, ops)

    subs = db_manager.collection("subscriptions")
    subs.update_many({"user_id": user_id, "status": "active"}, {"$set": {"status": "replaced", "ended_at": _iso(now)}})
    subs.insert_one({
        "subscription_id": f"SUB-{uuid.uuid4().hex[:8].upper()}", "user_id": user_id, "plan_code": plan_code,
        "status": "active", "granted_by_admin": actor.get("user_id"), "source": source, "reason": reason,
        "started_at": _iso(now), "expires_at": expires,
    })
    record_audit_log(actor.get("user_id", "system"), actor.get("role", "admin"), audit_action, f"users/{user_id}", ip,
                     {"plan_code": plan_code, "days": days, "expires_at": expires, "reason": reason, "source": source})
    return {"ok": True, "plan_code": plan_code, "expires_at": expires}


_last_expiry_run = 0.0


def expire_due(force: bool = False) -> int:
    """Moves users whose grant has ended back to Free. Cheap enough to call from busy paths (throttled)."""
    global _last_expiry_run
    if not force and time.monotonic() - _last_expiry_run < 60:
        return 0
    _last_expiry_run = time.monotonic()
    now = _now()
    n = 0
    users = db_manager.collection("users")
    for u in users.find({"subscription_expires_at": {"$exists": True}}, {"_id": 0}):
        ends = _parse(u.get("subscription_expires_at"))
        if not ends or ends > now or (u.get("subscription_plan") or "free") == "free":
            continue
        upd: Dict[str, Any] = {"subscription_plan": "free", "plan_updated_at": _iso(now)}
        if u.get("role_promoted_by_grant") and (u.get("role") or "").lower() == "pro_trader":
            upd["role"] = "trader"
        users.update_one({"user_id": u["user_id"]}, {"$set": upd, "$unset": {"subscription_expires_at": "", "role_promoted_by_grant": ""}})
        db_manager.collection("subscriptions").update_many({"user_id": u["user_id"], "status": "active"},
                                                           {"$set": {"status": "expired", "ended_at": _iso(now)}})
        record_audit_log("system", "system", "SUBSCRIPTION_EXPIRED", f"users/{u['user_id']}", "system", {"was": u.get("subscription_plan")})
        n += 1
    return n


# ------------------------------------------------------------------------- coupons
_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{3,23}$")


def _clean_coupon(data: Dict[str, Any], creating: bool) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if creating:
        code = str(data.get("code") or "").strip().upper()
        if not _CODE_RE.match(code):
            raise GrantError("Code must be 4-24 characters: letters, digits, - or _", 400)
        out["code"] = code
    if "plan_code" in data or creating:
        out["plan_code"] = _plan(str(data.get("plan_code") or "").strip().lower())["plan_code"]
    if "days" in data or creating:
        try:
            d = int(data.get("days"))
        except (TypeError, ValueError):
            raise GrantError("Days must be a number", 400)
        if not 1 <= d <= 3650:
            raise GrantError("Days must be between 1 and 3650", 400)
        out["days"] = d
    if "max_uses" in data or creating:
        m = int(data.get("max_uses") or 0)
        if m < 0 or m > 1_000_000:
            raise GrantError("Max uses must be 0 (unlimited) or a positive number", 400)
        out["max_uses"] = m
    if "valid_until" in data:
        vu = str(data.get("valid_until") or "").strip()
        if vu:
            try:
                date.fromisoformat(vu)
            except ValueError:
                raise GrantError("Valid-until must look like 2027-03-31", 400)
        out["valid_until"] = vu
    if "is_active" in data:
        out["is_active"] = bool(data["is_active"])
    if "note" in data:
        out["note"] = str(data.get("note") or "")[:200]
    return out


def list_coupons() -> List[Dict[str, Any]]:
    return sorted(db_manager.collection("coupons").find({}, {"_id": 0}), key=lambda c: c.get("created_at", ""), reverse=True)


def create_coupon(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    doc = _clean_coupon(data, True)
    if db_manager.collection("coupons").find_one({"code": doc["code"]}):
        raise GrantError(f"Coupon {doc['code']} already exists", 409)
    doc.update({"used_count": 0, "is_active": doc.get("is_active", True), "valid_until": doc.get("valid_until", ""),
                "note": doc.get("note", ""), "created_at": _iso(_now()), "created_by": actor["user_id"]})
    db_manager.collection("coupons").insert_one(dict(doc))
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_COUPON_CREATE", f"coupons/{doc['code']}", ip,
                     {"plan_code": doc["plan_code"], "days": doc["days"], "max_uses": doc["max_uses"]})
    return {"ok": True, "coupon": doc}


def update_coupon(actor: Dict[str, Any], code: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    code = code.strip().upper()
    col = db_manager.collection("coupons")
    if not col.find_one({"code": code}):
        raise GrantError("Coupon not found", 404)
    changes = _clean_coupon(data, False)
    if not changes:
        raise GrantError("Nothing to update", 400)
    col.update_one({"code": code}, {"$set": changes})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_COUPON_UPDATE", f"coupons/{code}", ip, {"fields": sorted(changes)})
    return {"ok": True, "coupon": col.find_one({"code": code}, {"_id": 0})}


def delete_coupon(actor: Dict[str, Any], code: str, ip: str = "unknown") -> Dict[str, Any]:
    code = code.strip().upper()
    if not db_manager.collection("coupons").find_one({"code": code}):
        raise GrantError("Coupon not found", 404)
    db_manager.collection("coupons").delete_one({"code": code})
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_COUPON_DELETE", f"coupons/{code}", ip, {})
    return {"ok": True}


def redeem_coupon(user: Dict[str, Any], code: str, ip: str = "unknown") -> Dict[str, Any]:
    code = str(code or "").strip().upper()
    col = db_manager.collection("coupons")
    c = col.find_one({"code": code})
    # one message for every failure, so the form cannot be used to probe which codes exist
    bad = GrantError("This code is not valid", 400)
    if not c or c.get("is_active") is False:
        raise bad
    vu = str(c.get("valid_until") or "")
    if vu and date.fromisoformat(vu) < _now().date():
        raise bad
    if c.get("max_uses") and int(c.get("used_count", 0)) >= int(c["max_uses"]):
        raise bad
    if db_manager.collection("coupon_redemptions").find_one({"code": code, "user_id": user["user_id"]}):
        raise GrantError("You have already used this code", 400)
    me = db_manager.collection("users").find_one({"user_id": user["user_id"]}) or {}
    if (me.get("subscription_plan") or "free") != "free":
        raise GrantError("You already have a paid plan", 400)
    # claim the use first, so two simultaneous redemptions cannot both pass the limit
    res = col.update_one({"code": code, **({"used_count": {"$lt": int(c["max_uses"])}} if c.get("max_uses") else {})}, {"$inc": {"used_count": 1}})
    if not res.modified_count:
        raise bad
    db_manager.collection("coupon_redemptions").insert_one({"code": code, "user_id": user["user_id"], "redeemed_at": _iso(_now())})
    out = grant_plan({"user_id": user["user_id"], "role": user.get("role", "trader")}, user["user_id"], c["plan_code"], int(c["days"]),
                     f"Coupon {code}", source="coupon", ip=ip, audit_action="COUPON_REDEEMED")
    return {"ok": True, "plan_code": out["plan_code"], "expires_at": out["expires_at"]}


# ------------------------------------------------------------------------- plan requests
def create_request(user: Dict[str, Any], plan_code: str, note: str = "") -> Dict[str, Any]:
    plan_code = (plan_code or "").strip().lower()
    _plan(plan_code)
    col = db_manager.collection("plan_requests")
    if col.find_one({"user_id": user["user_id"], "plan_code": plan_code, "status": "pending"}):
        raise GrantError("You already have a pending request for this plan", 409)
    doc = {"request_id": f"REQ-{uuid.uuid4().hex[:8].upper()}", "user_id": user["user_id"], "email": user.get("email", ""),
           "full_name": user.get("full_name", ""), "plan_code": plan_code, "note": str(note or "")[:300],
           "status": "pending", "created_at": _iso(_now())}
    col.insert_one(dict(doc))
    return {"ok": True, "request": doc}


def my_requests(user_id: str) -> List[Dict[str, Any]]:
    return sorted(db_manager.collection("plan_requests").find({"user_id": user_id}, {"_id": 0}), key=lambda r: r["created_at"], reverse=True)


def list_requests(status: str = "") -> List[Dict[str, Any]]:
    filt = {"status": status} if status else {}
    return sorted(db_manager.collection("plan_requests").find(filt, {"_id": 0}), key=lambda r: r["created_at"], reverse=True)


def review_request(actor: Dict[str, Any], request_id: str, approve: bool, days: Optional[int], note: str, ip: str = "unknown") -> Dict[str, Any]:
    col = db_manager.collection("plan_requests")
    req = col.find_one({"request_id": request_id})
    if not req:
        raise GrantError("Request not found", 404)
    if req.get("status") != "pending":
        raise GrantError("This request was already reviewed", 409)
    if approve:
        grant_plan(actor, req["user_id"], req["plan_code"], days, note or f"Approved request {request_id}", source="request", ip=ip,
                   audit_action="ADMIN_REQUEST_APPROVE")
    else:
        record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_REQUEST_REJECT", f"plan_requests/{request_id}", ip, {"note": note})
    col.update_one({"request_id": request_id}, {"$set": {"status": "approved" if approve else "rejected", "reviewed_by": actor["user_id"],
                                                         "reviewed_at": _iso(_now()), "review_note": str(note or "")[:300], "granted_days": days if approve else None}})
    return {"ok": True, "request": col.find_one({"request_id": request_id}, {"_id": 0})}
