"""
FinGroww – Signal Cache
In-memory cache to prevent duplicate signals within the same candle.
Key format: "{symbol}|{timeframe}|{int(candle_timestamp)}"
"""
import time

_cache = set()

def make_key(symbol: str, timeframe: str, ts: float) -> str:
    return f"{symbol}|{timeframe}|{int(ts)}"

def is_duplicate(symbol: str, timeframe: str, ts: float) -> bool:
    return make_key(symbol, timeframe, ts) in _cache

def add(symbol: str, timeframe: str, ts: float) -> None:
    _cache.add(make_key(symbol, timeframe, ts))

def clear() -> None:
    _cache.clear()
