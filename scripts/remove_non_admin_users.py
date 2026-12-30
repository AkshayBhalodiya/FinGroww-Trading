"""Remove every account except Admin and Super Admin, for the switch to invite-only access.

Dry run by default: it lists who is kept and who would be removed. Nothing is deleted without --apply.
  python scripts/remove_non_admin_users.py            # dry run (uses MONGODB_URI / MONGO_URL from env or .env)
  python scripts/remove_non_admin_users.py --apply    # writes a backup file, then deletes

It talks to MongoDB directly on purpose: starting the app's database layer would also re-seed the
default Super Admin and could reset that password to whatever this machine has configured.
"""
import argparse
import os
import sys
from datetime import datetime

KEEP_ROLES = ("admin", "super_admin")
# Same set the admin panel clears when it deletes one user; keyed by user_id.
USER_COLLECTIONS = (
    "sessions", "preferences", "watchlists", "saved_signals", "notifications", "paper_accounts",
    "paper_orders", "paper_positions", "paper_trades", "subscriptions", "support_tickets",
    "trading_journals", "academy_progress",
)
# The paper engine keys its data by trading profile name. A new sign-up with the same name would
# otherwise inherit a removed user's portfolio.
NAME_COLLECTIONS = ("paper_profiles", "paper_sessions", "paper_positions", "paper_trades")


def _plan(db):
    """Returns (kept users, removed users, {(collection, field): filter values})."""
    users = list(db["users"].find({}))
    keep = [u for u in users if (u.get("role") or "").lower() in KEEP_ROLES]
    drop = [u for u in users if (u.get("role") or "").lower() not in KEEP_ROLES]

    def names(rows):
        return {u.get(k) for u in rows for k in ("trading_profile_name", "full_name", "username") if u.get(k)}

    ids = [u["user_id"] for u in drop if u.get("user_id")]
    doomed_names = sorted(names(drop) - names(keep))
    targets = {(c, "user_id"): ids for c in USER_COLLECTIONS}
    targets.update({(c, "user_name"): doomed_names for c in NAME_COLLECTIONS})
    return keep, drop, targets


def run(db, apply, backup_dir):
    keep, drop, targets = _plan(db)
    print("APPLY" if apply else "DRY RUN (nothing deleted)")
    for title, rows in (("KEEP", keep), ("REMOVE", drop)):
        print(f"\n{title} ({len(rows)})")
        for u in rows:
            print(f"  {u.get('role') or '-':<16} {u.get('email')}")

    if not any((u.get("role") or "").lower() == "super_admin" for u in keep):
        print("\nStopped: there is no Super Admin in this database.")
        return 1

    queries = [(c, {field: {"$in": values}}) for (c, field), values in targets.items() if values]
    queries.append(("tokens", {}))  # legacy login tokens, no longer honoured
    if drop:
        queries.append(("users", {"_id": {"$in": [u["_id"] for u in drop]}}))

    found = [(c, q, list(db[c].find(q))) for c, q in queries]
    print("\nRows affected")
    for c, _, rows in found:
        if rows:
            print(f"  {c}: {len(rows)}")
    if not apply:
        print("\nRun again with --apply to delete.")
        return 0

    from bson import json_util
    os.makedirs(backup_dir, exist_ok=True)
    path = os.path.join(backup_dir, f"removed_users_{datetime.now():%Y%m%d_%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json_util.dumps([{"collection": c, "rows": rows} for c, _, rows in found if rows]))
    print(f"\nBackup written: {path}")
    for c, q, rows in found:
        if rows:
            db[c].delete_many(q)
    print(f"Removed {len(drop)} accounts.")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="actually delete (default is a dry run)")
    args = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(root, ".env"))
    except ImportError:
        pass
    uri = next((os.getenv(k) for k in ("MONGODB_URI", "MONGO_URL", "mongo_url", "MONGO_URI") if os.getenv(k)), None)
    if not uri:
        print("No MongoDB connection string. Set MONGODB_URI to the production value and run again.")
        return 1
    import certifi
    from pymongo import MongoClient
    db = MongoClient(uri, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=8000)[os.getenv("MONGODB_DB_NAME", "fingroww_db")]
    db.client.admin.command("ping")
    return run(db, args.apply, os.path.join(root, "data", "backups"))


if __name__ == "__main__":
    sys.exit(main())
