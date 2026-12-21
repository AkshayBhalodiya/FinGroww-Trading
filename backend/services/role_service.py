"""
FinGroww roles and permissions, managed by a Super Admin.

The static table in backend.security is the seed and the fallback. A role document in the
`roles` collection only overrides it when it was customised here (`customized: true`) or was
created here (`is_custom: true`), so an old seeded copy can never silently revoke a permission
that the code later added.
"""

import re
from typing import Any, Dict, List, Set

from backend import security
from backend.database import db_manager
from backend.security import ROLE_PERMISSIONS
from backend.services.auth_service import record_audit_log

# Every permission the platform checks, with a plain-language meaning for the editor.
PERMISSION_CATALOG: Dict[str, str] = {
    "users:read": "See the user directory, sessions and user detail",
    "users:write": "Create and edit users, paper accounts and subscriptions",
    "users:suspend": "Suspend, ban or reactivate users and end their sessions",
    "users:delete": "Delete user accounts",
    "roles:assign": "Assign roles to users",
    "revenue:read": "See payments and revenue",
    "audit:read": "Read the audit trail",
    "tickets:manage": "Handle support tickets",
    "content:manage": "Manage site content",
    "signals:publish": "Publish and edit trade signals",
    "academy:publish": "Publish Academy lessons",
    "scanner:pro": "Use the pro scanner",
    "paper:trade": "Paper trade",
    "paper:multi_account": "Hold several paper accounts",
    "broker:live_execute": "Connect broker execution",
    "journal:write": "Write trading journal entries",
}
# "admin:*" means everything and is reserved for the Super Admin role.
RESERVED_PERMISSIONS = {"admin:*"}
SYSTEM_ROLES = {"super_admin", "admin", "trader"}
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{2,29}$")


class RoleError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def load_effective_roles() -> Dict[str, Set[str]]:
    """Role -> permissions as the platform should enforce them right now."""
    out: Dict[str, Set[str]] = {}
    for doc in db_manager.collection("roles").find({}, {"_id": 0}):
        key = str(doc.get("role") or "").lower()
        if not key or key == "super_admin":
            continue
        if doc.get("is_custom") or doc.get("customized"):
            out[key] = {p for p in (doc.get("permissions") or []) if p in PERMISSION_CATALOG}
    return out


def install() -> None:
    security.register_role_loader(load_effective_roles)


def role_exists(role: str) -> bool:
    key = (role or "").lower()
    if key in ROLE_PERMISSIONS:
        return True
    return bool(db_manager.collection("roles").find_one({"role": key}))


def known_roles() -> List[str]:
    keys = list(ROLE_PERMISSIONS.keys())
    for doc in db_manager.collection("roles").find({}, {"_id": 0, "role": 1}):
        r = str(doc.get("role") or "").lower()
        if r and r not in keys:
            keys.append(r)
    return keys


def _clean_perms(perms: Any) -> List[str]:
    out: List[str] = []
    for p in perms or []:
        p = str(p).strip()
        if p in RESERVED_PERMISSIONS:
            raise RoleError("admin:* is reserved for the Super Admin role", 400)
        if p not in PERMISSION_CATALOG:
            raise RoleError(f"Unknown permission: {p}", 400)
        if p not in out:
            out.append(p)
    return sorted(out)


def list_roles() -> Dict[str, Any]:
    users = db_manager.collection("users").find({"account_status": {"$ne": "deleted"}}, {"_id": 0, "role": 1})
    counts: Dict[str, int] = {}
    for u in users:
        r = str(u.get("role") or "trader").lower()
        counts[r] = counts.get(r, 0) + 1
    stored = {str(d.get("role")).lower(): d for d in db_manager.collection("roles").find({}, {"_id": 0})}
    roles = []
    for key in known_roles():
        doc = stored.get(key, {})
        perms = sorted(security.get_role_permissions(key)) if key != "trader" or key in stored or key in ROLE_PERMISSIONS else []
        roles.append({
            "role": key,
            "label": doc.get("label") or key.replace("_", " ").title(),
            "description": doc.get("description") or "",
            "permissions": perms,
            "is_system": key in SYSTEM_ROLES or key in ROLE_PERMISSIONS,
            "is_locked": key == "super_admin",
            "is_custom": bool(doc.get("is_custom")),
            "customized": bool(doc.get("customized") or doc.get("is_custom")),
            "user_count": counts.get(key, 0),
        })
    return {"ok": True, "roles": roles, "catalog": PERMISSION_CATALOG}


def _save(actor: Dict[str, Any], key: str, doc: Dict[str, Any], action: str, ip: str, detail: Dict[str, Any]) -> None:
    db_manager.collection("roles").update_one({"role": key}, {"$set": doc}, upsert=True)
    security.invalidate_role_cache()
    record_audit_log(actor["user_id"], actor.get("role", "super_admin"), action, f"roles/{key}", ip, detail)


def create_role(actor: Dict[str, Any], data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    key = str(data.get("role") or "").strip().lower()
    if not _KEY_RE.match(key):
        raise RoleError("Role key must be 3-30 characters: lowercase letters, digits and underscores, starting with a letter", 400)
    if role_exists(key):
        raise RoleError(f"Role '{key}' already exists", 409)
    perms = _clean_perms(data.get("permissions"))
    _save(actor, key, {
        "role": key, "label": str(data.get("label") or key.replace("_", " ").title())[:60],
        "description": str(data.get("description") or "")[:200], "permissions": perms,
        "is_custom": True, "customized": True, "created_at": _now(), "updated_at": _now(),
    }, "ADMIN_ROLE_CREATE", ip, {"permissions": perms})
    return list_roles()


def update_role(actor: Dict[str, Any], role: str, data: Dict[str, Any], ip: str = "unknown") -> Dict[str, Any]:
    key = role.strip().lower()
    if key == "super_admin":
        raise RoleError("The Super Admin role is locked and cannot be edited", 400)
    if not role_exists(key):
        raise RoleError(f"Role '{key}' not found", 404)
    existing = db_manager.collection("roles").find_one({"role": key}) or {}
    update: Dict[str, Any] = {"role": key, "updated_at": _now()}
    detail: Dict[str, Any] = {}
    if data.get("label") is not None:
        update["label"] = str(data["label"])[:60]
    if data.get("description") is not None:
        update["description"] = str(data["description"])[:200]
    if data.get("permissions") is not None:
        perms = _clean_perms(data["permissions"])
        if key == "admin" and "users:read" not in perms:
            raise RoleError("The Admin role must keep users:read, or admins lose the console", 400)
        update["permissions"] = perms
        update["customized"] = True
        before = sorted(security.get_role_permissions(key))
        detail = {"added": sorted(set(perms) - set(before)), "removed": sorted(set(before) - set(perms))}
    elif not existing:
        update["permissions"] = sorted(ROLE_PERMISSIONS.get(key, set()))
    _save(actor, key, update, "ADMIN_ROLE_UPDATE", ip, detail)
    return list_roles()


def delete_role(actor: Dict[str, Any], role: str, ip: str = "unknown") -> Dict[str, Any]:
    key = role.strip().lower()
    if key in SYSTEM_ROLES or key in ROLE_PERMISSIONS:
        raise RoleError("Built-in roles cannot be deleted. Edit their permissions instead.", 400)
    doc = db_manager.collection("roles").find_one({"role": key})
    if not doc:
        raise RoleError(f"Role '{key}' not found", 404)
    holders = db_manager.collection("users").count_documents({"role": key, "account_status": {"$ne": "deleted"}})
    if holders:
        raise RoleError(f"{holders} user(s) still have this role. Move them to another role first.", 409)
    db_manager.collection("roles").delete_one({"role": key})
    security.invalidate_role_cache()
    record_audit_log(actor["user_id"], actor.get("role", "super_admin"), "ADMIN_ROLE_DELETE", f"roles/{key}", ip, {})
    return list_roles()


def reset_role(actor: Dict[str, Any], role: str, ip: str = "unknown") -> Dict[str, Any]:
    """Put a built-in role back to the permissions shipped in code."""
    key = role.strip().lower()
    if key not in ROLE_PERMISSIONS or key == "super_admin":
        raise RoleError("Only editable built-in roles can be reset", 400)
    _save(actor, key, {"role": key, "permissions": sorted(ROLE_PERMISSIONS[key]), "customized": False, "updated_at": _now()},
          "ADMIN_ROLE_RESET", ip, {})
    return list_roles()
