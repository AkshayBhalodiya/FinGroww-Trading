"""
Test isolation. Loaded by pytest before any test module imports the app, so it must only set
environment variables (no app imports here).

Without this, every test run wrote its throwaway profiles into the real local stores
(paper_datastore.json, data/paper_trading.db, data/fingroww_v2_store.json) and, because .env
holds mongo_url, into the production MongoDB Atlas database as well.
"""
import atexit
import os
import shutil
import tempfile

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="fingroww-tests-")
atexit.register(shutil.rmtree, _TEST_DATA_DIR, ignore_errors=True)

# python-dotenv never overrides variables that already exist, so blanking these keeps .env's
# MongoDB URL out of the test process. (Windows env names are case-insensitive.)
for _name in ("MONGODB_URI", "MONGO_URL", "mongo_url", "MONGO_URI"):
    os.environ[_name] = ""

# Tests must never send real email (and must behave like a machine with no mail configured).
for _name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "EMAIL_API_PROVIDER", "EMAIL_API_KEY"):
    os.environ[_name] = ""

os.environ["FINGROWW_PAPER_DATASTORE_PATH"] = os.path.join(_TEST_DATA_DIR, "paper_datastore.json")
os.environ["FINGROWW_PAPER_DB_PATH"] = os.path.join(_TEST_DATA_DIR, "paper_trading.db")
os.environ["FINGROWW_V2_STORE_PATH"] = os.path.join(_TEST_DATA_DIR, "fingroww_v2_store.json")
os.environ["FINGROWW_SECRET_DIR"] = _TEST_DATA_DIR

# Test-only secrets (never the real ones from .env)
os.environ["JWT_SECRET_KEY"] = "test-only-jwt-secret-" + "x" * 40
os.environ["SECRET_ENCRYPTION_KEY"] = "test-only-encryption-key-" + "y" * 40
os.environ["PAYMENT_WEBHOOK_SECRET"] = "test-only-webhook-secret"
os.environ["GOOGLE_CLIENT_ID"] = "test-client.apps.googleusercontent.com"
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

# Most tests register a user and use it at once; test_signup_approval.py turns approval back on.
os.environ["REQUIRE_SIGNUP_APPROVAL"] = "0"
