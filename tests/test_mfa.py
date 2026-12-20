import uuid
import pytest

from backend.services import auth_service, mfa_service
from backend.database import db_manager


def test_totp_matches_rfc6238_vector():
    # RFC 6238 SHA-1 test vector: secret "12345678901234567890", T=59 -> 94287082 (8 digits); last 6 = 287082
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert mfa_service.totp_at(secret, at=59) == "287082"
    assert mfa_service.totp_at(secret, at=1111111109) == "081804"


def test_verify_allows_drift_and_blocks_replay():
    s = mfa_service.new_secret()
    now = 1_700_000_000
    code = mfa_service.totp_at(s, at=now)
    step = mfa_service.verify_totp(s, code, now=now)
    assert step == now // 30
    assert mfa_service.verify_totp(s, code, last_step=step, now=now) is None
    assert mfa_service.verify_totp(s, mfa_service.totp_at(s, at=now - 30), now=now) is not None
    assert mfa_service.verify_totp(s, mfa_service.totp_at(s, at=now - 120), now=now) is None
    assert mfa_service.verify_totp(s, "abc", now=now) is None


def _make_user():
    uid = "USR-MFA" + uuid.uuid4().hex[:6].upper()
    email = f"{uid.lower()}@example.com"
    from backend.security import hash_password
    db_manager.collection("users").insert_one({"user_id": uid, "email": email, "username": uid.lower(), "full_name": "T", "role": "trader",
                                               "password_hash": hash_password("Passw0rd!x"), "account_status": "active", "is_email_verified": True})
    return uid, email


def test_full_login_flow_with_mfa():
    uid, email = _make_user()
    try:
        sec = mfa_service.begin_setup(uid, email)
        assert sec["otpauth_uri"].startswith("otpauth://totp/")
        with pytest.raises(mfa_service.MfaError):
            mfa_service.enable(uid, "000000")
        enabled = mfa_service.enable(uid, mfa_service.totp_at(sec["secret"]))
        codes = enabled["recovery_codes"]
        assert len(codes) == 8
        stored = db_manager.collection("users").find_one({"user_id": uid})
        assert stored["mfa_secret"] != sec["secret"] and sec["secret"] not in str(stored)  # encrypted at rest
        assert all(c not in str(stored) for c in codes)  # hashes only

        with pytest.raises(auth_service.AuthError) as e:
            auth_service.login_user(email, "Passw0rd!x", "1.1.1.1", "ua")
        assert e.value.status_code == 401 and e.value.extra.get("mfa_required") is True
        with pytest.raises(auth_service.AuthError):
            auth_service.login_user(email, "Passw0rd!x", "1.1.1.1", "ua", mfa_code="123456")
        with pytest.raises(auth_service.AuthError):
            auth_service.login_user(email, "wrong-password", "1.1.1.1", "ua", mfa_code=mfa_service.totp_at(sec["secret"]))

        ok = auth_service.login_user(email, "Passw0rd!x", "1.1.1.1", "ua", mfa_code=codes[0])
        assert ok["ok"] and ok["user"]["mfa_enabled"] is True
        with pytest.raises(auth_service.AuthError):  # recovery code is single use
            auth_service.login_user(email, "Passw0rd!x", "1.1.1.1", "ua", mfa_code=codes[0])
        assert mfa_service.status(uid)["recovery_codes_left"] == 7

        with pytest.raises(mfa_service.MfaError):
            mfa_service.disable(uid, "bad-password", codes[1])
        assert mfa_service.disable(uid, "Passw0rd!x", codes[1])["ok"]
        assert auth_service.login_user(email, "Passw0rd!x", "1.1.1.1", "ua")["ok"]
    finally:
        db_manager.collection("users").delete_one({"user_id": uid})


def test_setup_includes_scannable_qr_svg():
    pytest.importorskip("qrcode")
    uid, email = _make_user()
    try:
        r = mfa_service.begin_setup(uid, email)
        assert r["qr_svg"] and r["qr_svg"].startswith("<svg") and "<path" in r["qr_svg"]
        assert "<?xml" not in r["qr_svg"]
    finally:
        db_manager.collection("users").delete_one({"user_id": uid})


def test_qr_failure_degrades_to_none(monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name.startswith("qrcode"):
            raise ImportError("no qrcode")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    assert mfa_service.qr_svg("otpauth://x") is None
