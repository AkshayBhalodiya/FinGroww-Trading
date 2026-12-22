"""What each package lets a user do. One place decides; routes and the front-end both ask it.

Tiers: 0 = Free Starter, 1 = Pro Trader Algo, 2 = Elite Master. Admins and Super Admins see everything.
A plan with an end date that has passed counts as Free again.
"""
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Dict, Optional

from flask import jsonify, request

TIER_NAMES = {0: "Free Starter", 1: "Pro Trader Algo", 2: "Elite Master"}
PLAN_TIER = {"free": 0, "pro_algo_swarm": 1, "pro": 1, "enterprise": 2, "elite_master": 2}
STAFF_ROLES = {"admin", "super_admin"}

# feature -> (minimum tier, label shown to the user)
FEATURES: Dict[str, tuple] = {
    "setup_alerts": (1, "15m Golden Zone setup alerts and Stock Radar"),
    "auto_trading": (1, "AI Auto Paper Trading"),
    "options_radar": (1, "Intraday Options Radar"),
    "risk_calculator": (1, "Stop-loss, target and position-size calculator"),
    "telegram_alerts": (1, "Telegram alerts"),
    "backtest": (1, "5-year strategy backtest"),
    "options_greeks_oi": (2, "Options Greeks and Open-Interest view"),
    "broker": (2, "Broker connection"),
    "ai_swarm": (2, "12-agent AI Swarm"),
}
# Paper accounts per package (the admin Plans tab value wins when the plan record has one)
PAPER_ACCOUNT_LIMITS = {0: 1, 1: 10, 2: 25}


def _parse(ts: Optional[str]):
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def user_tier(user: Dict[str, Any]) -> int:
    if str(user.get("role") or "").lower() in STAFF_ROLES:
        return 2
    code = str(user.get("subscription_plan") or "free").lower()
    exp = _parse(user.get("subscription_expires_at"))
    if code != "free" and exp and exp < datetime.now(timezone.utc):
        return 0
    return PLAN_TIER.get(code, 1 if code != "free" else 0)  # a custom paid plan counts as Pro


def paper_account_limit(user: Dict[str, Any]) -> int:
    tier = user_tier(user)
    try:
        from backend.database import db_manager
        doc = db_manager.collection("plans").find_one({"plan_code": str(user.get("subscription_plan") or "free").lower()}, {"_id": 0}) or {}
        if tier > 0 and doc.get("max_paper_accounts"):
            return int(doc["max_paper_accounts"])
    except Exception:
        pass
    return PAPER_ACCOUNT_LIMITS[tier]


def get_entitlements(user: Dict[str, Any]) -> Dict[str, Any]:
    tier = user_tier(user)
    return {
        "tier": tier,
        "plan_name": TIER_NAMES[tier],
        "paper_accounts": paper_account_limit(user),
        "features": {k: {"allowed": tier >= need, "required_plan": TIER_NAMES[need]} for k, (need, _) in FEATURES.items()},
    }


def check(user: Dict[str, Any], feature: str):
    """None when allowed, else a (response, 403) the route can return as is."""
    need, label = FEATURES[feature]
    if user_tier(user) >= need:
        return None
    return jsonify({"ok": False, "error": "plan_required", "feature": feature, "feature_label": label,
                    "required_plan": TIER_NAMES[need],
                    "message": f"{label} is part of {TIER_NAMES[need]}. Update your package to use it."}), 403


def _user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    from backend.services.auth_service import get_user_from_access_token
    return get_user_from_access_token(header.split(" ", 1)[1].strip())


def gate_request(feature: str):
    """For before_request or inline use: None when allowed, else the 401 or 403 response."""
    user = _user_from_request()
    if not user:
        return jsonify({"ok": False, "error": "Sign in to use this feature"}), 401
    return check(user, feature)


def require_feature(feature: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            blocked = gate_request(feature)
            return blocked if blocked is not None else fn(*args, **kwargs)
        return wrapper
    return decorator
