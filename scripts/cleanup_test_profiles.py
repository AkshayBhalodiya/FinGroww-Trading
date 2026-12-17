"""Remove paper-trading profiles created by automated tests (names starting with TEST_PROFILE_PREFIXES).

Dry run by default: it only counts. Nothing is deleted without --apply.
  python scripts/cleanup_test_profiles.py                 # local SQLite + datastore, dry run
  python scripts/cleanup_test_profiles.py --mongo         # also count in MongoDB (uses MONGODB_URI / mongo_url)
  python scripts/cleanup_test_profiles.py --mongo --apply # delete everywhere
"""
import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fingroww_paper_engine import DATASTORE_FILE, _is_test_profile, _paper_db_path  # noqa: E402

MONGO_COLLECTIONS = ("paper_profiles", "paper_sessions", "paper_positions", "paper_trades")


def _sqlite(apply):
    path = _paper_db_path()
    if not os.path.exists(path):
        return f"SQLite: {path} not found"
    con = sqlite3.connect(path)
    try:
        names = [r[0] for r in con.execute("SELECT user_name FROM paper_user_data") if _is_test_profile(r[0])]
        trades = 0
        for n in names:
            trades += con.execute("SELECT COUNT(*) FROM paper_trades_history WHERE user_name=?", (n,)).fetchone()[0]
        if apply and names:
            with con:
                con.executemany("DELETE FROM paper_user_data WHERE user_name=?", [(n,) for n in names])
                con.executemany("DELETE FROM paper_trades_history WHERE user_name=?", [(n,) for n in names])
            con.execute("VACUUM")
        return f"SQLite: {len(names)} test profiles, {trades} trades"
    finally:
        con.close()


def _datastore(apply):
    if not os.path.exists(DATASTORE_FILE):
        return f"Datastore: {DATASTORE_FILE} not found"
    with open(DATASTORE_FILE, encoding="utf-8") as f:
        data = json.load(f)
    removed = 0
    for section in ("profiles", "sessions", "positions", "trades"):
        bucket = data.get(section)
        if isinstance(bucket, dict):
            doomed = [k for k in bucket if _is_test_profile(k)]
            removed += len(doomed)
            for k in doomed:
                bucket.pop(k, None)
    if apply and removed:
        tmp = DATASTORE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), default=str)
        os.replace(tmp, DATASTORE_FILE)
    return f"Datastore: {removed} test entries"


def _mongo(apply):
    uri = next((os.getenv(k) for k in ("MONGODB_URI", "MONGO_URL", "mongo_url", "MONGO_URI") if os.getenv(k)), None)
    if not uri:
        return "Mongo: no connection string set, skipped"
    import certifi
    from pymongo import MongoClient
    from fingroww_paper_engine import TEST_PROFILE_PREFIXES
    import re
    query = {"user_name": {"$regex": "^(" + "|".join(re.escape(p) for p in TEST_PROFILE_PREFIXES) + ")"}}
    db = MongoClient(uri, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=8000)["fingroww_db"]
    parts = []
    for col in MONGO_COLLECTIONS:
        n = db[col].count_documents(query)
        if apply and n:
            db[col].delete_many(query)
        parts.append(f"{col}={n}")
    return "Mongo: " + ", ".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="actually delete (default is a dry run)")
    ap.add_argument("--mongo", action="store_true", help="include MongoDB")
    args = ap.parse_args()
    if args.mongo:
        try:
            from dotenv import load_dotenv
            load_dotenv()
        except ImportError:
            pass
    print("APPLY" if args.apply else "DRY RUN (nothing deleted)")
    print(_sqlite(args.apply))
    print(_datastore(args.apply))
    if args.mongo:
        print(_mongo(args.apply))
    print("Stop the server before running with --apply so it does not re-save these profiles.")


if __name__ == "__main__":
    main()
