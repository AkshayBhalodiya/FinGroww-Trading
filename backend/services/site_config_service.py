"""
Site configuration that an admin can change without a deploy: the launch offer, the displayed plan
prices, and a site-wide announcement banner. The public pages read the effective values.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict

from backend.database import db_manager
from backend.services.auth_service import record_audit_log

DOC_KEY = "public"
DEFAULTS: Dict[str, Any] = {
    "launch_offer": {"enabled": True, "label": "Free during launch", "ends_on": ""},
    "prices": {"pro_monthly": 1499, "pro_annual": 11999, "elite_monthly": 3999, "elite_annual": 29999},
    "banner": {"enabled": False, "text": "", "link": ""},
}


class SiteConfigError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _stored() -> Dict[str, Any]:
    return db_manager.collection("site_config").find_one({"key": DOC_KEY}, {"_id": 0}) or {}


def get_config() -> Dict[str, Any]:
    stored = _stored()
    out: Dict[str, Any] = {}
    for section, defaults in DEFAULTS.items():
        merged = dict(defaults)
        merged.update(stored.get(section) or {})
        out[section] = merged
    out["updated_at"] = stored.get("updated_at")
    return out


def _offer_active(offer: Dict[str, Any], today: date) -> bool:
    if not offer.get("enabled"):
        return False
    ends = str(offer.get("ends_on") or "").strip()
    if not ends:
        return True
    try:
        return today <= date.fromisoformat(ends)
    except ValueError:
        return True


def public_config(today: date = None) -> Dict[str, Any]:
    """What visitors see: with the offer on, every paid plan shows 0."""
    today = today or datetime.now(timezone(timedelta(hours=5, minutes=30))).date()  # India date, so the offer ends at local midnight
    cfg = get_config()
    active = _offer_active(cfg["launch_offer"], today)
    prices = {k: (0 if active else v) for k, v in cfg["prices"].items()}
    banner = cfg["banner"] if cfg["banner"].get("enabled") and str(cfg["banner"].get("text") or "").strip() else {"enabled": False}
    return {"ok": True, "offer_active": active, "offer_label": cfg["launch_offer"].get("label") or "Free during launch",
            "offer_ends_on": cfg["launch_offer"].get("ends_on") or "", "prices": prices, "banner": banner}


def _num(v: Any, name: str) -> int:
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        raise SiteConfigError(f"{name} must be a number", 400)
    if n < 0 or n > 1_000_000:
        raise SiteConfigError(f"{name} must be between 0 and 1,000,000", 400)
    return n


def _safe_link(link: str) -> str:
    link = (link or "").strip()
    if not link:
        return ""
    if link.startswith("/") and not link.startswith("//"):
        return link
    if link.lower().startswith(("https://", "http://")):
        return link
    raise SiteConfigError("Banner link must start with https:// or be a path such as /pricing.html", 400)


def update_config(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    cfg = get_config()
    changed = []
    if isinstance(data.get("launch_offer"), dict):
        o = data["launch_offer"]
        offer = dict(cfg["launch_offer"])
        if "enabled" in o:
            offer["enabled"] = bool(o["enabled"])
        if "label" in o:
            offer["label"] = str(o["label"] or "").strip()[:60] or "Free during launch"
        if "ends_on" in o:
            ends = str(o["ends_on"] or "").strip()
            if ends:
                try:
                    date.fromisoformat(ends)
                except ValueError:
                    raise SiteConfigError("End date must look like 2027-03-31", 400)
            offer["ends_on"] = ends
        cfg["launch_offer"] = offer
        changed.append("launch_offer")
    if isinstance(data.get("prices"), dict):
        prices = dict(cfg["prices"])
        for k, v in data["prices"].items():
            if k not in DEFAULTS["prices"]:
                raise SiteConfigError(f"Unknown price key: {k}", 400)
            prices[k] = _num(v, k)
        cfg["prices"] = prices
        changed.append("prices")
    if isinstance(data.get("banner"), dict):
        b = data["banner"]
        banner = dict(cfg["banner"])
        if "enabled" in b:
            banner["enabled"] = bool(b["enabled"])
        if "text" in b:
            banner["text"] = str(b["text"] or "").strip()[:200]
        if "link" in b:
            banner["link"] = _safe_link(str(b["link"] or ""))
        if banner["enabled"] and not banner["text"]:
            raise SiteConfigError("Add the banner text before turning it on", 400)
        cfg["banner"] = banner
        changed.append("banner")
    if not changed:
        raise SiteConfigError("Nothing to update", 400)
    now = datetime.now(timezone.utc).isoformat()
    db_manager.collection("site_config").update_one(
        {"key": DOC_KEY},
        {"$set": {"key": DOC_KEY, "launch_offer": cfg["launch_offer"], "prices": cfg["prices"], "banner": cfg["banner"],
                  "updated_at": now, "updated_by": actor["user_id"]}},
        upsert=True,
    )
    record_audit_log(actor["user_id"], actor.get("role", "admin"), "ADMIN_SITE_CONFIG_UPDATE", "site_config/public", ip, {"sections": changed})
    return {"ok": True, "config": get_config(), "public": public_config()}
