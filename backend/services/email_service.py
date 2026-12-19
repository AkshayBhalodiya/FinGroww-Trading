"""Outgoing email over SMTP (verification codes, password reset links).

Configure on the host with SMTP_HOST, SMTP_PORT (587 STARTTLS or 465 SSL), SMTP_USER, SMTP_PASS and
optionally SMTP_FROM (default support@fingroww.tech) and SUPPORT_EMAIL (Reply-To). With SMTP_HOST empty nothing is sent and callers fall back to dev behaviour.
Sending runs in a background thread so a slow mail server never blocks a request.
"""
from __future__ import annotations

import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

from backend.config import settings

logger = logging.getLogger("FinGrowwEmail")


def is_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASS)


def _from_header() -> str:
    addr = (getattr(settings, "SMTP_FROM", "") or settings.SMTP_USER).strip()
    return formataddr(("FinGroww", addr))


def _reply_to() -> str:
    return (getattr(settings, "SUPPORT_EMAIL", "") or "").strip()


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


def _deliver(msg: EmailMessage) -> bool:
    host, port = settings.SMTP_HOST, int(settings.SMTP_PORT or 587)
    try:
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
        return True
    except Exception as exc:  # never raise into the request; log without secrets
        logger.warning("Email delivery to %s failed: %s", msg.get("To"), exc.__class__.__name__)
        return False


def send_email(to_email: str, subject: str, text: str, html: str | None = None, background: bool = True) -> bool:
    """Queue an email. Returns False when SMTP is not configured (nothing is sent)."""
    if not is_configured() or not to_email:
        return False
    msg = build_message(to_email, subject, text, html)
    if background:
        threading.Thread(target=_deliver, args=(msg,), daemon=True).start()
        return True
    return _deliver(msg)


def send_verification_code(to_email: str, otp: str) -> bool:
    hours = getattr(settings, "EMAIL_VERIFY_EXPIRE_HOURS", 24)
    text = (f"Your FinGroww verification code is {otp}.\n\nIt expires in {hours} hours. "
            "If you did not create an account, ignore this email.")
    html = (f"<p>Your FinGroww verification code is</p><p style='font-size:24px;font-weight:700;letter-spacing:4px'>{escape(otp)}</p>"
            f"<p>It expires in {hours} hours. If you did not create an account, ignore this email.</p>")
    return send_email(to_email, "Your FinGroww verification code", text, html)


def send_password_reset(to_email: str, token: str) -> bool:
    base = (settings.FRONTEND_URL or "").rstrip("/")
    link = f"{base}/auth.html?mode=reset&token={token}"
    mins = getattr(settings, "PASSWORD_RESET_EXPIRE_MINUTES", 30)
    text = (f"We received a request to reset your FinGroww password.\n\nOpen this link within {mins} minutes:\n{link}\n\n"
            "If you did not ask for this, ignore this email. Your password will not change.")
    html = (f"<p>We received a request to reset your FinGroww password.</p>"
            f"<p><a href='{escape(link)}'>Reset my password</a> (valid for {mins} minutes)</p>"
            "<p>If you did not ask for this, ignore this email. Your password will not change.</p>")
    return send_email(to_email, "Reset your FinGroww password", text, html)
