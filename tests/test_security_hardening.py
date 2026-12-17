"""Regression tests for the security hardening fixes."""
import os
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import config as cfg
from backend.config import LEGACY_PUBLIC_FALLBACK_SECRET, settings
from backend.security import _b64url_encode, decrypt_secret, encode_jwt, encrypt_secret


class StaticFileExposureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import fingroww_market_server as srv
        cls.client = srv.app.test_client()

    def test_private_files_are_not_served(self):
        for path in (
            "/.env", "/.env.example", "/.git/config", "/.gitignore",
            "/backend/config.py", "/fingroww_paper_engine.py", "/fingroww_market_server.py",
            "/paper_datastore.json", "/data/paper_trading.db", "/data/.jwt_secret",
            "/requirements.txt", "/Procfile", "/README.md", "/test_paper_trading.py",
            "/skills_reference/trader/watchlist.json", "/FinGroww_Trading_Strategy_v7.pine",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_web_assets_are_still_served(self):
        for path in (
            "/index.html", "/theme.css", "/theme.js", "/api.js", "/manifest.json", "/sw.js",
            "/favicon.ico", "/css/dashboard.css", "/js/components/dashboard.js",
            "/static/img/fingroww-logo.png", "/ai-auto-paper-trading.html", "/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)


class SecretConfigTests(unittest.TestCase):
    def test_public_fallback_key_is_never_used_for_signing(self):
        self.assertNotEqual(settings.JWT_SECRET_KEY, LEGACY_PUBLIC_FALLBACK_SECRET)
        self.assertNotEqual(settings.SECRET_ENCRYPTION_KEY, LEGACY_PUBLIC_FALLBACK_SECRET)

    def test_no_env_secret_generates_private_random_key(self):
        env = {k: v for k, v in os.environ.items() if k not in ("JWT_SECRET_KEY", "SECRET_KEY", "API_Secret")}
        with patch.dict(os.environ, env, clear=True):
            key = cfg._default_jwt_secret()
        self.assertNotEqual(key, LEGACY_PUBLIC_FALLBACK_SECRET)
        self.assertGreaterEqual(len(key), 32)

    def test_forged_admin_token_with_old_public_key_is_rejected(self):
        from backend.services.auth_service import get_user_from_access_token
        payload = {"sub": "USR-FORGED", "email": "x@example.com", "role": "super_admin",
                   "token_type": "access", "exp": time.time() + 600}
        forged = encode_jwt(payload, secret=LEGACY_PUBLIC_FALLBACK_SECRET)
        self.assertIsNone(get_user_from_access_token(forged))

    def test_unknown_user_token_never_gets_elevated_role(self):
        from backend.services.auth_service import get_user_from_access_token
        payload = {"sub": "USR-NOT-IN-DB", "email": "ghost@example.com", "role": "super_admin",
                   "token_type": "access", "exp": time.time() + 600}
        user = get_user_from_access_token(encode_jwt(payload))
        self.assertIsNotNone(user)
        self.assertEqual(user["role"], "trader")

    def test_secret_encrypted_with_legacy_key_still_decrypts(self):
        with patch.object(settings, "SECRET_ENCRYPTION_KEY", LEGACY_PUBLIC_FALLBACK_SECRET):
            legacy_cipher = encrypt_secret("broker-token-123")
        self.assertEqual(decrypt_secret(legacy_cipher), "broker-token-123")
        self.assertEqual(decrypt_secret(encrypt_secret("fresh")), "fresh")

    def test_tampered_ciphertext_is_rejected(self):
        parts = encrypt_secret("abc").split("$")
        parts[2] = _b64url_encode(b"zzz")
        self.assertEqual(decrypt_secret("$".join(parts)), "")


class WebhookAndGoogleTests(unittest.TestCase):
    def test_webhook_rejected_when_secret_not_configured(self):
        from backend.services import billing_service
        raw = b'{"x":1}'
        sig = billing_service.sign_webhook_payload(raw)
        self.assertTrue(billing_service.verify_webhook_signature(raw, sig))
        with patch.object(settings, "PAYMENT_WEBHOOK_SECRET", ""):
            self.assertFalse(billing_service.verify_webhook_signature(raw, billing_service.sign_webhook_payload(raw)))

    def test_google_login_refused_without_client_id(self):
        from backend.services import auth_service
        with patch.object(settings, "GOOGLE_CLIENT_ID", ""):
            with self.assertRaises(auth_service.AuthError) as ctx:
                auth_service.google_auth(id_token="anything")
        self.assertEqual(ctx.exception.status_code, 503)

    def test_google_token_for_other_app_or_unverified_email_rejected(self):
        from backend.services import auth_service

        class _Resp:
            status_code = 200

            def __init__(self, claims):
                self._claims = claims

            def json(self):
                return self._claims

        for claims in (
            {"aud": "someone-elses-app", "email": "a@example.com", "email_verified": "true"},
            {"aud": settings.GOOGLE_CLIENT_ID, "email": "a@example.com", "email_verified": "false"},
        ):
            with self.subTest(claims=claims), patch.object(auth_service.requests, "get", return_value=_Resp(claims)):
                with self.assertRaises(auth_service.AuthError):
                    auth_service.google_auth(id_token="tok")


class ErrorLeakTests(unittest.TestCase):
    def test_unhandled_error_does_not_leak_details(self):
        import fingroww_market_server as srv
        with srv.app.test_request_context("/api/whatever"):
            resp = srv.handle_exception(RuntimeError("mongodb://user:pass@host secret path C:/x"))
        body = resp.get_json()
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("pass@host", body["error"])


if __name__ == "__main__":
    unittest.main()
