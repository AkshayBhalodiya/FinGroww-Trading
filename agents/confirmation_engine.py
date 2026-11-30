"""
FinGroww – Confirmation Engine
Multi-timeframe validation before a candidate is emitted as a confirmed signal.
"""
import time
from typing import Dict, Any

VALID_1H_DIRECTIONS = {"Strong Bullish", "Bullish", "Neutral", "Bearish", "Strong Bearish"}
CANDLE_CLOSE_SECONDS = 90


def evaluate_1h_direction(symbol: str, quote: Dict[str, Any]) -> str:
    """
    Determine the 1-hour market direction from the live quote.
    Returns one of: 'Strong Bullish', 'Bullish', 'Neutral', 'Bearish', 'Strong Bearish'
    """
    ltp  = float(quote.get("lastPrice") or quote.get("ltp") or 0)
    vwap = float(quote.get("vwap") or 0)

    if ltp <= 0 or vwap <= 0:
        return "Neutral"

    pct = (ltp - vwap) / vwap * 100

    if pct > 1.0:
        return "Strong Bullish"
    elif pct > 0.2:
        return "Bullish"
    elif pct < -1.0:
        return "Strong Bearish"
    elif pct < -0.2:
        return "Bearish"
    else:
        return "Neutral"


def evaluate_15m_setup(candidate: Dict[str, Any]) -> bool:
    """
    Validate the 15-minute setup.
    - candle_timestamp must be present (missing = not confirmed).
    - The candle must be at least CANDLE_CLOSE_SECONDS old.
    """
    ts = candidate.get("candle_timestamp")
    if ts is None:
        return False
    age = time.time() - float(ts)
    if age < CANDLE_CLOSE_SECONDS:
        return False
    return True


def evaluate_5m_entry(candidate: Dict[str, Any]) -> bool:
    """
    Validate 5-minute entry timing after the 15m setup is confirmed.
    Placeholder — always passes for now.
    """
    return True
