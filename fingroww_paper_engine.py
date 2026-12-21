#!/usr/bin/env python3
"""
FinGroww AI-Powered Automated Paper Trading Engine
=================================================
Automated execution, position sizing, technical analysis, risk management,
and real-time monitoring for Indian Equities, Futures, and Options.

Key Capabilities:
- Multi-instrument support: Stocks (Equity), Stock Futures, Index Futures, Index Options (CE/PE).
- Auto entries require confirmed NSE market status, a fresh NSE cash-equity quote, and a completed-candle 15m EMA/VWAP/ATR setup.
- Dynamic holding duration: 1m, 5m, 15m, 30m, 1h, or custom duration with automated time exit.
- Institutional Risk Supervision: Max risk per trade, daily max loss limit, max open positions,
  realistic slippage, Indian brokerage, STT, exchange turnover fees, and GST.
- Persistent session state: Syncs with MongoDB Atlas with automatic fallback to local datastore.
"""

import atexit
import os
import time
import math
import re
import uuid
import random
import json
import logging
import sqlite3
import tempfile
import threading
from contextlib import closing
from datetime import datetime, timezone, timedelta
from functools import wraps

# IST Timezone helper
IST_OFFSET = timedelta(hours=5, minutes=30)

def get_ist_now():
    return datetime.now(timezone.utc) + IST_OFFSET

def get_ist_str():
    return get_ist_now().strftime("%Y-%m-%d %H:%M:%S IST")

def format_duration_display(seconds):
    """Formats duration in seconds into human-readable minutes, hours, days, weeks, or months."""
    if seconds < 0:
        return "Until Target/SL"
    if seconds == 0:
        return "0s"
    if seconds < 60:
        return f"{seconds}s"
    mins = seconds // 60
    if mins < 60:
        secs = seconds % 60
        return f"{mins}m {secs}s" if secs > 0 else f"{mins}m"
    hours = mins // 60
    if hours < 24:
        rem_mins = mins % 60
        return f"{hours}h {rem_mins}m" if rem_mins > 0 else f"{hours}h"
    days = hours // 24
    if days < 7:
        rem_hours = hours % 24
        return f"{days}d {rem_hours}h" if rem_hours > 0 else f"{days}d"
    weeks = days // 7
    if days < 30:
        rem_days = days % 7
        return f"{weeks}w {rem_days}d" if rem_days > 0 else f"{weeks}w"
    months = days // 30
    rem_days = days % 30
    return f"{months}mo {rem_days}d" if rem_days > 0 else f"{months}mo"

# F&O Lot Sizes for Indian Instruments (Official NSE / BSE Master)
LOT_SIZES = {
    # Major Indices (Official NSE & BSE F&O Lot Sizes)
    "NIFTY 50": 65,
    "NIFTY": 65,
    "BANK NIFTY": 30,
    "BANKNIFTY": 30,
    "FINNIFTY": 65,
    "MIDCPNIFTY": 120,
    "NIFTYNXT50": 25,
    "SENSEX": 20,
    "BANKEX": 30,

    # Large Cap Stocks
    "RELIANCE": 500,
    "HDFCBANK": 650,
    "ICICIBANK": 700,
    "INFY": 400,
    "TCS": 225,
    "SBIN": 750,
    "TATAMOTORS": 800,
    "BHARTIARTL": 475,
    "ITC": 1600,
    "LT": 175,
    "AXISBANK": 625,
    "KOTAKBANK": 400,
    "MARUTI": 50,
    "BAJFINANCE": 125,

    # Midcap Additions
    "TRENT": 225,
    "PERSISTENT": 125,
    "TATAPOWER": 1450,
    "POLYCAB": 125,
    "FEDERALBNK": 2500,
    "DIXON": 50,
    "CUMMINSIND": 100,
    "COFORGE": 475,

    # Additional Popular F&O Equities
    "ADANIENT": 300,
    "ADANIPORTS": 400,
    "ASIANPAINT": 200,
    "BAJAJ-AUTO": 75,
    "BAJAJFINSV": 500,
    "BPCL": 1800,
    "COALINDIA": 2100,
    "HCLTECH": 350,
    "HEROMOTOCO": 150,
    "HINDUNILVR": 300,
    "JSWSTEEL": 675,
    "NTPC": 1500,
    "ONGC": 3850,
    "POWERGRID": 1800,
    "SUNPHARMA": 350,
    "TATASTEEL": 5500,
    "TITAN": 175,
    "WIPRO": 1500,
    "M&M": 350,
    "BEL": 2700,
    "HAL": 300,
    "VOLTAS": 600,
    "APOLLOHOSP": 125,
    "CHOLAFIN": 625,
    "INDHOTEL": 1000,
    "DEEPAKNTR": 300,
    "ASTRAL": 275,
    "BHEL": 2625,
    "CONCOR": 1000,
    "AUROPHARMA": 550,
    "ASHOKLEY": 5000,
    "PETRONET": 3000,
    "ZOMATO": 2000,
    "JIOFIN": 2500,
    "MOTHERSON": 6100,
    "CDSL": 425,
    "BSE": 375,
    "ANGELONE": 250,
    "SUZLON": 7500,
    "KALYANKJIL": 900,
    "MAZDOCK": 175,
    "RVNL": 1250,
    "HUDCO": 2500,
    "IREDA": 2500,
    "IRFC": 3500,
    "COCHINSHIP": 350,
    "NBCC": 4000,
    "SJVN": 4500,
}

# Cash-only stocks in UNIVERSE without active NSE F&O option chains
NON_FO_STOCK_SYMBOLS = {"HUDCO", "SJVN", "ZOMATO"}

# Sector Groupings for Cross-Asset Benchmark Index Alignment
BANK_SECTOR_SYMBOLS = {
    "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK",
    "FEDERALBNK", "INDUSINDBK", "PNB", "BANKBARODA", "AUBANK",
    "BANDHANBNK", "BAJFINANCE", "BAJAJFINSV", "CHOLAFIN"
}
IT_SECTOR_SYMBOLS = {
    "TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "PERSISTENT", "COFORGE", "LTIM"
}
AUTO_SECTOR_SYMBOLS = {
    "TATAMOTORS", "MARUTI", "M&M", "BAJAJ-AUTO", "ASHOKLEY", "MOTHERSON"
}

# Supported Watchlist Universe across Market Capitalizations (Expanded Multi-Profile Catalog)
UNIVERSE = [
    # Large Cap Benchmark Indices
    {"symbol": "NIFTY 50", "name": "Nifty 50 Index", "type": "INDEX", "market_cap": "LARGE_CAP", "default_price": 24850.0},
    {"symbol": "BANK NIFTY", "name": "Bank Nifty Index", "type": "INDEX", "market_cap": "LARGE_CAP", "default_price": 53200.0},
    {"symbol": "FINNIFTY", "name": "FinNifty Index", "type": "INDEX", "market_cap": "LARGE_CAP", "default_price": 24200.0},
    
    # Large Cap Blue-Chip Equities
    {"symbol": "RELIANCE", "name": "Reliance Industries Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1285.0},
    {"symbol": "HDFCBANK", "name": "HDFC Bank Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1750.0},
    {"symbol": "ICICIBANK", "name": "ICICI Bank Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1390.0},
    {"symbol": "INFY", "name": "Infosys Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1850.0},
    {"symbol": "TCS", "name": "Tata Consultancy Services Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 4150.0},
    {"symbol": "SBIN", "name": "State Bank of India", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 948.0},
    {"symbol": "AXISBANK", "name": "Axis Bank Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1220.0},
    {"symbol": "KOTAKBANK", "name": "Kotak Mahindra Bank Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1850.0},
    {"symbol": "BHARTIARTL", "name": "Bharti Airtel Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1980.0},
    {"symbol": "LT", "name": "Larsen & Toubro Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 3680.0},
    {"symbol": "BAJFINANCE", "name": "Bajaj Finance Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 7200.0},
    {"symbol": "BAJAJFINSV", "name": "Bajaj Finserv Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1780.0},
    {"symbol": "TATAMOTORS", "name": "Tata Motors Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 820.0},
    {"symbol": "ITC", "name": "ITC Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 475.0},
    {"symbol": "HINDUNILVR", "name": "Hindustan Unilever Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 2550.0},
    {"symbol": "MARUTI", "name": "Maruti Suzuki India Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 12500.0},
    {"symbol": "M&M", "name": "Mahindra & Mahindra Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 2980.0},
    {"symbol": "TITAN", "name": "Titan Company Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 3450.0},
    {"symbol": "SUNPHARMA", "name": "Sun Pharmaceutical Industries Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1880.0},
    {"symbol": "NTPC", "name": "NTPC Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 395.0},
    {"symbol": "POWERGRID", "name": "Power Grid Corporation of India", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 330.0},
    {"symbol": "TATASTEEL", "name": "Tata Steel Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 160.0},
    {"symbol": "JSWSTEEL", "name": "JSW Steel Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 980.0},
    {"symbol": "ADANIENT", "name": "Adani Enterprises Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 2950.0},
    {"symbol": "ADANIPORTS", "name": "Adani Ports & SEZ Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1350.0},
    {"symbol": "ASIANPAINT", "name": "Asian Paints Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 2750.0},
    {"symbol": "COALINDIA", "name": "Coal India Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 485.0},
    {"symbol": "HCLTECH", "name": "HCL Technologies Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 1860.0},
    {"symbol": "WIPRO", "name": "Wipro Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 560.0},
    {"symbol": "ONGC", "name": "Oil & Natural Gas Corp Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 280.0},
    {"symbol": "BAJAJ-AUTO", "name": "Bajaj Auto Ltd", "type": "STOCK", "market_cap": "LARGE_CAP", "default_price": 9600.0},

    # Mid Cap Index & High-Growth Momentum Stocks (F&O Supported)
    {"symbol": "MIDCPNIFTY", "name": "Nifty Midcap Select Index", "type": "INDEX", "market_cap": "MID_CAP", "default_price": 12450.0},
    {"symbol": "TRENT", "name": "Trent Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 6850.0},
    {"symbol": "PERSISTENT", "name": "Persistent Systems Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 5420.0},
    {"symbol": "TATAPOWER", "name": "Tata Power Co Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 415.0},
    {"symbol": "POLYCAB", "name": "Polycab India Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 6700.0},
    {"symbol": "FEDERALBNK", "name": "Federal Bank Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 205.0},
    {"symbol": "DIXON", "name": "Dixon Technologies Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 14200.0},
    {"symbol": "CUMMINSIND", "name": "Cummins India Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 3650.0},
    {"symbol": "COFORGE", "name": "Coforge Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 7800.0},
    {"symbol": "BEL", "name": "Bharat Electronics Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 295.0},
    {"symbol": "HAL", "name": "Hindustan Aeronautics Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 4650.0},
    {"symbol": "VOLTAS", "name": "Voltas Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 1750.0},
    {"symbol": "APOLLOHOSP", "name": "Apollo Hospitals Enterprise Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 7100.0},
    {"symbol": "CHOLAFIN", "name": "Cholamandalam Investment & Finance", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 1460.0},
    {"symbol": "INDHOTEL", "name": "The Indian Hotels Co Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 720.0},
    {"symbol": "DEEPAKNTR", "name": "Deepak Nitrite Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 2820.0},
    {"symbol": "ASTRAL", "name": "Astral Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 2050.0},
    {"symbol": "BHEL", "name": "Bharat Heavy Electricals Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 245.0},
    {"symbol": "CONCOR", "name": "Container Corporation of India", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 870.0},
    {"symbol": "AUROPHARMA", "name": "Aurobindo Pharma Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 1420.0},
    {"symbol": "ASHOKLEY", "name": "Ashok Leyland Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 225.0},
    {"symbol": "PETRONET", "name": "Petronet LNG Ltd", "type": "STOCK", "market_cap": "MID_CAP", "default_price": 340.0},

    # Small Cap Momentum & High-Alpha Cash Equities
    {"symbol": "CDSL", "name": "Central Depository Services Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 1540.0},
    {"symbol": "BSE", "name": "BSE Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 4650.0},
    {"symbol": "ANGELONE", "name": "Angel One Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 2850.0},
    {"symbol": "SUZLON", "name": "Suzlon Energy Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 65.0},
    {"symbol": "KALYANKJIL", "name": "Kalyan Jewellers India Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 690.0},
    {"symbol": "MAZDOCK", "name": "Mazagon Dock Shipbuilders Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 4200.0},
    {"symbol": "RVNL", "name": "Rail Vikas Nigam Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 480.0},
    {"symbol": "HUDCO", "name": "Housing & Urban Development Corp", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 220.0},
    {"symbol": "IREDA", "name": "Indian Renewable Energy Dev Agency", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 215.0},
    {"symbol": "IRFC", "name": "Indian Railway Finance Corporation", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 155.0},
    {"symbol": "COCHINSHIP", "name": "Cochin Shipyard Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 1650.0},
    {"symbol": "NBCC", "name": "NBCC India Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 105.0},
    {"symbol": "SJVN", "name": "SJVN Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 118.0},
    {"symbol": "ZOMATO", "name": "Zomato Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 265.0},
    {"symbol": "JIOFIN", "name": "Jio Financial Services Ltd", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 315.0},
    {"symbol": "MOTHERSON", "name": "Samvardhana Motherson International", "type": "STOCK", "market_cap": "SMALL_CAP", "default_price": 175.0},
]

DEFAULT_SPOTS = {u["symbol"]: float(u.get("default_price", 1000.0)) for u in UNIVERSE}
DEFAULT_SPOTS.update({
    "NIFTY 50": 25350.0,
    "NIFTY": 25350.0,
    "BANK NIFTY": 62600.0,
    "BANKNIFTY": 62600.0,
    "FINNIFTY": 28150.0,
    "MIDCPNIFTY": 13800.0,
    "SENSEX": 82450.0,
})


def get_next_option_expiry(symbol: str, base_date=None) -> dict:
    """
    Computes the accurate upcoming option expiry date and DTE relative to current IST date.
    Official Indian Market Derivatives Schedule (Post-SEBI Framework):
    - NIFTY 50: Official NSE weekly benchmark expiry on every Tuesday.
    - SENSEX: Official BSE weekly benchmark expiry on every Thursday.
    - BANK NIFTY, FINNIFTY, MIDCPNIFTY: Official Monthly contract on Last Tuesday of the month.
    - Equities/Stock Options (RELIANCE, TCS, etc.): Monthly contract on Last Tuesday of the month.
    """
    import calendar
    from datetime import datetime, timedelta

    if base_date is None:
        base_date = get_ist_now()

    sym = (symbol or "NIFTY 50").strip().upper()
    tz = getattr(base_date, "tzinfo", None)

    # 1. NIFTY 50 (NSE Weekly Benchmark -> Tuesday)
    if sym in ("NIFTY 50", "NIFTY"):
        kind = "Weekly"
        days_ahead = (1 - base_date.weekday()) % 7
        if days_ahead == 0 and (base_date.hour > 15 or (base_date.hour == 15 and base_date.minute >= 30)):
            days_ahead = 7
        expiry_dt = base_date + timedelta(days=days_ahead)

    # 2. SENSEX (BSE Weekly Benchmark -> Thursday)
    elif sym in ("SENSEX", "BSE SENSEX"):
        kind = "Weekly"
        days_ahead = (3 - base_date.weekday()) % 7
        if days_ahead == 0 and (base_date.hour > 15 or (base_date.hour == 15 and base_date.minute >= 30)):
            days_ahead = 7
        expiry_dt = base_date + timedelta(days=days_ahead)

    # 3. BANK NIFTY, FINNIFTY, MIDCPNIFTY & Stock Options (Monthly -> Last Tuesday of the month)
    else:
        kind = "Monthly"
        year, month = base_date.year, base_date.month

        def _last_tuesday(y, m):
            last_day = calendar.monthrange(y, m)[1]
            last_date = datetime(y, m, last_day, 15, 30, tzinfo=tz)
            offset = (last_date.weekday() - 1) % 7
            return last_date - timedelta(days=offset)

        last_tue = _last_tuesday(year, month)
        if base_date > last_tue:
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            last_tue = _last_tuesday(year, month)
        expiry_dt = last_tue

    dte = max(0, (expiry_dt.date() - base_date.date()).days)
    formatted_date = expiry_dt.strftime("%d-%b-%Y").upper()
    label = f"{formatted_date} ({kind} · {dte} DTE)"
    return {
        "date": formatted_date,
        "datetime": expiry_dt,
        "dte": dte,
        "kind": kind,
        "label": label,
    }


def evaluate_timewise_profit_metrics(setup, current_live_quote=None):
    """
    Computes real-time profit potential, margin ROI %, remaining R:R, 
    and progress to target for dynamic timewise prioritization.
    Prioritizes setups that offer the highest profit at the exact execution second.
    """
    sym = setup.get("symbol", "")
    inst_type = setup.get("instrument_type", "EQUITY")
    side = setup.get("side", "BUY")

    if current_live_quote and current_live_quote.get("lastPrice"):
        raw_spot = float(current_live_quote["lastPrice"])
        if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
            current_price = PaperTradingSession._calculate_option_current_price(setup, raw_spot)
        else:
            current_price = raw_spot
    else:
        current_price = float(setup.get("entry_price", 0.0))

    tp = float(setup.get("target_price", 0.0))
    sl = float(setup.get("stop_loss", 0.0))
    breakout_level = float(setup.get("breakout_level") or current_price)

    if side == "BUY":
        remaining_profit_points = max(0.0, tp - current_price)
        current_risk_points = max(0.5, current_price - sl)
        total_move = max(0.5, tp - breakout_level)
        consumed_move = max(0.0, current_price - breakout_level)
    else:
        remaining_profit_points = max(0.0, current_price - tp)
        current_risk_points = max(0.5, sl - current_price)
        total_move = max(0.5, breakout_level - tp)
        consumed_move = max(0.0, breakout_level - current_price)

    progress_pct = round((consumed_move / total_move) * 100, 1) if total_move > 0 else 0.0
    effective_rr = round(remaining_profit_points / current_risk_points, 2) if current_risk_points > 0 else 0.0
    price_gain_pct = round((remaining_profit_points / max(current_price, 0.01)) * 100, 2)

    if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
        margin_roi_pct = max(-100.0, min(float(price_gain_pct), 300.0))
    elif "FUTURE" in inst_type:
        margin_roi_pct = max(-100.0, min(round(price_gain_pct * 10.0, 2), 500.0))
    else:
        margin_roi_pct = max(-100.0, min(round(price_gain_pct * 5.0, 2), 300.0))

    is_stopped_out = (current_price <= sl) if side == "BUY" else (current_price >= sl)
    is_exhausted = (progress_pct >= 50.0) or (effective_rr < 1.15) or (remaining_profit_points <= 0) or is_stopped_out
    base_confidence = float(setup.get("confidence_score", 80))
    if is_stopped_out:
        timewise_score = 0.0
    elif is_exhausted:
        timewise_score = round(base_confidence * 0.15 * max(effective_rr, 0.1), 2)
    else:
        roi_multiplier = 1.0 + min(margin_roi_pct / 100.0, 2.0)
        timewise_score = round(base_confidence * effective_rr * roi_multiplier, 2)

    return {
        "current_price": round(current_price, 2),
        "remaining_profit_points": round(remaining_profit_points, 2),
        "profit_potential_pct": price_gain_pct,
        "margin_roi_pct": margin_roi_pct,
        "remaining_rr": effective_rr,
        "progress_pct": progress_pct,
        "is_exhausted": is_exhausted,
        "is_stopped_out": is_stopped_out,
        "timewise_profit_score": timewise_score,
    }


_VALID_PROFILE_NAME = re.compile(r"[\w .@-]{1,64}")
TEST_PROFILE_PREFIXES = (
    "UnitTest_", "E2E_", "CC_", "AutoTradeLiveCheck", "RestApi_", "Persistence_",
    "fullflow", "Full Flow Trader (dupname", "dash_full", "ApiUser", "Race Tester (race",
    "TestManualTrader", "AutoTester",
)
OPTION_INSTRUMENT_TYPES = ("INDEX_OPTIONS", "STOCK_OPTIONS")
LEADERBOARD_PERIODS = ("today", "week", "month", "all")


def _is_test_profile(user_name):
    return str(user_name or "").startswith(TEST_PROFILE_PREFIXES)


def _parse_ist_date(value):
    """Parses the date part of expiry / entry / exit strings stored on positions and trades."""
    if not value:
        return None
    date_part = str(value).strip().split(" ")[0].title()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(date_part, fmt).date()
        except ValueError:
            continue
    return None


def _is_intraday_position(pos):
    return (
        pos.get("is_intraday", True)
        and (pos.get("holding_duration_mins", 15) or 15) <= 375
        and pos.get("product_type") != "CNC"
    )


def _completed_volume_ratio(candles, now=None):
    """Volume of the last COMPLETED 15m candle relative to the prior 20; None if the feed has no volume."""
    now = time.time() if now is None else now
    done = candles[:-1] if candles and int(candles[-1]["t"]) / 1000 + 900 > now else candles
    prior = [float(c.get("v") or 0) for c in done[-21:-1]]
    average = sum(prior) / len(prior) if prior else 0
    return float(done[-1].get("v") or 0) / average if average > 0 else None


def _is_fresh_nse_quote(quote, max_age_seconds=180):
    if not isinstance(quote, dict):
        return False
    source = quote.get("source")
    allowed_sources = (
        "NSE", "NSE Official Live", "Groww NSE Live",
        "ZERODHA_KITE", "ANGEL_ONE", "DHAN", "UPSTOX",
        "GROWW", "KOTAK_NEO", "FYERS", "SHOONYA",
    )
    if source and source not in allowed_sources:
        return False
    try:
        price = float(quote.get("lastPrice") or 0.0)
        fetched_at = float(quote.get("fetched_at", time.time()))
        exchange_timestamp = float(quote.get("exchange_timestamp", fetched_at))
    except (TypeError, ValueError):
        return False
    if price <= 0:
        return False
    now = time.time()
    return (
        0 <= now - fetched_at <= max_age_seconds
        and (exchange_timestamp <= 0 or 0 <= now - exchange_timestamp <= max(max_age_seconds, 86400))
    )


def _ema(values, period):
    if len(values) < period:
        return []
    multiplier = 2.0 / (period + 1)
    result = [sum(values[:period]) / period]
    for value in values[period:]:
        result.append((value * multiplier) + (result[-1] * (1.0 - multiplier)))
    return result


def _atr(candles, period=14):
    if len(candles) <= period:
        return None
    true_ranges = []
    for index in range(1, len(candles)):
        current = candles[index]
        previous_close = float(candles[index - 1]["c"])
        true_ranges.append(max(
            float(current["h"]) - float(current["l"]),
            abs(float(current["h"]) - previous_close),
            abs(float(current["l"]) - previous_close),
        ))
    return sum(true_ranges[-period:]) / period


def _session_vwap(candles):
    session_date = datetime.fromtimestamp(
        int(candles[-1]["t"]) / 1000, timezone.utc
    ).astimezone(timezone(timedelta(hours=5, minutes=30))).date()
    session_candles = []
    for candle in candles:
        candle_date = datetime.fromtimestamp(
            int(candle["t"]) / 1000, timezone.utc
        ).astimezone(timezone(timedelta(hours=5, minutes=30))).date()
        if candle_date == session_date:
            session_candles.append(candle)
    volume_sum = sum(float(candle.get("v") or 0) for candle in session_candles)
    if volume_sum <= 0:
        if not session_candles:
            return None
        # For index instruments (e.g. NIFTY 50, BANK NIFTY) where Yahoo Finance provides no traded volume,
        # compute the session average typical price (H + L + C) / 3 as the session benchmark price.
        return sum(
            ((float(c["h"]) + float(c["l"]) + float(c["c"])) / 3) for c in session_candles
        ) / len(session_candles)
    return sum(
        ((float(candle["h"]) + float(candle["l"]) + float(candle["c"])) / 3)
        * float(candle.get("v") or 0)
        for candle in session_candles
    ) / volume_sum


def _rsi(closes, period=14):
    """Calculates Relative Strength Index (RSI) over the given period."""
    if not closes or len(closes) <= period:
        return 50.0
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [d if d > 0 else 0.0 for d in deltas]
    losses = [-d if d < 0 else 0.0 for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)




DATASTORE_FILE = os.getenv("FINGROWW_PAPER_DATASTORE_PATH") or (
    os.path.join(tempfile.gettempdir(), "paper_datastore.json") if os.getenv("VERCEL")
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_datastore.json")
)

def load_datastore_from_disk():
    """Restores persistent sessions, profiles, positions, and trades from disk."""
    try:
        if os.path.exists(DATASTORE_FILE):
            with open(DATASTORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "sessions": data.get("sessions", {}),
                        "profiles": data.get("profiles", {}),
                        "positions": data.get("positions", {}),
                        "trades": data.get("trades", {}),
                    }
    except Exception:
        pass
    return {"sessions": {}, "profiles": {}, "positions": {}, "trades": {}}

_DATASTORE_LOCK = threading.RLock()


def save_datastore_to_disk(datastore):
    """Safely writes datastore to disk using a thread-safe atomic rename operation."""
    with _DATASTORE_LOCK:
        tmp_file = f"{DATASTORE_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            snapshot = json.dumps(datastore, separators=(",", ":"))
            with open(tmp_file, "w", encoding="utf-8") as f:
                f.write(snapshot)
            for attempt in range(3):
                try:
                    os.replace(tmp_file, DATASTORE_FILE)
                    break
                except OSError:
                    if attempt == 2:
                        raise
                    time.sleep(0.05)
        except Exception as exc:
            logger.warning("Could not write paper datastore to %s: %s", DATASTORE_FILE, exc)
            try:
                if os.path.exists(tmp_file):
                    os.remove(tmp_file)
            except OSError:
                pass


LOCAL_USER_DATASTORE = load_datastore_from_disk()
if "sessions" not in LOCAL_USER_DATASTORE:
    LOCAL_USER_DATASTORE["sessions"] = {}
if "profiles" not in LOCAL_USER_DATASTORE:
    LOCAL_USER_DATASTORE["profiles"] = {}
if "positions" not in LOCAL_USER_DATASTORE:
    LOCAL_USER_DATASTORE["positions"] = {}
if "trades" not in LOCAL_USER_DATASTORE:
    LOCAL_USER_DATASTORE["trades"] = {}

# The JSON datastore holds every profile, so rewriting it on every save (each tick, per profile)
# cost megabytes of I/O per second. Writes are now coalesced: at most one every 30s, plus at exit.
DATASTORE_FLUSH_INTERVAL_SECS = 30.0
_datastore_flush_state = {"last_flush": 0.0, "dirty": False}


def request_datastore_flush(force=False):
    """Marks the disk datastore dirty and writes it if forced or the flush interval has elapsed."""
    with _DATASTORE_LOCK:
        _datastore_flush_state["dirty"] = True
        now = time.time()
        if not force and now - _datastore_flush_state["last_flush"] < DATASTORE_FLUSH_INTERVAL_SECS:
            return False
        save_datastore_to_disk(LOCAL_USER_DATASTORE)
        _datastore_flush_state.update({"last_flush": now, "dirty": False})
        return True


def flush_datastore_if_dirty():
    with _DATASTORE_LOCK:
        if _datastore_flush_state["dirty"] and time.time() - _datastore_flush_state["last_flush"] >= DATASTORE_FLUSH_INTERVAL_SECS:
            return request_datastore_flush(force=True)
    return False


atexit.register(lambda: request_datastore_flush(force=True) if _datastore_flush_state["dirty"] else None)

# Only the most recent trades stay embedded in the session document; the full history lives in
# the per-trade stores (MongoDB `paper_trades`, SQLite `paper_trades_history`, datastore "trades").
SESSION_DOC_RECENT_TRADES = 100

# Daily drawdown at which new entries lock. Real-broker trading keeps the tight limit.
DEFAULT_MAX_DAILY_DD_PCT = 15.0
REAL_MODE_MAX_DAILY_DD_PCT = 5.0
LEGACY_MAX_DAILY_DD_PCT = 5.0  # old default saved in existing profiles

# Intraday entry rules, chosen by replaying the live signal code over 56 sessions of real 15m
# candles (Sep-Dec 2026). They cut the average loss per trade roughly in half; they do NOT make
# the strategy profitable, so re-measure before trusting it with real money.
ATR_STOP_MULTIPLE = 3.0      # was 1.5: charges + slippage were ~0.25R per trade on tight stops
MIN_STOP_PCT = 0.008         # floor as a fraction of price (indices: half of this)
MIN_VOLUME_RATIO = 1.5       # last completed 15m candle vs. average of the previous 20

# Reported by /api/v2/health so a paper engine that stops reaching Atlas is visible.
PAPER_DB_STATUS = {"connected": False, "last_write": None, "error": None}


logger = logging.getLogger(__name__)


def _session_locked(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._state_lock:
            return method(self, *args, **kwargs)
    return wrapped


def _paper_db_path():
    if os.getenv("VERCEL"):
        return os.path.join(tempfile.gettempdir(), "paper_trading.db")
    return os.getenv(
        "FINGROWW_PAPER_DB_PATH",
        os.path.join(os.path.dirname(__file__), "data", "paper_trading.db"),
    )


def _connect_paper_db():
    db_path = _paper_db_path()
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_user_data (
            user_name TEXT PRIMARY KEY,
            session_json TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_trades_history (
            trade_id TEXT PRIMARY KEY,
            user_name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            entry_price REAL NOT NULL,
            exit_price REAL NOT NULL,
            gross_pnl REAL NOT NULL,
            net_pnl REAL NOT NULL,
            return_pct REAL NOT NULL,
            entry_time TEXT NOT NULL,
            exit_time TEXT NOT NULL,
            exit_reason TEXT NOT NULL,
            strategy TEXT NOT NULL,
            instrument_type TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_trades_user ON paper_trades_history(user_name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_trades_symbol ON paper_trades_history(symbol)")
    # Migration: full trade record so the complete history can be restored from SQLite alone
    cols = {row[1] for row in conn.execute("PRAGMA table_info(paper_trades_history)")}
    if "trade_json" not in cols:
        conn.execute("ALTER TABLE paper_trades_history ADD COLUMN trade_json TEXT")
    return conn


def _load_local_paper_record(user_name):
    with closing(_connect_paper_db()) as conn:
        with conn:
            row = conn.execute(
                "SELECT session_json, profile_json FROM paper_user_data WHERE user_name = ?",
                (user_name,),
            ).fetchone()
    if not row:
        return None
    return {"session": json.loads(row[0]), "profile": json.loads(row[1])}


def _load_local_trade_history(user_name):
    """Full trade records stored in SQLite for one profile."""
    with closing(_connect_paper_db()) as conn:
        rows = conn.execute(
            "SELECT trade_json FROM paper_trades_history WHERE user_name = ? AND trade_json IS NOT NULL",
            (user_name,),
        ).fetchall()
    trades = []
    for (raw,) in rows:
        try:
            trades.append(json.loads(raw))
        except (TypeError, ValueError):
            continue
    return trades


def _purge_local_trade_history(user_name):
    with closing(_connect_paper_db()) as conn:
        with conn:
            conn.execute("DELETE FROM paper_trades_history WHERE user_name = ?", (user_name,))


def _save_local_paper_record(user_name, session_doc, profile_doc, trades_to_store=None):
    """
    Saves the (bounded) session/profile documents and, in the SAME transaction, the given closed
    trades as full records, so trimming the session document can never lose history.
    trades_to_store=None (older callers) stores the trades embedded in session_doc.
    """
    if trades_to_store is None:
        trades_to_store = session_doc.get("closed_trades") or []
    with closing(_connect_paper_db()) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO paper_user_data (user_name, session_json, profile_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_name) DO UPDATE SET
                    session_json = excluded.session_json,
                    profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at
                """,
                (
                    user_name,
                    json.dumps(session_doc, separators=(",", ":")),
                    json.dumps(profile_doc, separators=(",", ":")),
                    get_ist_str(),
                ),
            )
            # Record new closed trades (full JSON) in the durable per-trade history table
            if trades_to_store:
                trade_records = []
                for t in trades_to_store:
                    tid = t.get("trade_id")
                    if tid:
                        trade_records.append((
                            tid,
                            user_name,
                            t.get("symbol") or "",
                            t.get("side") or "BUY",
                            int(t.get("quantity") or 0),
                            float(t.get("entry_price") or 0.0),
                            float(t.get("exit_price") or 0.0),
                            float(t.get("gross_pnl") or 0.0),
                            float(t.get("net_pnl") or 0.0),
                            float(t.get("return_pct") or 0.0),
                            str(t.get("entry_time") or ""),
                            str(t.get("exit_time") or ""),
                            str(t.get("exit_reason") or ""),
                            str(t.get("strategy") or ""),
                            str(t.get("instrument_type") or "EQUITY"),
                            json.dumps(t, separators=(",", ":"), default=str),
                        ))
                # Upsert so rows written by the old code (summary columns only) get their full JSON backfilled
                conn.executemany(
                    """
                    INSERT INTO paper_trades_history (
                        trade_id, user_name, symbol, side, quantity,
                        entry_price, exit_price, gross_pnl, net_pnl, return_pct,
                        entry_time, exit_time, exit_reason, strategy, instrument_type, trade_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(trade_id) DO UPDATE SET
                        user_name = excluded.user_name,
                        trade_json = excluded.trade_json
                    """,
                    trade_records
                )


def _load_local_paper_profiles():
    with closing(_connect_paper_db()) as conn:
        with conn:
            rows = conn.execute(
                "SELECT profile_json FROM paper_user_data ORDER BY user_name"
            ).fetchall()
    return [json.loads(row[0]) for row in rows]


def _document_updated_at(document):
    return str(document.get("last_updated") or document.get("last_active") or "")


def send_telegram_alert(message: str, config: dict | None = None):
    """Sends asynchronous telegram alert if configured in session or environment."""
    cfg = config or {}
    bot_token = cfg.get("telegram_bot_token") or os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = cfg.get("telegram_chat_id") or os.getenv("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        return False

    def _sender():
        try:
            import urllib.request
            import urllib.parse
            url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
            data = urllib.parse.urlencode({
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true"
            }).encode("utf-8")
            req = urllib.request.Request(url, data=data, headers={"User-Agent": "FinGroww-Bot/1.0"})
            with urllib.request.urlopen(req, timeout=5):
                pass
        except Exception as exc:
            logger.debug("Telegram alert delivery skipped: %s", exc)

    threading.Thread(target=_sender, daemon=True).start()
    return True


# Classes live in paper_engine/; re-exported here so existing imports keep working.
from paper_engine.costs import PaperTradeCostModel  # noqa: E402,F401
from paper_engine.session import PaperTradingSession  # noqa: E402,F401
from paper_engine.engine import PaperTradingEngine  # noqa: E402,F401
from paper_engine.manager import MultiUserPaperSessionManager  # noqa: E402,F401
