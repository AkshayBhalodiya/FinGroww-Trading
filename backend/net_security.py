"""Request-level security helpers: client IP, CORS allowlist, per-key rate limits, SSE stream tickets."""
from __future__ import annotations

import ipaddress
import os
import re
import secrets
import threading
import time
from typing import Dict, List, Optional, Tuple

DEFAULT_ALLOWED_ORIGINS = {
    "https://fin-groww-trading.vercel.app",
    "https://fingroww-trading.onrender.com",
    "https://fingroww-trading-y3na.onrender.com",
    "https://fingroww.com",
    "https://www.fingroww.com",
    "https://fingroww.tech",       # main production site (static host; calls the API cross-origin)
    "https://www.fingroww.tech",
    "https://api.fingroww.tech",
}
_ORIGIN_PATTERNS = (
    re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"),
    re.compile(r"^https://fin-groww-trading(-[a-z0-9-]+)?\.vercel\.app$"),  # Vercel preview deployments
)


def _allowed_origins() -> set:
    extra = {o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return DEFAULT_ALLOWED_ORIGINS | extra


def allowed_origin(origin: Optional[str]) -> Optional[str]:
    """Return the origin to echo in Access-Control-Allow-Origin, or None if it is not allowlisted."""
    if not origin:
        return None
    origin = origin.strip().rstrip("/")
    if origin in _allowed_origins() or any(p.match(origin) for p in _ORIGIN_PATTERNS):
        return origin
    return None


def _valid_ip(value: Optional[str]) -> Optional[str]:
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def client_ip(req) -> str:
    """Client IP. With TRUSTED_PROXY_HOPS=N, take the Nth entry from the right of X-Forwarded-For
    (entries added by our own proxies), which a client cannot spoof. Default 0 keeps the
    leftmost entry, which is correct behind Vercel (Vercel overwrites the header)."""
    # Only well-formed addresses are accepted: the header is client-controlled and the
    # value is stored in login history and shown in the UI.
    fwd = req.headers.get("X-Forwarded-For", "")
    parts = [p.strip() for p in fwd.split(",") if p.strip()]
    if parts:
        try:
            hops = max(0, int(os.getenv("TRUSTED_PROXY_HOPS", "0")))
        except ValueError:
            hops = 0
        chosen = _valid_ip(parts[-hops] if hops and len(parts) >= hops else parts[0])
        if chosen:
            return chosen
    return req.remote_addr or "unknown"


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_secs: float) -> bool:
        """Record a hit; return False when the key is over its limit."""
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < window_secs]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            if len(self._hits) > 20000:  # bound memory
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] > 3600]:
                    self._hits.pop(k, None)
            return True


auth_limiter = SlidingWindowLimiter()

# (attempts per email+IP, attempts per email across all IPs, window seconds).
# The tight email+IP cap stops one attacker locking the real owner out; the wider
# per-email cap still bounds brute force when IPs are rotated or spoofed.
ACCOUNT_LIMITS = {
    "/api/v2/auth/login": (10, 50, 900.0),
    "/api/v2/auth/register": (5, 20, 900.0),
    "/api/v2/auth/forgot-password": (3, 10, 900.0),
}


def account_allowed(path: str, email: str, ip: str) -> bool:
    limits = ACCOUNT_LIMITS.get(path)
    if not limits or not email:
        return True
    per_ip, per_email, window = limits
    # Check the email+IP bucket first so blocked attempts do not consume the shared budget.
    if not auth_limiter.hit(f"{path}|{email}|{ip}", per_ip, window):
        return False
    return auth_limiter.hit(f"{path}|{email}", per_email, window)


# ---- SSE stream tickets: short-lived, so the real JWT never appears in a URL ----
STREAM_TICKET_TTL = 60.0
_stream_tickets: Dict[str, Tuple[str, float]] = {}
_stream_lock = threading.Lock()


def issue_stream_ticket(access_token: str) -> str:
    ticket = secrets.token_urlsafe(24)
    now = time.time()
    with _stream_lock:
        for k in [k for k, (_, exp) in _stream_tickets.items() if exp < now]:
            _stream_tickets.pop(k, None)
        _stream_tickets[ticket] = (access_token, now + STREAM_TICKET_TTL)
    return ticket


def resolve_stream_ticket(ticket: Optional[str]) -> Optional[str]:
    if not ticket:
        return None
    with _stream_lock:
        entry = _stream_tickets.get(ticket.strip())
    if not entry or entry[1] < time.time():
        return None
    return entry[0]
