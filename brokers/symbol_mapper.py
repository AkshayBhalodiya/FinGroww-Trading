"""
FinGroww Trading Intelligence — Real Broker Tradingsymbol & Expiry Mapper.
===========================================================================
Normalizes display symbols (e.g. 'NIFTY 50 25350 CE', 'BANK NIFTY 51000 PE')
into exchange-compliant tradingsymbols for Zerodha Kite, Angel One, Dhan, and Upstox.
"""

import re
from datetime import datetime
from typing import Optional


_INDEX_PREFIX_MAP = {
    "NIFTY 50": "NIFTY",
    "NIFTY50": "NIFTY",
    "BANK NIFTY": "BANKNIFTY",
    "FIN NIFTY": "FINNIFTY",
    "MIDCAP NIFTY": "MIDCPNIFTY",
}

_ZERODHA_WEEKLY_MONTH_CODE = {
    1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6",
    7: "7", 8: "8", 9: "9", 10: "O", 11: "N", 12: "D",
}


def _parse_expiry(expiry_date: Optional[str]) -> Optional[datetime]:
    if not expiry_date:
        return None
    s = str(expiry_date).strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def normalize_base_symbol(raw_base: str) -> str:
    up = str(raw_base or "").upper().strip()
    return _INDEX_PREFIX_MAP.get(up, up.replace(" ", ""))


def format_broker_symbol(
    symbol: str,
    broker: str = "ZERODHA",
    expiry_date: Optional[str] = None,
    expiry_kind: Optional[str] = None,
) -> str:
    """
    Converts FinGroww display symbol into broker-ready tradingsymbol.
    Examples:
      - 'NIFTY 50 25350 CE' + '15-Dec-2026' (Weekly) -> Zerodha: 'NIFTY26D1525350CE'
      - 'BANK NIFTY 51000 PE' + '29-Dec-2026' (Monthly) -> Zerodha: 'BANKNIFTY26DEC51000PE'
      - 'RELIANCE' -> 'RELIANCE' (Angel Equity: 'RELIANCE-EQ')
    """
    raw = str(symbol or "").upper().strip()
    if not raw:
        return raw

    # Match option pattern: "<BASE> <STRIKE> <CE|PE>"
    m = re.match(r"^(.+?)\s+(\d+(?:\.\d+)?)\s+(CE|PE)$", raw)
    if not m:
        clean = normalize_base_symbol(raw)
        if str(broker).upper() in ("ANGEL", "ANGEL_ONE") and not clean.endswith(("-EQ", "FUT")) and not any(ch.isdigit() for ch in clean):
            return f"{clean}-EQ"
        return clean

    base = normalize_base_symbol(m.group(1))
    strike_raw = m.group(2)
    strike = strike_raw[:-2] if strike_raw.endswith(".0") else strike_raw
    opt_type = m.group(3)

    dt = _parse_expiry(expiry_date)
    if not dt:
        return f"{base}{strike}{opt_type}"

    yy = dt.strftime("%y")
    mon3 = dt.strftime("%b").upper()
    dd = dt.strftime("%d")
    is_monthly = str(expiry_kind or "").lower() == "monthly"
    brk = str(broker or "ZERODHA").upper()

    if brk in ("ANGEL", "ANGEL_ONE"):
        return f"{base}{dd}{mon3}{yy}{strike}{opt_type}"

    if is_monthly:
        return f"{base}{yy}{mon3}{strike}{opt_type}"

    # Zerodha / Dhan weekly format: <BASE><YY><M_CODE><DD><STRIKE><CE|PE>
    m_code = _ZERODHA_WEEKLY_MONTH_CODE.get(dt.month, str(dt.month))
    return f"{base}{yy}{m_code}{dd}{strike}{opt_type}"
