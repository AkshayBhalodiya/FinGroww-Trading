"""
FinGroww SaaS Platform — Centralized Environment & Security Settings.
Uses Pydantic BaseSettings with strict defaults and environment overrides.
"""

import logging
import os
import secrets
from typing import List
from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()

_logger = logging.getLogger("FinGrowwConfig")

# The key the app used to fall back to when no secret was configured. It is public (it was in the
# source code), so it is NEVER used to sign tokens again; it is kept only so broker credentials
# encrypted with it before this fix can still be decrypted once and re-saved under the real key.
LEGACY_PUBLIC_FALLBACK_SECRET = ("fingroww-dev-local-fallback-key" * 4)[:48]

_IS_PRODUCTION = (
    os.getenv("ENVIRONMENT", "").strip().lower() == "production"
    or bool(os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID"))
)


def _persisted_local_secret() -> str:
    """Random secret generated once and stored in data/ (git-ignored, never served) so it survives restarts."""
    secret_dir = os.getenv("FINGROWW_SECRET_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
    )
    path = os.path.join(secret_dir, ".jwt_secret")
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as fh:
                existing = fh.read().strip()
            if len(existing) >= 32:
                return existing
        os.makedirs(secret_dir, exist_ok=True)
        generated = secrets.token_urlsafe(48)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(generated)
        return generated
    except OSError:
        return secrets.token_urlsafe(48)


def _default_jwt_secret() -> str:
    env_secret = os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY")
    if env_secret and len(env_secret.strip()) >= 32:
        return env_secret.strip()
    seed = (os.getenv("API_Secret") or "").strip()
    if seed:
        # Same derivation as before so existing sessions / encrypted secrets stay valid.
        return (seed * 4)[:48] if len(seed) < 32 else seed
    if _IS_PRODUCTION:
        _logger.error(
            "JWT_SECRET_KEY is not set. Using a random per-server secret; set JWT_SECRET_KEY "
            "(64+ random chars) in the hosting environment so logins survive redeploys."
        )
    return _persisted_local_secret()


class Settings(BaseSettings):
    APP_NAME: str = "FinGroww Trading Intelligence"
    APP_VERSION: str = "2.0.0"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    DEBUG: bool = False

    # Security & JWT
    JWT_SECRET_KEY: str = _default_jwt_secret()
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    EMAIL_VERIFY_EXPIRE_HOURS: int = 24
    PASSWORD_RESET_EXPIRE_MINUTES: int = 15
    SECRET_ENCRYPTION_KEY: str = os.getenv("SECRET_ENCRYPTION_KEY", _default_jwt_secret())
    # No fallback: without a configured secret every payment webhook is rejected.
    PAYMENT_WEBHOOK_SECRET: str = os.getenv("PAYMENT_WEBHOOK_SECRET", "").strip()

    # MongoDB Atlas (support MONGODB_URI, MONGO_URL, mongo_url, MONGO_URI across Linux/Windows)
    MONGODB_URI: str = (
        os.getenv("MONGODB_URI")
        or os.getenv("MONGO_URL")
        or os.getenv("mongo_url")
        or os.getenv("MONGO_URI")
        or ""
    ).strip()
    MONGODB_DB_NAME: str = os.getenv("MONGODB_DB_NAME", "fingroww_db")

    # OAuth & External Integrations
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASS: str = os.getenv("SMTP_PASS", "")
    # HTTPS email API (use this on hosts that block SMTP ports, e.g. Render free): brevo or resend
    EMAIL_API_PROVIDER: str = os.getenv("EMAIL_API_PROVIDER", "")
    EMAIL_API_KEY: str = os.getenv("EMAIL_API_KEY", "")
    SUPPORT_EMAIL: str = os.getenv("SUPPORT_EMAIL", "support@fingroww.tech")
    # Sender address shown on outgoing mail. Many providers (Gmail) only allow their own address or a verified alias.
    SMTP_FROM: str = os.getenv("SMTP_FROM", "support@fingroww.tech")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "https://fingroww.tech")

    # Rate Limiting
    RATE_LIMIT_AUTH_PER_MIN: int = 20
    RATE_LIMIT_API_PER_MIN: int = 120

    # Strict Security Mode
    STRICT_PAPER_AUTH: bool = False

    # CORS Origins
    ALLOWED_ORIGINS: List[str] = [
        "https://fingroww.tech",
        "https://www.fingroww.tech",
        "https://api.fingroww.tech",
        "http://127.0.0.1:8787",
        "http://localhost:8787",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
