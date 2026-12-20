"""
FinGroww — Two-factor authentication (TOTP, RFC 6238) with single-use recovery codes.

Standard-library only. Works with Google Authenticator, Microsoft Authenticator, Authy, 1Password etc.
The shared secret is encrypted at rest; recovery codes are stored only as SHA-256 hashes.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from backend.database import db_manager
from backend.security import decrypt_secret, encrypt_secret, verify_password

STEP = 30
DIGITS = 6
RECOVERY_CODES = 8
ISSUER = "FinGroww"


class MfaError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(code).zfill(DIGITS)


def totp_at(secret: str, at: Optional[float] = None) -> str:
    return _hotp(secret, int((time.time() if at is None else at) // STEP))


def verify_totp(secret: str, code: str, last_step: int = 0, now: Optional[float] = None) -> Optional[int]:
    """Return the matched time step (to block replay) or None. Accepts one step of clock drift."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != DIGITS:
        return None
    cur = int((time.time() if now is None else now) // STEP)
    for step in (cur - 1, cur, cur + 1):
        if step > int(last_step or 0) and hmac.compare_digest(_hotp(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, email: str) -> str:
    label = quote(f"{ISSUER}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def _norm_recovery(code: str) -> str:
    return "".join(ch for ch in str(code or "").lower() if ch.isalnum())


def _hash_recovery(code: str) -> str:
    return hashlib.sha256(_norm_recovery(code).encode("utf-8")).hexdigest()


def _make_recovery_codes() -> List[str]:
    out = []
    for _ in range(RECOVERY_CODES):
        raw = secrets.token_hex(5)
        out.append(f"{raw[:5]}-{raw[5:]}")
    return out


def _users():
    return db_manager.collection("users")


def status(user_id: str) -> Dict[str, Any]:
    u = _users().find_one({"user_id": user_id}) or {}
    return {"ok": True, "enabled": bool(u.get("mfa_enabled")), "recovery_codes_left": len(u.get("mfa_recovery_hashes") or [])}


def qr_svg(data: str) -> Optional[str]:
    """Render the setup URI as an inline SVG on our own server, so the secret never goes to a third party.
    Returns None if the optional qrcode package is missing (the UI then shows the manual key only)."""
    try:
        import io
        import qrcode
        from qrcode.image.svg import SvgPathImage
        img = qrcode.make(data, image_factory=SvgPathImage, box_size=8, border=2,
                          error_correction=qrcode.constants.ERROR_CORRECT_M)
        buf = io.BytesIO()
        img.save(buf)
        svg = buf.getvalue().decode("utf-8")
        return svg[svg.index("<svg"):]
    except Exception:
        return None


def begin_setup(user_id: str, email: str) -> Dict[str, Any]:
    u = _users().find_one({"user_id": user_id}) or {}
    if u.get("mfa_enabled"):
        raise MfaError("Two-factor authentication is already on. Turn it off first to set it up again.", 409)
    secret = new_secret()
    _users().update_one({"user_id": user_id}, {"$set": {"mfa_pending_secret": encrypt_secret(secret)}})
    uri = otpauth_uri(secret, email)
    return {"ok": True, "secret": secret, "otpauth_uri": uri, "qr_svg": qr_svg(uri), "digits": DIGITS, "period": STEP}


def enable(user_id: str, code: str) -> Dict[str, Any]:
    u = _users().find_one({"user_id": user_id}) or {}
    pending = decrypt_secret(u.get("mfa_pending_secret") or "")
    if not pending:
        raise MfaError("Start the setup first to get a key.", 400)
    step = verify_totp(pending, code)
    if step is None:
        raise MfaError("That code is not correct. Check the code in your app and try again.", 400)
    codes = _make_recovery_codes()
    _users().update_one(
        {"user_id": user_id},
        {"$set": {"mfa_enabled": True, "mfa_secret": encrypt_secret(pending), "mfa_last_step": step,
                  "mfa_recovery_hashes": [_hash_recovery(c) for c in codes]},
         "$unset": {"mfa_pending_secret": ""}},
    )
    return {"ok": True, "recovery_codes": codes}


def check_code(user_doc: Dict[str, Any], code: str) -> bool:
    """Verify an authenticator code or a recovery code for a user who has 2FA on. Consumes what it uses."""
    if not code:
        return False
    uid = user_doc["user_id"]
    secret = decrypt_secret(user_doc.get("mfa_secret") or "")
    if secret:
        step = verify_totp(secret, code, user_doc.get("mfa_last_step") or 0)
        if step is not None:
            _users().update_one({"user_id": uid}, {"$set": {"mfa_last_step": step}})
            user_doc["mfa_last_step"] = step
            return True
    h = _hash_recovery(code)
    hashes = list(user_doc.get("mfa_recovery_hashes") or [])
    if len(_norm_recovery(code)) == 10 and h in hashes:
        hashes.remove(h)
        _users().update_one({"user_id": uid}, {"$set": {"mfa_recovery_hashes": hashes}})
        user_doc["mfa_recovery_hashes"] = hashes
        return True
    return False


def disable(user_id: str, password: str, code: str) -> Dict[str, Any]:
    u = _users().find_one({"user_id": user_id}) or {}
    if not u.get("mfa_enabled"):
        raise MfaError("Two-factor authentication is not on.", 400)
    ok, _ = verify_password(password or "", u.get("password_hash", ""))
    if not ok:
        raise MfaError("Password is not correct.", 401)
    if not check_code(u, code):
        raise MfaError("That code is not correct.", 401)
    _users().update_one(
        {"user_id": user_id},
        {"$set": {"mfa_enabled": False}, "$unset": {"mfa_secret": "", "mfa_pending_secret": "", "mfa_recovery_hashes": "", "mfa_last_step": ""}},
    )
    return {"ok": True}
