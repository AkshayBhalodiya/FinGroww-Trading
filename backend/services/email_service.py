"""Outgoing email (verification codes, password reset links).

Two ways to send, picked automatically:

1. HTTPS email API (works on hosts that block SMTP ports, e.g. Render free instances):
   EMAIL_API_PROVIDER=brevo|resend  and  EMAIL_API_KEY=<key>
2. SMTP: SMTP_HOST, SMTP_PORT (465 SSL / 587 STARTTLS), SMTP_USER, SMTP_PASS

Common: SMTP_FROM (sender, default support@fingroww.tech) and SUPPORT_EMAIL (Reply-To).
Sending runs in a background thread so a slow provider never blocks a request. Every attempt records its
result (never any secret) so an admin can see why a mail did not go out.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from typing import Any, Dict

import requests

from backend.config import settings

logger = logging.getLogger("FinGrowwEmail")

_last: Dict[str, Any] = {"ok": None, "provider": None, "error": None, "at": None, "to_domain": None}


def _api_provider() -> str:
    p = (getattr(settings, "EMAIL_API_PROVIDER", "") or "").strip().lower()
    return p if p in ("brevo", "resend") and (getattr(settings, "EMAIL_API_KEY", "") or "").strip() else ""


def _smtp_ready() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS)


def provider() -> str:
    return _api_provider() or ("smtp" if _smtp_ready() else "")


def is_configured() -> bool:
    return bool(provider())


def _sender_addr() -> str:
    return (getattr(settings, "SMTP_FROM", "") or settings.SMTP_USER or "support@fingroww.tech").strip()


def _reply_to() -> str:
    return (getattr(settings, "SUPPORT_EMAIL", "") or "").strip()


def _from_header() -> str:
    return formataddr(("FinGroww", _sender_addr()))


def build_message(to_email: str, subject: str, text: str, html: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = _from_header()
    msg["To"] = to_email
    if _reply_to():
        msg["Reply-To"] = _reply_to()
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    return msg


def _record(ok: bool, prov: str, to_email: str, error: str | None = None) -> None:
    _last.update(ok=ok, provider=prov, error=error, at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                 to_domain=(to_email.split("@")[-1] if "@" in to_email else None))


def last_status() -> Dict[str, Any]:
    out = dict(_last)
    out["configured"] = is_configured()
    out["provider_in_use"] = provider() or None
    out["smtp_host"] = settings.SMTP_HOST or None
    out["smtp_port"] = settings.SMTP_PORT if settings.SMTP_HOST else None
    out["sender"] = _sender_addr()
    out["frontend_url"] = settings.FRONTEND_URL
    return out


def _err_text(exc: Exception) -> str:
    # Class name plus message; providers do not put credentials in these.
    return f"{exc.__class__.__name__}: {str(exc)[:200]}"


def _deliver_api(prov: str, to_email: str, subject: str, text: str, html: str | None) -> None:
    key = settings.EMAIL_API_KEY.strip()
    sender, reply = _sender_addr(), _reply_to()
    if prov == "brevo":
        body: Dict[str, Any] = {"sender": {"name": "FinGroww", "email": sender}, "to": [{"email": to_email}],
                                "subject": subject, "textContent": text}
        if html:
            body["htmlContent"] = html
        if reply:
            body["replyTo"] = {"email": reply}
        r = requests.post("https://api.brevo.com/v3/smtp/email", json=body, timeout=20,
                          headers={"api-key": key, "accept": "application/json"})
    else:
        body = {"from": f"FinGroww <{sender}>", "to": [to_email], "subject": subject, "text": text}
        if html:
            body["html"] = html
        if reply:
            body["reply_to"] = reply
        r = requests.post("https://api.resend.com/emails", json=body, timeout=20,
                          headers={"Authorization": f"Bearer {key}"})
    if r.status_code >= 300:
        raise RuntimeError(f"HTTP {r.status_code} {r.text[:160]}")


def _deliver_smtp(msg: EmailMessage) -> None:
    host, port = settings.SMTP_HOST, int(settings.SMTP_PORT or 587)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) as s:
            s.login(settings.SMTP_USER, settings.SMTP_PASS)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as s:
            s.ehlo()
            s.starttls(context=ctx)
            s.ehlo()
            s.login(settings.SMTP_USER, settings.SMTP_PASS)
            s.send_message(msg)


def _deliver(to_email: str, subject: str, text: str, html: str | None) -> bool:
    prov = provider()
    try:
        api = _api_provider()
        if api:
            _deliver_api(api, to_email, subject, text, html)
        else:
            _deliver_smtp(build_message(to_email, subject, text, html))
        _record(True, prov, to_email)
        logger.info("Email sent via %s to domain %s", prov, to_email.split("@")[-1])
        return True
    except Exception as exc:  # never raise into the request
        _record(False, prov, to_email, _err_text(exc))
        logger.error("Email delivery via %s failed: %s", prov, _err_text(exc))
        return False


def send_email(to_email: str, subject: str, text: str, html: str | None = None, background: bool = True) -> bool:
    """Send an email. False means nothing was sent (not configured, or a synchronous send failed)."""
    if not to_email:
        return False
    if not is_configured():
        logger.error("Email NOT sent: no provider configured (set EMAIL_API_KEY or SMTP_HOST/USER/PASS)")
        _record(False, "", to_email, "Not configured: set EMAIL_API_PROVIDER+EMAIL_API_KEY, or SMTP_HOST/SMTP_USER/SMTP_PASS")
        return False
    if background:
        threading.Thread(target=_deliver, args=(to_email, subject, text, html), daemon=True).start()
        return True
    return _deliver(to_email, subject, text, html)


def send_verification_code(to_email: str, otp: str) -> bool:
    hours = getattr(settings, "EMAIL_VERIFY_EXPIRE_HOURS", 24)
    text = (f"Your FinGroww verification code is {otp}.\n\nIt expires in {hours} hours. "
            "If you did not create an account, ignore this email.")
    html = (f"<p>Your FinGroww verification code is</p><p style='font-size:24px;font-weight:700;letter-spacing:4px'>{escape(otp)}</p>"
            f"<p>It expires in {hours} hours. If you did not create an account, ignore this email.</p>")
    return send_email(to_email, "Your FinGroww verification code", text, html)


def send_mfa_reset_notice(to_email: str) -> bool:
    text = ("Two-step verification on your FinGroww account was turned off by our support team, after a request to recover access.\n\n"
            "All your sessions were signed out. Sign in with your password, then turn two-step verification on again from your profile.\n\n"
            "If you did not ask for this, change your password now and contact support right away.")
    html = ("<p>Two-step verification on your FinGroww account was turned off by our support team, after a request to recover access.</p>"
            "<p>All your sessions were signed out. Sign in with your password, then turn two-step verification on again from your profile.</p>"
            "<p><strong>If you did not ask for this, change your password now and contact support right away.</strong></p>")
    return send_email(to_email, "Two-step verification was reset on your FinGroww account", text, html)


def send_password_reset(to_email: str, token: str) -> bool:
    base = (settings.FRONTEND_URL or "").rstrip("/")
    link = f"{base}/auth.html?mode=reset&token={token}"
    mins = getattr(settings, "PASSWORD_RESET_EXPIRE_MINUTES", 15)
    text = (f"We received a request to reset your FinGroww password.\n\nOpen this link within {mins} minutes:\n{link}\n\n"
            "If you did not ask for this, ignore this email. Your password will not change.")
    html = (f"<p>We received a request to reset your FinGroww password.</p>"
            f"<p><a href='{escape(link)}'>Reset my password</a> (valid for {mins} minutes)</p>"
            "<p>If you did not ask for this, ignore this email. Your password will not change.</p>")
    return send_email(to_email, "Reset your FinGroww password", text, html)
