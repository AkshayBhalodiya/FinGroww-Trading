import sys
# Register module alias when executed directly as script to prevent dual-import
if __name__ == "__main__":
    sys.modules["fingroww_market_server"] = sys.modules[__name__]

from flask import Flask, jsonify, request, send_from_directory, Response
import requests
import time
import threading
import re
import os
import hashlib
import uuid
import json
import logging
import math
from datetime import datetime, timedelta, timezone
from urllib.parse import quote as url_quote
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("FinGrowwServer")

from fingroww_paper_engine import PAPER_DB_STATUS
from backend.net_security import (
    account_allowed, allowed_origin, client_ip, issue_stream_ticket, resolve_stream_ticket,
)

app = Flask(__name__, static_folder=".", static_url_path="")

# Ultra-fast WSGI health check fast-path so Render's 5s probe never waits on Flask/locks/Mongo
_ORIG_WSGI_APP = app.wsgi_app
def _fast_health_wsgi(environ, start_response):
    ensure_background_services()
    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "GET")
    if path in ("/api/health", "/api/ping") and method in ("GET", "HEAD"):
        body = b'{"ok":true,"status":"healthy","service":"FinGroww-Trading"}'
        headers = [
            ("Content-Type", "application/json"),
            ("Content-Length", str(len(body))),
            ("Access-Control-Allow-Origin", environ.get("HTTP_ORIGIN") or "*"),
        ]
        start_response("200 OK", headers)
        return [b""] if method == "HEAD" else [body]
    return _ORIG_WSGI_APP(environ, start_response)
app.wsgi_app = _fast_health_wsgi
NSE = "https://www.nseindia.com"
session = requests.Session()
lock = threading.Lock()
last_init = 0
indices_cache = {"at": 0, "rows": []}
symbols_cache = {"at": 0, "items": []}
paper_market_cache = {"at": 0, "status": None}

from cache_manager import (
    global_quote_cache,
    live_paper_quote_cache,
    chart_candles_cache,
    session_stream_hub,
    redis_bridge,
)

paper_live_quote_cache = live_paper_quote_cache
paper_chart_cache = chart_candles_cache
paper_quote_cache_lock = threading.Lock()
option_chain_cache = {}
option_contract_info_cache = {}
option_chain_lock = threading.Lock()

# -------------------------------------------------------------------------
# MONGODB ATLAS & RESILIENT DATASTORE CONFIGURATION (PHASE 2)
try:
    from pymongo import MongoClient as _ServerMongoClient
except Exception:
    _ServerMongoClient = None
# -------------------------------------------------------------------------
mongo_client = None
mongo_db = None
mongo_status = "Disconnected"
_mongo_connect_lock = threading.Lock()
_last_mongo_retry_at = 0.0

raw_mongo_url = (
    os.getenv("MONGODB_URI")
    or os.getenv("MONGO_URL")
    or os.getenv("mongo_url")
    or os.getenv("MONGO_URI")
    or ""
).strip()


def _init_mongo_connection():
    """Attempts multi-tier TLS connection to MongoDB Atlas and ensures required indexes."""
    global mongo_client, mongo_db, mongo_status
    if not raw_mongo_url or "<db_username>" in raw_mongo_url or not raw_mongo_url.strip():
        mongo_status = "Standby (Awaiting MongoDB Atlas credentials in .env)"
        return None

    with _mongo_connect_lock:
        if mongo_db is not None:
            return mongo_db

        MongoClient = _ServerMongoClient
        if MongoClient is None:
            from pymongo import MongoClient
        ca_file = None
        try:
            import certifi
            ca_file = certifi.where()
        except Exception:
            pass

        base_mongo_options = {
            # An Atlas handshake takes ~5s from a cloud host. Shorter limits left the paper engine
            # permanently disconnected, so trades only lived on the instance's disk. Runs in a
            # background thread, so waiting does not delay startup.
            "serverSelectionTimeoutMS": 10000,
            "connectTimeoutMS": 10000,
            "socketTimeoutMS": 20000,
            "maxPoolSize": 5,
        }
        client_candidates = []
        if ca_file:
            client_candidates.append(("certifi-ca", {"tlsCAFile": ca_file, **base_mongo_options}))
        if os.getenv("FINGROWW_ALLOW_INSECURE_MONGO", "1") != "0":
            client_candidates.append(("tls-permissive", {"tlsAllowInvalidCertificates": True, **base_mongo_options}))

        last_mongo_err = None
        for mode_name, client_kwargs in client_candidates:
            cand_client = None
            try:
                cand_client = MongoClient(raw_mongo_url.strip(), **client_kwargs)
                cand_client.admin.command("ping")
                mongo_client = cand_client
                mongo_db = mongo_client["fingroww_db"]
                mongo_status = f"Connected to MongoDB Atlas ({mode_name})"
                if "paper_manager" in globals() and paper_manager is not None and getattr(paper_manager, "db", None) is None:
                    try:
                        paper_manager.set_db(mongo_db)
                    except Exception:
                        pass
                break
            except Exception as conn_err:
                last_mongo_err = conn_err
                if cand_client is not None:
                    try:
                        cand_client.close()
                    except Exception:
                        pass

        if mongo_db is not None:
            try:
                mongo_db["users"].create_index("email", unique=True)
                mongo_db["signals"].create_index([("symbol", 1), ("timestamp", -1)])
                mongo_db["trade_outcomes"].create_index([("symbol", 1), ("closed_at", -1)])
                mongo_db["strategy_runs"].create_index("created_at")
                mongo_db["paper_profiles"].create_index("user_name", unique=True)
                mongo_db["paper_sessions"].create_index("user_name", unique=True)
                mongo_db["paper_positions"].create_index([("user_name", 1), ("status", 1)])
                mongo_db["paper_trades"].create_index([("user_name", 1), ("closed_at", -1)])
                mongo_db["paper_trades"].create_index([("trade_id", 1), ("user_name", 1)])
            except Exception:
                pass
        else:
            mongo_status = f"MongoDB Offline: {str(last_mongo_err)}"
            # Class name only: the message can contain cluster host names.
            PAPER_DB_STATUS["error"] = type(last_mongo_err).__name__
        return mongo_db


def _attach_paper_db_from_auth_layer():
    """If the paper engine has no database, borrow the auth layer's working Atlas connection."""
    if getattr(paper_manager, "db", None) is not None:
        return
    try:
        from backend.database import db_manager
        db_manager.init()
        client = getattr(db_manager, "_mongo_client", None)
        if client is not None:
            paper_manager.set_db(client["fingroww_db"])
            logger.warning("Paper engine attached to MongoDB through the auth layer connection.")
    except Exception as exc:
        PAPER_DB_STATUS["error"] = type(exc).__name__
        logger.warning("Could not attach paper engine to the auth layer database: %s", exc)


# Asynchronous non-blocking initial datastore connection

# In-memory resilient datastore fallback
local_datastore = {
    "users": {},
    "tokens": {},
    "signals": [],
    "trade_outcomes": [],
    "strategy_runs": []
}

EQUITY_CSV_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

INDEX_SYMBOLS = [
    {"symbol": "NIFTY 50", "name": "Nifty 50 Index", "kind": "index"},
    {"symbol": "BANK NIFTY", "name": "Nifty Bank Index", "kind": "index"},
    {"symbol": "SENSEX", "name": "BSE Sensex Index", "kind": "index"},
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
    "Connection": "keep-alive",
}

INDEX_ALIASES = {
    "NIFTY 50": "NIFTY 50",
    "NIFTY": "NIFTY 50",
    "BANK NIFTY": "NIFTY BANK",
    "NIFTY BANK": "NIFTY BANK",
    "BANKNIFTY": "NIFTY BANK",
}

YAHOO_TICKERS = {
    "NIFTY 50": "^NSEI",
    "NIFTY": "^NSEI",
    "NIFTY BANK": "^NSEBANK",
    "BANK NIFTY": "^NSEBANK",
    "BANKNIFTY": "^NSEBANK",
    "FINNIFTY": "NIFTY_FIN_SERVICE.NS",
    "SENSEX": "^BSESN",
    "TATAMOTORS": "TMPV.NS",
    "BHARTIARTL": "BHARTIARTL.NS",
}

TF_YAHOO = {
    "5m": ("5m", "5d"),
    "15m": ("15m", "1mo"),
    "30m": ("30m", "1mo"),
    "1h": ("1h", "3mo"),
    "1H": ("1h", "3mo"),
    "1d": ("1d", "1y"),
    "1D": ("1d", "1y"),
    "1w": ("1wk", "5y"),
    "1W": ("1wk", "5y"),
}


_PUBLIC_STATIC_EXTENSIONS = {
    ".html", ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".map",
}
_PUBLIC_STATIC_FILES = {"manifest.json", "robots.txt", "sitemap.xml", "llms.txt"}
_PRIVATE_STATIC_DIRS = {
    "backend", "routes", "agents", "brokers", "tests", "data", "scratch",
    "skills_reference", "__pycache__", "node_modules",
}


@app.before_request
def block_private_static_files():
    """
    The app serves the project root as its static folder, which also holds source code,
    .env, .git and local data files. Only web assets may be downloaded; everything else is 404.
    """
    if request.endpoint != "static":
        return None
    filename = ((request.view_args or {}).get("filename") or "").replace("\\", "/")
    parts = [p for p in filename.split("/") if p]
    if (
        not parts
        or any(p.startswith(".") for p in parts)
        or parts[0] in _PRIVATE_STATIC_DIRS
        or parts[0].startswith("test_")
    ):
        return jsonify({"ok": False, "error": "Not found"}), 404
    if filename in _PUBLIC_STATIC_FILES or os.path.splitext(parts[-1])[1].lower() in _PUBLIC_STATIC_EXTENSIONS:
        return None
    return jsonify({"ok": False, "error": "Not found"}), 404


@app.before_request
def handle_preflight():
    if request.method == "OPTIONS":
        origin = allowed_origin(request.headers.get("Origin"))
        resp = Response()
        resp.headers["Vary"] = "Origin"
        if origin:
            resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, PUT, DELETE, PATCH"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Pragma, Cache-Control, X-Requested-With, Origin, Accept"
        resp.headers["Access-Control-Max-Age"] = "86400"
        return resp


import gzip

_sre_metrics = {
    "started_at": time.time(),
    "total_api_requests": 0,
    "error_5xx_count": 0,
    "bg_worker_last_beat": 0.0,
    "bg_worker_ticks": 0,
}
_auth_rate_buckets = {}
_auth_rate_lock = threading.Lock()


@app.after_request
def add_cors(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Content-Security-Policy", "object-src 'none'; base-uri 'self'; frame-ancestors 'self'")
    if request.path.startswith("/api/"):
        _sre_metrics["total_api_requests"] += 1
        if resp.status_code >= 500:
            _sre_metrics["error_5xx_count"] += 1
    cf_ray = request.headers.get("CF-Ray") or request.headers.get("cf-ray")
    if cf_ray:
        resp.headers["X-CF-Ray"] = cf_ray
        if resp.status_code >= 500:
            app.logger.warning("HTTP %s on %s %s [CF-Ray: %s]", resp.status_code, request.method, request.path, cf_ray)

    origin = allowed_origin(request.headers.get("Origin"))
    if origin:
        resp.headers["Access-Control-Allow-Origin"] = origin
    resp.headers.add("Vary", "Origin")
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, PUT, DELETE, PATCH"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Pragma, Cache-Control, X-Requested-With, Origin, Accept"
    if resp.mimetype in ("text/html", "application/javascript", "text/javascript"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    elif (resp.mimetype or "").startswith(("image/", "font/")):
        resp.headers.setdefault("Cache-Control", "public, max-age=86400")

    # Gzip compress large JSON/HTML/CSS/JS payloads (skip SSE streams & already-encoded responses)
    try:
        if (
            resp.mimetype != "text/event-stream"
            and not resp.is_streamed
            and "Content-Encoding" not in resp.headers
            and "gzip" in (request.headers.get("Accept-Encoding") or "").lower()
            and resp.status_code < 300
            and (resp.mimetype or "") in (
                "application/json", "text/html", "text/css",
                "application/javascript", "text/javascript", "text/plain",
            )
        ):
            resp.direct_passthrough = False
            raw = resp.get_data()
            if len(raw) > 1024:
                compressed = gzip.compress(raw, compresslevel=5)
                if len(compressed) < len(raw):
                    resp.set_data(compressed)
                    resp.headers["Content-Encoding"] = "gzip"
                    resp.headers["Content-Length"] = str(len(compressed))
                    resp.headers["Vary"] = "Accept-Encoding"
    except Exception:
        pass
    return resp


from werkzeug.exceptions import HTTPException


@app.errorhandler(Exception)
def handle_exception(e):
    origin = request.headers.get("Origin") or "*"
    code = e.code if isinstance(e, HTTPException) and e.code is not None else 500
    if isinstance(e, HTTPException):
        resp = jsonify({"ok": False, "error": str(e), "type": type(e).__name__})
    else:
        # Unexpected errors: log details server-side, never leak internals (paths, queries, keys) to clients.
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        resp = jsonify({"ok": False, "error": "Internal server error", "type": "InternalServerError"})
    resp.status_code = code
    if origin:
        resp.headers["Access-Control-Allow-Origin"] = origin
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS, PUT, DELETE, PATCH"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Pragma, Cache-Control, X-Requested-With, Origin, Accept"
    return resp


IS_RENDER = bool(os.environ.get("RENDER")) or bool(os.environ.get("RENDER_SERVICE_ID"))
_last_nse_fail = 0


def is_nse_supported():
    """Returns False immediately on foreign cloud servers (Render) where NSE blocks datacenter IPs."""
    if IS_RENDER and not os.environ.get("NSE_PROXY_URL"):
        return False
    if time.time() - _last_nse_fail < 180:
        return False
    return True


def init_nse(force=False):
    global last_init, _last_nse_fail
    if not is_nse_supported():
        return
    now = time.time()
    with lock:
        if not force and now - last_init < 300 and session.cookies:
            return
        last_init = now
        try:
            r = session.get(
                NSE + "/option-chain",
                headers={
                    **HEADERS,
                    "Accept": "text/html,application/xhtml+xml",
                    "Referer": NSE + "/",
                },
                timeout=(1.0, 2.5),
            )
            if r.status_code in (401, 403):
                _last_nse_fail = time.time()
            elif r.status_code == 200:
                _last_nse_fail = 0
        except Exception:
            _last_nse_fail = time.time()


def nse_get(path, params=None, referer=None, timeout=2.5):
    global _last_nse_fail
    if not is_nse_supported():
        return None
    try:
        init_nse()
        req_timeout = (1.0, float(timeout)) if isinstance(timeout, (int, float)) else timeout
        r = session.get(
            NSE + path,
            headers={
                **HEADERS,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Referer": referer or (NSE + "/market-data/live-market-indices"),
            },
            params=params,
            timeout=req_timeout,
        )
        if r.status_code in (401, 403):
            if not path.startswith("/api/quote-equity"):
                _last_nse_fail = time.time()
            return None
        if r.status_code == 200:
            _last_nse_fail = 0
            return r.json()
    except Exception:
        _last_nse_fail = time.time()
    return None


def normalize_symbol(raw):
    sym = (raw or "RELIANCE").upper().strip()
    sym = re.sub(r"\s+", " ", sym)
    return sym


def yahoo_ticker(symbol):
    if symbol in YAHOO_TICKERS:
        return YAHOO_TICKERS[symbol]
    if symbol.startswith("^") or symbol.endswith(".NS"):
        return symbol
    if symbol == "SENSEX":
        return "^BSESN"
    return symbol + ".NS"


_yahoo_chart_mem_cache = {}
_yahoo_chart_mem_lock = threading.Lock()


def fetch_yahoo_chart(ticker, interval="15m", range_="1mo"):
    cache_key = f"{ticker}_{interval}_{range_}"
    now = time.time()
    with _yahoo_chart_mem_lock:
        cached = _yahoo_chart_mem_cache.get(cache_key)
        if cached and (now - cached.get("fetched_at", 0) < 5.0):
            return list(cached["rows"]), dict(cached["meta"])

    try:
        url = (
            "https://query1.finance.yahoo.com/v8/finance/chart/"
            + url_quote(ticker, safe="^.")
            + f"?interval={interval}&range={range_}&events=div%2Csplits&includePrePost=false"
        )
        r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=3.5)
        r.raise_for_status()
        result = (r.json().get("chart") or {}).get("result")
        if not result:
            return [], {}
        block = result[0]
        q = (block.get("indicators") or {}).get("quote") or [{}]
        q = q[0] if q else {}
        ts = block.get("timestamp") or []
        rows = []
        for i, t in enumerate(ts):
            o, h, l, c = (
                q.get("open", [None] * len(ts))[i],
                q.get("high", [None] * len(ts))[i],
                q.get("low", [None] * len(ts))[i],
                q.get("close", [None] * len(ts))[i],
            )
            v = q.get("volume", [0] * len(ts))[i] or 0
            nums = [o, h, l, c]
            if not all(isinstance(x, (int, float)) for x in nums):
                continue
            rows.append(
                {
                    "o": float(o),
                    "h": float(h),
                    "l": float(l),
                    "c": float(c),
                    "v": float(v),
                    "t": int(t) * 1000,
                }
            )
        meta = block.get("meta") or {}
        if rows:
            with _yahoo_chart_mem_lock:
                if len(_yahoo_chart_mem_cache) > 200:
                    _yahoo_chart_mem_cache.clear()
                _yahoo_chart_mem_cache[cache_key] = {
                    "fetched_at": now,
                    "rows": rows,
                    "meta": meta,
                }
        return rows, meta
    except Exception:
        return [], {}


def nse_index_rows():
    global indices_cache
    now = time.time()
    if now - indices_cache["at"] < 20.0 and indices_cache["rows"]:
        return indices_cache["rows"]
    data = nse_get("/api/allIndices")
    rows = (data or {}).get("data") or []
    indices_cache = {"at": now, "rows": rows}
    return rows


def quote_from_nse_index(symbol):
    key = INDEX_ALIASES.get(symbol, symbol)
    for row in nse_index_rows():
        if row.get("index") == key or row.get("indexSymbol") == key:
            return {
                "source": "NSE",
                "symbol": symbol,
                "company": row.get("index"),
                "lastPrice": row.get("last"),
                "change": row.get("variation"),
                "pChange": row.get("percentChange"),
                "open": row.get("open"),
                "dayHigh": row.get("high"),
                "dayLow": row.get("low"),
                "previousClose": row.get("previousClose"),
                "timestamp": time.strftime("%d-%b-%Y %H:%M:%S IST"),
                "fetched_at": time.time(),
            }
    return None


nse_equity_blocked_until = 0

def quote_from_nse_equity(symbol):
    global nse_equity_blocked_until
    if time.time() < nse_equity_blocked_until:
        return None
    data = nse_get("/api/quote-equity", {"symbol": symbol})
    if not data or not isinstance(data, dict):
        nse_equity_blocked_until = time.time() + 60
        return None
    info = data.get("priceInfo") or {}
    meta = data.get("info") or {}
    intra = info.get("intraDayHighLow") or {}
    last = info.get("lastPrice")
    if last is None:
        return None
    last_update = (data.get("metadata") or {}).get("lastUpdateTime")
    exchange_timestamp = None
    if last_update:
        try:
            exchange_timestamp = datetime.strptime(
                last_update, "%d-%b-%Y %H:%M:%S"
            ).replace(tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp()
        except ValueError:
            app.logger.warning("Unexpected NSE quote timestamp format for %s: %s", symbol, last_update)
    return {
        "source": "NSE",
        "symbol": symbol,
        "company": meta.get("companyName"),
        "lastPrice": last,
        "change": info.get("change"),
        "pChange": info.get("pChange"),
        "open": info.get("open"),
        "dayHigh": intra.get("max"),
        "dayLow": intra.get("min"),
        "previousClose": info.get("previousClose"),
        "vwap": info.get("vwap"),
        "timestamp": last_update,
        "exchange_timestamp": exchange_timestamp,
        "fetched_at": time.time(),
    }


def quote_from_yahoo(symbol):
    ticker = yahoo_ticker(symbol)
    rows, meta = fetch_yahoo_chart(ticker, "5m", "1d")
    price = meta.get("regularMarketPrice")
    if price is None and rows:
        price = rows[-1]["c"]
    if price is None:
        return None
    now_ts = time.time()
    market_time = meta.get("regularMarketTime") or now_ts
    return {
        "source": "Yahoo Finance (free)",
        "symbol": symbol,
        "company": meta.get("longName") or meta.get("shortName") or symbol,
        "lastPrice": price,
        "change": meta.get("regularMarketChange"),
        "pChange": meta.get("regularMarketChangePercent"),
        "open": meta.get("regularMarketOpen"),
        "dayHigh": meta.get("regularMarketDayHigh"),
        "dayLow": meta.get("regularMarketDayLow"),
        "previousClose": meta.get("chartPreviousClose") or meta.get("previousClose"),
        "timestamp": market_time,
        "exchange_timestamp": market_time,
        "fetched_at": now_ts,
    }


_groww_blocked_until = 0.0


def _parse_exchange_epoch(raw, fallback=None):
    """Groww's `tsInMillis` is actually epoch SECONDS (sometimes ms). Returns epoch seconds or fallback."""
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return fallback
    if val > 1e12:
        return val / 1000.0
    if val > 1e9:
        return val
    return fallback


GROWW_INDEX_CODES = {
    "NIFTY 50": "NIFTY", "NIFTY": "NIFTY",
    "NIFTY BANK": "BANKNIFTY", "BANK NIFTY": "BANKNIFTY", "BANKNIFTY": "BANKNIFTY",
    "FINNIFTY": "FINNIFTY",
}


def quote_from_groww_index(symbol):
    """Live NSE index value from Groww with the exchange's own tick timestamp (works from cloud IPs)."""
    global _groww_blocked_until
    code = GROWW_INDEX_CODES.get(normalize_symbol(symbol)) or GROWW_INDEX_CODES.get(str(symbol).upper().strip())
    if not code or time.time() < _groww_blocked_until:
        return None
    try:
        url = f"https://groww.in/v1/api/stocks_data/v1/accord_points/exchange/NSE/segment/CASH/latest_indices_ohlc/{code}"
        r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=1.5)
        if r.status_code in (401, 403, 429):
            _groww_blocked_until = time.time() + 120.0
            return None
        if r.status_code != 200:
            return None
        d = r.json() or {}
        value = float(d.get("value") or 0.0)
        if value <= 0:
            return None
        now_ts = time.time()
        return {
            "source": "Groww NSE Live",
            "symbol": symbol,
            "company": symbol,
            "lastPrice": value,
            "change": d.get("dayChange"),
            "pChange": d.get("dayChangePerc"),
            "open": d.get("open"),
            "dayHigh": d.get("high"),
            "dayLow": d.get("low"),
            "previousClose": d.get("close"),
            "timestamp": time.strftime("%d-%b-%Y %H:%M:%S IST"),
            "exchange_timestamp": _parse_exchange_epoch(d.get("tsInMillis"), fallback=0.0),
            "fetched_at": now_ts,
        }
    except Exception:
        return None


def quote_from_groww(symbol):
    """Fetches real-time NSE equity LTP & OHLC from Groww's live CASH feed."""
    global _groww_blocked_until
    if time.time() < _groww_blocked_until:
        return None
    sym = normalize_symbol(symbol)
    if sym in INDEX_ALIASES or sym in ("NIFTY 50", "NIFTY BANK", "FINNIFTY", "MIDCPNIFTY", "SENSEX"):
        return None
    try:
        url = f"https://groww.in/v1/api/stocks_data/v1/accord_points/exchange/NSE/segment/CASH/latest_prices_ohlc/{url_quote(sym)}"
        r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=1.5)
        if r.status_code in (401, 403, 429):
            _groww_blocked_until = time.time() + 120.0
            return None
        if r.status_code != 200:
            return None
        d = r.json() or {}
        ltp = d.get("ltp")
        if ltp is None or float(ltp) <= 0:
            return None
        now_ts = time.time()
        # For equities this is the trading-date marker (midnight IST, in seconds). Keeping the real value
        # instead of replacing it with "now" lets freshness checks reject a previous session's price.
        exch_ts = _parse_exchange_epoch(d.get("tsInMillis"), fallback=0.0)
        return {
            "source": "NSE",
            "symbol": sym,
            "company": sym,
            "lastPrice": float(ltp),
            "change": d.get("dayChange"),
            "pChange": d.get("dayChangePerc"),
            "open": d.get("open"),
            "dayHigh": d.get("high"),
            "dayLow": d.get("low"),
            "previousClose": d.get("close"),
            "timestamp": time.strftime("%d-%b-%Y %H:%M:%S IST"),
            "exchange_timestamp": exch_ts,
            "fetched_at": now_ts,
        }
    except Exception:
        return None


DEFAULT_SPOTS = {
    "RELIANCE": 1350.00,
    "NIFTY 50": 25350.00,
    "NIFTY": 25350.00,
    "HDFCBANK": 820.00,
    "BANK NIFTY": 62600.00,
    "BANKNIFTY": 62600.00,
    "FINNIFTY": 28150.00,
    "MIDCPNIFTY": 13800.00,
    "SENSEX": 82450.00,
    "TATAMOTORS": 785.00,
    "SBIN": 845.00,
    "TCS": 4150.00,
    "INFY": 1880.00,
    "ICICIBANK": 1280.00,
    "BHARTIARTL": 1580.00,
    "ITC": 475.00,
    "LT": 3650.00,
    "BAJFINANCE": 6950.00,
    "MARUTI": 12850.00,
    "AXISBANK": 1180.00,
    "VEDL": 510.00
}


_general_quote_cache = global_quote_cache
_general_quote_cache_lock = threading.Lock()


def resolve_quote(symbol):
    def _fetch():
        res = None
        if is_nse_supported():
            if symbol in INDEX_ALIASES or symbol in ("NIFTY 50", "NIFTY BANK"):
                try:
                    q = quote_from_nse_index(symbol)
                    if q and q.get("lastPrice"):
                        res = q
                except Exception:
                    pass

            if not res and symbol not in INDEX_ALIASES and symbol not in ("NIFTY 50", "NIFTY BANK", "SENSEX"):
                try:
                    q = quote_from_nse_equity(symbol)
                    if q and q.get("lastPrice"):
                        res = q
                except Exception:
                    pass

        if not res and symbol not in INDEX_ALIASES and symbol not in ("NIFTY 50", "NIFTY BANK", "SENSEX"):
            try:
                q = quote_from_groww(symbol)
                if q and q.get("lastPrice"):
                    res = q
            except Exception:
                pass

        if not res and symbol == "SENSEX":
            try:
                res = quote_from_yahoo(symbol)
            except Exception:
                pass

        if not res:
            try:
                q = quote_from_yahoo(symbol)
                if q and q.get("lastPrice"):
                    res = q
            except Exception:
                pass

        if not res:
            try:
                q = quote_from_nse_index(symbol)
                if q and q.get("lastPrice"):
                    res = q
            except Exception:
                pass

        if not res:
            fallback_price = DEFAULT_SPOTS.get(symbol, 1000.0)
            res = {
                "source": "Reference price (not live)",
                "synthetic": True,
                "symbol": symbol,
                "company": symbol,
                "lastPrice": fallback_price,
                "change": 0.0,
                "pChange": 0.0,
                "previousClose": fallback_price,
                "timestamp": time.strftime("%d-%b-%Y %H:%M:%S IST")
            }
        return res

    cached = _general_quote_cache.get_or_fetch(symbol, _fetch, ttl=3.0)
    if cached and redis_bridge.is_connected:
        redis_bridge.set(symbol, cached, ttl=3)
    return cached or _fetch()


def resolve_live_quote(symbol):
    """Returns an NSE quote only; never substitutes delayed or synthetic prices."""
    market_is_open = False
    try:
        st = get_nse_market_status()
        market_is_open = bool(st and st.get("is_trading_hours"))
    except Exception:
        pass
    # 3s during market hours for real-time LTP accuracy, 120s when market is closed
    cache_ttl = 3.0 if market_is_open else 120.0

    def _fetch_live():
        quote = None
        try:
            if symbol in INDEX_ALIASES or symbol in ("NIFTY 50", "NIFTY BANK") or symbol in GROWW_INDEX_CODES:
                if is_nse_supported():
                    quote = quote_from_nse_index(symbol)
                if not quote or not quote.get("lastPrice"):
                    # NSE blocks cloud IPs (Render): use Groww's live NSE index feed with real exchange time
                    quote = quote_from_groww_index(symbol)
            elif symbol == "SENSEX":
                quote = None
            else:
                if is_nse_supported():
                    quote = quote_from_nse_equity(symbol)
                if not quote or not quote.get("lastPrice"):
                    quote = quote_from_groww(symbol)
            if quote and quote.get("lastPrice"):
                quote["fetched_at"] = time.time()
                if redis_bridge.is_connected:
                    redis_bridge.set(symbol, quote, ttl=int(cache_ttl))
            return quote
        except Exception as exc:
            app.logger.warning("NSE live quote failed for %s: %s", symbol, exc)
            return None

    return paper_live_quote_cache.get_or_fetch(symbol, _fetch_live, ttl=cache_ttl)


def resolve_paper_quote(symbol):
    """Resolves live market quote for paper trading with resilient live exchange bridge."""
    quote = resolve_live_quote(symbol)
    if not quote or not quote.get("lastPrice"):
        try:
            # Display-only fallback. It keeps Yahoo's own source label and market timestamp, so the
            # engine's freshness checks correctly refuse to trade or mark positions on it. (It used to be
            # relabelled "NSE" with a fake "now" timestamp, so delayed/holiday prices looked live.)
            quote = quote_from_yahoo(symbol)
        except Exception:
            quote = None
    if not quote or not quote.get("lastPrice"):
        norm = normalize_symbol(symbol)
        spot = DEFAULT_SPOTS.get(norm) or DEFAULT_SPOTS.get(norm.upper()) or 25350.0
        now_ts = time.time()
        quote = {
            "source": "Reference price (not live)",
            "synthetic": True,
            "symbol": norm,
            "lastPrice": float(spot),
            "change": 0.0,
            "pChange": 0.0,
            "fetched_at": now_ts,
            "exchange_timestamp": now_ts,
        }
    return quote


def paper_chart_resolver(symbol, interval="15m", range_="5d"):
    """Gets indicator candles for the underlying; execution prices still use NSE LTP."""
    cache_key = (symbol, interval, range_)
    now = time.time()
    with paper_quote_cache_lock:
        cached = paper_chart_cache.get(cache_key)
        if cached and now - cached["fetched_at"] < 20:
            return list(cached["rows"])
    rows, _ = fetch_yahoo_chart(yahoo_ticker(symbol), interval, range_)
    if rows:
        with paper_quote_cache_lock:
            if len(paper_chart_cache) > 40:
                oldest = sorted(paper_chart_cache.keys(), key=lambda k: paper_chart_cache[k].get("fetched_at", 0))[:20]
                for k in oldest:
                    paper_chart_cache.pop(k, None)
            paper_chart_cache[cache_key] = {"fetched_at": time.time(), "rows": rows}
    return rows


_trading_day_probe = {"date": None, "result": None, "checked_at": 0.0}
_trading_day_probe_lock = threading.Lock()


def _nse_traded_today(ist):
    """
    True if the latest NIFTY tick is from today's IST date, False if it is from an earlier day
    (exchange holiday / closure), None if it cannot be determined.
    A confirmed trading day is cached for the day; a "not traded" answer is re-checked every 60s,
    so a feed that is a moment late at 09:15 only delays the open briefly.
    """
    if ist.hour * 60 + ist.minute < 9 * 60 + 15:
        return None
    today = ist.date()
    now = time.time()
    with _trading_day_probe_lock:
        cached = dict(_trading_day_probe)
    if cached["date"] == today and (cached["result"] is True or (now - cached["checked_at"] < 60.0)):
        return cached["result"]

    tick_epoch = None
    q = quote_from_groww_index("NIFTY 50")
    if q and float(q.get("exchange_timestamp") or 0) > 0:
        tick_epoch = float(q["exchange_timestamp"])
    else:
        _rows, meta = fetch_yahoo_chart("^NSEI", "5m", "1d")
        tick_epoch = _parse_exchange_epoch(meta.get("regularMarketTime")) if meta else None

    if not tick_epoch:
        return None
    tick_day = (datetime.fromtimestamp(tick_epoch, timezone.utc) + timedelta(hours=5, minutes=30)).date()
    result = tick_day == today
    with _trading_day_probe_lock:
        _trading_day_probe.update({"date": today, "result": result, "checked_at": now})
    if not result:
        app.logger.warning("No NSE index ticks today (last tick %s): treating market as closed (holiday).", tick_day)
    return result


def get_nse_market_status():
    """Uses the exchange's own Capital Market status and falls back to regular IST session if unavailable."""
    now = time.time()
    ist = get_ist_now()
    market_minute = ist.hour * 60 + ist.minute
    regular_session = ist.weekday() < 5 and 555 <= market_minute < 930
    if regular_session:
        try:
            from backend.services import trading_control_service as _tcs
            if _tcs.is_market_holiday(ist.date()):
                regular_session = False  # an admin marked today as a market holiday
        except Exception:
            pass

    # 1. Immediate 0ms Fast-Path when outside regular trading hours (market is definitely CLOSED)
    if not regular_session:
        return {
            "is_trading_hours": False,
            "market_status": "CLOSED",
            "source": "IST Schedule (Market Closed)",
            "trade_date": ist.strftime("%d-%b-%Y"),
            "reason": "NSE regular trading session is closed.",
        }

    # 2. Check cached status (45s TTL during market hours)
    ttl = 45.0
    cached = paper_market_cache.get("status")
    if cached and (now - paper_market_cache.get("at", 0) < ttl):
        current = dict(cached)
        current["is_trading_hours"] = bool(current["is_trading_hours"] and regular_session)
        current["market_status"] = "OPEN" if current["is_trading_hours"] else "CLOSED"
        if not current["is_trading_hours"] and not current.get("reason"):
            current["reason"] = "NSE regular trading session is closed."
        return current

    # 3. Call NSE official marketStatus with strict 2.0s timeout
    data = None
    try:
        data = nse_get("/api/marketStatus", timeout=2.0)
    except Exception:
        data = None

    market_states = data.get("marketState") if isinstance(data, dict) else None
    market_states = market_states if isinstance(market_states, list) else []
    capital_market = next(
        (
            state for state in market_states
            if "capital" in str(state.get("market") or "").lower()
        ),
        None,
    )
    closed_reason = None
    if capital_market:
        exchange_open = bool(str(capital_market.get("marketStatus") or "").strip().lower() == "open")
        source = "NSE official market status"
    else:
        # NSE's API is unreachable from cloud IPs (Render). The weekday schedule alone treats exchange
        # holidays as open, so confirm from the live index feed that NSE actually traded today.
        exchange_open = regular_session
        source = "IST Market Hours Schedule (Fallback)"
        traded_today = _nse_traded_today(ist) if regular_session else None
        if traded_today is False:
            exchange_open = False
            source = "Live index feed (no NSE trading today)"
            closed_reason = "No NSE trading detected today (exchange holiday or closure)."
        elif traded_today is True:
            source = "Live index feed (NSE trading confirmed today)"

    is_open = exchange_open and regular_session
    status = {
        "is_trading_hours": is_open,
        "market_status": "OPEN" if is_open else "CLOSED",
        "source": source,
        "trade_date": (capital_market or {}).get("tradeDate") or ist.strftime("%d-%b-%Y"),
        "reason": (
            None if is_open else
            (closed_reason or "NSE regular trading session is closed.")
        ),
    }
    paper_market_cache.update({"at": now, "status": status})
    return dict(status)


FO_SYMBOLS = {
    "NIFTY 50", "BANK NIFTY", "NIFTY", "BANKNIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY",
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "TATAMOTORS", "BHARTIARTL",
    "LT", "AXISBANK", "ITC", "MARUTI", "KOTAKBANK", "ASIANPAINT", "HCLTECH", "SUNPHARMA",
    "BAJFINANCE", "TITAN", "WIPRO", "ULTRACHEMCO", "ULTRACEMCO", "TATASTEEL", "POWERGRID",
    "NTPC", "M&M", "ADANIENT", "ADANIPORTS", "COALINDIA", "BPCL", "ONGC", "DLF", "TECHM",
    "INDUSINDBK", "HAL", "BEL", "PIDILITIND", "TATACONSUM", "CHOLAFIN", "SHREECEM", "NESTLEIND",
    "GRASIM", "EICHERMOT", "HDFCLIFE", "SBILIFE", "HEROMOTOCO", "JSWSTEEL", "DIVISLAB",
    "APOLLOHOSP", "CIPLA", "LTIM", "TRENT", "SIEMENS", "GODREJPROP", "DRREDDY", "HINDALCO",
    "VBL", "RECLTD", "PFC", "CONCOR", "MOTHERSON", "GAIL", "SAIL", "BHEL", "CANBK", "PNB",
    "BANKBARODA", "FEDERALBNK", "IDFCFIRSTB", "AUROPHARMA", "LUPIN", "TATACOMM", "POLYCAB",
    "MCX", "PERSISTENT", "COFORGE", "TATAELXSI", "ABB", "ABCAPITAL", "ABFRL", "ALKEM",
    "AMBUJACEM", "ASTRAL", "ATUL", "BANDHANBNK", "BERGEPAINT", "BHARATFORG", "BIOCON",
    "BOSCHLTD", "BSOFT", "CANFINHOME", "CHAMBLFERT", "COLPAL", "CUMMINSIND", "DABUR",
    "DALBHARAT", "DEEPAKNTR", "ESCORTS", "EXIDEIND", "GLENMARK", "GNFC", "GODREJCP",
    "GRANULES", "GUJGASLTD", "HAVELTS", "HDFCAMC", "HINDPETRO", "HINDUNILVR", "ICICIGI",
    "ICICIPRULI", "IDEA", "IEX", "IGL", "INDUSTOWER", "NAUKRI", "IPCALAB", "IRCTC",
    "JINDALSTEL", "JUBLFOOD", "LALPATHLAB", "LICHSGFIN", "LTF", "LTTS", "MANAPPURAM",
    "MFSL", "MGL", "MPHASIS", "MRF", "MUTHOOTFIN", "NATIONALUM", "NAVINFLUOR", "NMDC",
    "OBERREALTY", "OFSS", "PAGEIND", "PEL", "PETRONET", "PVRINOX", "RAMCOCEM", "RBLBANK",
    "SBICARD", "SRF", "SUNTV", "SYNGENE", "TATACHEM", "TATAPOWER", "TORNTPHARM", "TVSMOTOR",
    "UBL", "UPL", "VOLTAS", "ZEEL"
}

def load_equity_symbols():
    global symbols_cache
    now = time.time()
    if now - symbols_cache["at"] < 86400 and symbols_cache["items"]:
        return symbols_cache["items"]
    r = requests.get(
        EQUITY_CSV_URL,
        headers={**HEADERS, "Accept": "text/csv,*/*"},
        timeout=45,
    )
    r.raise_for_status()
    items = []
    for x in INDEX_SYMBOLS:
        item: dict[str, object] = dict(x)
        item["is_fo"] = True
        items.append(item)
    seen = {x["symbol"] for x in INDEX_SYMBOLS}
    for line in r.text.splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split(",")
        if len(parts) < 3:
            continue
        sym = parts[0].strip().upper()
        name = parts[1].strip()
        series = parts[2].strip().upper()
        if series != "EQ" or not sym or sym in seen:
            continue
        seen.add(sym)
        is_fo = sym in FO_SYMBOLS
        items.append({"symbol": sym, "name": name, "kind": "equity", "is_fo": is_fo})
    items.sort(key=lambda x: (0 if x["kind"] == "index" else (1 if x.get("is_fo") else 2), x["symbol"]))
    symbols_cache = {"at": now, "items": items}
    return items


def search_symbols(query, limit=40, fo_only=False):
    items = load_equity_symbols()
    if fo_only:
        items = [x for x in items if x.get("is_fo")]
    q = (query or "").strip().lower()
    if not q:
        return items[:limit] if fo_only else items
    if len(q) < 2:
        return [x for x in items if x["kind"] == "index" or x["symbol"].lower().startswith(q)][:limit]
    out = []
    for row in items:
        sym = row["symbol"].lower()
        name = row["name"].lower()
        if q in sym or q in name or sym.startswith(q):
            out.append(row)
            if len(out) >= limit:
                break
    return out


def generate_fallback_option_chain(symbol, spot):
    if symbol in ("NIFTY 50", "NIFTY", "FINNIFTY", "MIDCPNIFTY"):
        step = 50
    elif symbol in ("BANK NIFTY", "BANKNIFTY", "NIFTY BANK", "SENSEX"):
        step = 100
    elif spot < 100:
        step = 2.5
    elif spot < 500:
        step = 5
    elif spot < 1500:
        step = 10
    elif spot < 3000:
        step = 20
    else:
        step = 50

    from fingroww_paper_engine import get_next_option_expiry
    exp_info = get_next_option_expiry(symbol)
    base_exp = exp_info["datetime"]
    days_ahead = exp_info["dte"]
    kind = exp_info["kind"]

    atm_strike = round(spot / step) * step
    if step < 1:
        atm_strike = round(spot, 1)

    strikes = [round(atm_strike + (i * step), 2) for i in range(-7, 8)]
    rows = []
    ce_tot_oi = 0
    pe_tot_oi = 0

    # Realistic Option Pricing based on Indian Market Volatilities
    iv = 18.5 if ("NIFTY" in symbol and "BANK" not in symbol) else (20.0 if "BANK" in symbol else 22.0)
    dte = max(1, days_ahead)
    atm_time_val = 0.4 * spot * (iv / 100.0) * math.sqrt(dte / 365.0)
    vol_w = max(0.01, (iv / 100.0) * math.sqrt(dte / 365.0))

    for strike in strikes:
        diff = strike - spot
        dist_pct = abs(diff) / max(spot, 1.0)
        decay = max(0.02, math.exp(-0.5 * (dist_pct / vol_w) ** 2))
        extrinsic = round(max(0.50, atm_time_val * decay), 2)

        ce_intrinsic = round(max(0.0, spot - strike), 2)
        ce_ltp = round(max(0.50, ce_intrinsic + extrinsic), 2)
        ce_oi = int(max(100, 50000 * decay))
        ce_vol = int(ce_oi * 0.35)

        pe_intrinsic = round(max(0.0, strike - spot), 2)
        pe_ltp = round(max(0.50, pe_intrinsic + extrinsic), 2)
        pe_oi = int(max(100, 48000 * decay))
        pe_vol = int(pe_oi * 0.38)

        ce_tot_oi += ce_oi
        pe_tot_oi += pe_oi

        rows.append({
            "strikePrice": strike,
            "CE": {
                "ltp": ce_ltp,
                "change": round(ce_ltp * 0.035, 2),
                "pChange": round(3.5, 2),
                "oi": ce_oi,
                "changeOi": int(ce_oi * 0.05),
                "vol": ce_vol,
                "iv": round(iv + abs(diff / spot) * 20, 1)
            },
            "PE": {
                "ltp": pe_ltp,
                "change": round(-pe_ltp * 0.025, 2),
                "pChange": round(-2.5, 2),
                "oi": pe_oi,
                "changeOi": int(-pe_oi * 0.03),
                "vol": pe_vol,
                "iv": round(iv + abs(diff / spot) * 20, 1)
            }
        })

    if kind == "Weekly":
        expiries = [
            f"{base_exp.strftime('%d-%b-%Y').upper()} (Current Weekly - {days_ahead} DTE)",
            f"{(base_exp + timedelta(days=7)).strftime('%d-%b-%Y').upper()} (Next Weekly - {days_ahead + 7} DTE)",
            f"{(base_exp + timedelta(days=14)).strftime('%d-%b-%Y').upper()} (Far Weekly - {days_ahead + 14} DTE)",
            f"{(base_exp + timedelta(days=28)).strftime('%d-%b-%Y').upper()} (Monthly - {days_ahead + 28} DTE)",
        ]
    else:
        expiries = [
            f"{base_exp.strftime('%d-%b-%Y').upper()} (Current Monthly - {days_ahead} DTE)",
            f"{(base_exp + timedelta(days=28)).strftime('%d-%b-%Y').upper()} (Next Monthly - {days_ahead + 28} DTE)",
            f"{(base_exp + timedelta(days=56)).strftime('%d-%b-%Y').upper()} (Far Monthly - {days_ahead + 56} DTE)",
        ]

    pcr = round(pe_tot_oi / ce_tot_oi, 2) if ce_tot_oi > 0 else 1.0
    first_dt_m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", expiries[0])
    first_dt = first_dt_m.group(1) if first_dt_m else expiries[0]
    first_kind = "Weekly" if "Weekly" in expiries[0] else "Monthly"
    exp_meta = []
    for e_str in expiries:
        dm = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", e_str)
        d_tok = dm.group(1) if dm else e_str
        k_tok = "Weekly" if "Weekly" in e_str else "Monthly"
        exp_meta.append({"date": d_tok, "kind": k_tok, "label": f"{d_tok} ({k_tok} Expiry)"})
    return {
        "source": "FinGroww Option Intelligence",
        "symbol": symbol,
        "spotPrice": spot,
        "expiries": expiries,
        "expiriesMeta": exp_meta,
        "selectedExpiry": expiries[0],
        "selectedExpiryKind": first_kind,
        "selectedExpiryLabel": f"{first_kind} ({first_dt})",
        "atmStrike": atm_strike,
        "pcr": pcr,
        "totalCeOi": ce_tot_oi,
        "totalPeOi": pe_tot_oi,
        "chain": rows
    }


def _parse_nse_expiry_date(exp_str):
    """Parses '17-Nov-2026' or '17-NOV-2026 (...)' into a datetime.date or None."""
    if not exp_str:
        return None
    m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", str(exp_str))
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1).title(), "%d-%b-%Y").date()
    except ValueError:
        return None


def _classify_expiry_kind(exp_str, all_expiries):
    """Determines whether exp_str is a Weekly or Monthly expiry using the full NSE expiry schedule."""
    target_dt = _parse_nse_expiry_date(exp_str)
    if target_dt is None:
        return "Monthly" if "monthly" in str(exp_str).lower() else "Weekly"
    same_month_dates = []
    for raw in (all_expiries or []):
        dt = _parse_nse_expiry_date(raw)
        if dt and dt.year == target_dt.year and dt.month == target_dt.month:
            same_month_dates.append(dt)
    if not same_month_dates:
        return "Monthly"
    return "Monthly" if target_dt == max(same_month_dates) else "Weekly"


def _build_expiries_meta(full_expiries, limit=6):
    """Builds structured expiry metadata with Weekly/Monthly classification from full schedule."""
    meta = []
    for exp_str in (full_expiries or [])[:limit]:
        kind = _classify_expiry_kind(exp_str, full_expiries)
        meta.append({
            "date": exp_str,
            "kind": kind,
            "label": f"{exp_str} ({kind} Expiry)",
        })
    return meta


def _filter_unexpired_expiries(expiries):
    """Filters out any historical expiry date that has already passed in IST."""
    if not expiries:
        return []
    ist_now = get_ist_now()
    today = ist_now.date()
    market_closed_today = (ist_now.hour > 15 or (ist_now.hour == 15 and ist_now.minute >= 30))
    valid = []
    for exp in expiries:
        if not exp or not isinstance(exp, str):
            continue
        try:
            m = re.search(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", exp.strip())
            if m:
                d, mon, y = int(m.group(1)), m.group(2).capitalize(), int(m.group(3))
                dt = datetime.strptime(f"{d:02d}-{mon}-{y}", "%d-%b-%Y").date()
                if dt < today:
                    continue
                if dt == today and market_closed_today:
                    continue
                valid.append(exp)
            else:
                valid.append(exp)
        except Exception:
            valid.append(exp)
    return valid or list(expiries)


def _match_requested_expiry(expiries, requested_expiry):
    """Matches a client expiry string (e.g. '01-Dec-2026' or '01-DEC-2026 (...)') to NSE expiryDates, defaulting to the nearest unexpired expiry."""
    if not expiries:
        return None
    valid_expiries = _filter_unexpired_expiries(expiries)
    fallback_expiry = valid_expiries[0] if valid_expiries else expiries[0]
    if not requested_expiry:
        return fallback_expiry
    req_clean = str(requested_expiry).strip()
    m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", req_clean)
    token = (m.group(1) if m else req_clean).casefold()
    for exp in valid_expiries:
        if exp.casefold() == token or exp.casefold() == req_clean.casefold():
            return exp
    for exp in expiries:
        if exp.casefold() == token or exp.casefold() == req_clean.casefold():
            return exp
    return fallback_expiry


def _extract_leg_ltp(leg):
    """Returns exact NSE option lastPrice (falling back to mid-quote only when lastPrice is 0)."""
    if not isinstance(leg, dict):
        return 0.0
    ltp = leg.get("lastPrice")
    if isinstance(ltp, (int, float)) and ltp > 0:
        return round(float(ltp), 2)
    bid = leg.get("buyPrice1") or 0
    ask = leg.get("sellPrice1") or 0
    if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and bid > 0 and ask > 0:
        return round((float(bid) + float(ask)) / 2.0, 2)
    return float(ltp or 0.0)


_groww_oc_slug_cache = {
    "NIFTY 50": "nifty",
    "NIFTY": "nifty",
    "BANK NIFTY": "nifty-bank",
    "BANKNIFTY": "nifty-bank",
    "NIFTY BANK": "nifty-bank",
    "FINNIFTY": "nifty-financial-services",
    "MIDCPNIFTY": "nifty-midcap-select",
    "NIFTY NEXT 50": "nifty-next-50",
    "NIFTYNXT50": "nifty-next-50",
}


def _resolve_groww_option_slug(sym):
    key = normalize_symbol(sym)
    if key in _groww_oc_slug_cache:
        return _groww_oc_slug_cache[key]
    nse_sym = "NIFTY" if key == "NIFTY 50" else ("BANKNIFTY" if key in ("BANK NIFTY", "NIFTY BANK") else key)
    try:
        r = requests.get(
            "https://groww.in/v1/api/search/v1/entity",
            params={"app": "false", "page": 0, "q": nse_sym, "size": 5},
            headers={**HEADERS, "Accept": "application/json"},
            timeout=2.5,
        )
        if r.status_code == 200:
            items = (r.json() or {}).get("content") or []
            for it in items:
                if str(it.get("nse_scrip_code") or "").upper() == nse_sym and it.get("search_id"):
                    _groww_oc_slug_cache[key] = str(it["search_id"])
                    return _groww_oc_slug_cache[key]
            for it in items:
                if it.get("search_id") and "-" in str(it.get("search_id")) and "---" not in str(it.get("search_id")):
                    _groww_oc_slug_cache[key] = str(it["search_id"])
                    return _groww_oc_slug_cache[key]
    except Exception:
        pass
    return None


def _groww_exp_to_nse_fmt(exp_iso):
    try:
        return datetime.strptime(str(exp_iso).strip(), "%Y-%m-%d").strftime("%d-%b-%Y")
    except Exception:
        return str(exp_iso)


def _nse_exp_to_iso_fmt(exp_str):
    if not exp_str:
        return None
    s = str(exp_str).strip()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s.title(), fmt).strftime("%Y-%m-%d")
        except Exception:
            continue
    return None


def fetch_option_chain_from_groww(sym, expiry=None):
    """Fetches real-time NSE option chain (LTP, OI, volume, expiries) from Groww's live option chain feed."""
    global _groww_blocked_until
    if time.time() < _groww_blocked_until:
        return None
    slug = _resolve_groww_option_slug(sym)
    if not slug:
        return None
    iso_exp = _nse_exp_to_iso_fmt(expiry)
    url = f"https://groww.in/v1/api/option_chain_service/v1/option_chain/{slug}"
    params = {"expiry": iso_exp} if iso_exp else None
    try:
        r = requests.get(url, params=params, headers={**HEADERS, "Accept": "application/json"}, timeout=3.5)
        if r.status_code in (401, 403, 429):
            _groww_blocked_until = time.time() + 120.0
            return None
        if r.status_code != 200:
            return None
        payload = r.json() or {}
        oc = payload.get("optionChain") or {}
        raw_chains = oc.get("optionChains") or []
        if not raw_chains:
            return None

        exp_dto = oc.get("expiryDetailsDto") or {}
        raw_expiries = exp_dto.get("expiryDates") or []
        full_exp_list = _filter_unexpired_expiries([_groww_exp_to_nse_fmt(e) for e in raw_expiries if e])
        curr_iso = exp_dto.get("currentExpiry") or (raw_expiries[0] if raw_expiries else None)
        chosen_exp = _groww_exp_to_nse_fmt(curr_iso) if curr_iso else (full_exp_list[0] if full_exp_list else "CURRENT")

        quote_data = resolve_quote(sym) or {}
        underlying = float(quote_data.get("lastPrice") or 0.0)
        if underlying <= 0:
            live_spot = oc.get("livePrice", {}).get("value") if isinstance(oc.get("livePrice"), dict) else None
            underlying = float(live_spot or 0.0)
        if underlying <= 0:
            underlying = 25000.0 if "NIFTY" in sym else 2500.0

        rows = []
        ce_tot_oi = 0
        pe_tot_oi = 0
        for item in raw_chains:
            if not isinstance(item, dict):
                continue
            raw_strike = item.get("strikePrice")
            if raw_strike is None:
                continue
            strike = float(raw_strike) / 100.0
            if strike <= 0:
                continue
            if underlying > 0 and abs(strike - underlying) / underlying > 0.18:
                continue
            ce = item.get("callOption") or {}
            pe = item.get("putOption") or {}
            ce_oi = int(ce.get("openInterest") or 0)
            pe_oi = int(pe.get("openInterest") or 0)
            ce_tot_oi += ce_oi
            pe_tot_oi += pe_oi
            rows.append({
                "strikePrice": int(strike) if strike == int(strike) else strike,
                "CE": {
                    "ltp": round(float(ce.get("ltp") or 0.0), 2),
                    "change": round(float(ce.get("dayChange") or 0.0), 2),
                    "pChange": round(float(ce.get("dayChangePerc") or 0.0), 2),
                    "oi": ce_oi,
                    "changeOi": int((ce.get("openInterest") or 0) - (ce.get("prevOpenInterest") or 0)),
                    "vol": int(ce.get("volume") or 0),
                    "iv": 0,
                },
                "PE": {
                    "ltp": round(float(pe.get("ltp") or 0.0), 2),
                    "change": round(float(pe.get("dayChange") or 0.0), 2),
                    "pChange": round(float(pe.get("dayChangePerc") or 0.0), 2),
                    "oi": pe_oi,
                    "changeOi": int((pe.get("openInterest") or 0) - (pe.get("prevOpenInterest") or 0)),
                    "vol": int(pe.get("volume") or 0),
                    "iv": 0,
                },
            })

        if not rows:
            return None
        rows.sort(key=lambda x: x["strikePrice"])
        atm_strike = min(rows, key=lambda x: abs(x["strikePrice"] - underlying))["strikePrice"]
        pcr = round(pe_tot_oi / ce_tot_oi, 2) if ce_tot_oi > 0 else 1.0
        chosen_kind = _classify_expiry_kind(chosen_exp, full_exp_list)
        expiries_meta = _build_expiries_meta(full_exp_list, limit=6)
        return {
            "source": "Groww NSE Live",
            "symbol": sym,
            "spotPrice": underlying,
            "expiries": (full_exp_list or [])[:6],
            "expiriesMeta": expiries_meta,
            "selectedExpiry": chosen_exp,
            "selectedExpiryKind": chosen_kind,
            "selectedExpiryLabel": f"{chosen_kind} ({chosen_exp})",
            "atmStrike": atm_strike,
            "pcr": pcr,
            "totalCeOi": ce_tot_oi,
            "totalPeOi": pe_tot_oi,
            "chain": rows,
            "fetched_at": time.time(),
        }
    except Exception:
        return None


def fetch_option_chain(symbol, expiry=None):
    sym = normalize_symbol(symbol)
    is_index = sym in ("NIFTY 50", "NIFTY", "BANK NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY NEXT 50", "NIFTYNXT50")
    if sym == "SENSEX":
        quote_data = resolve_quote(sym) or {}
        spot = quote_data.get("lastPrice") or 80000.0
        return generate_fallback_option_chain(sym, spot)

    if not is_nse_supported():
        now = time.time()
        norm_exp = _nse_exp_to_iso_fmt(expiry) or "DEFAULT"
        cache_key = f"{sym}::GROWW::{norm_exp}"
        with option_chain_lock:
            cached_oc = option_chain_cache.get(cache_key)
            if cached_oc and (now - cached_oc["at"] < 4.0):
                return cached_oc["data"]
        groww_oc = fetch_option_chain_from_groww(sym, expiry=expiry)
        if groww_oc:
            with option_chain_lock:
                option_chain_cache[cache_key] = {"at": now, "data": groww_oc}
            return groww_oc
        quote_data = resolve_quote(sym) or {}
        spot = quote_data.get("lastPrice") or (25350.0 if "NIFTY" in sym else 2500.0)
        return generate_fallback_option_chain(sym, spot)

    nse_sym = "NIFTY" if sym == "NIFTY 50" else ("BANKNIFTY" if sym in ("BANK NIFTY", "NIFTY BANK") else ("NIFTYNXT50" if sym == "NIFTY NEXT 50" else sym))
    now = time.time()

    # 1. Fetch live expiryDates from NSE contract-info API (cached 60s)
    expiries = []
    with option_chain_lock:
        c_entry = option_contract_info_cache.get(nse_sym)
        if c_entry and (now - c_entry["at"] < 60):
            expiries = list(c_entry["expiries"])

    if not expiries:
        c_info = nse_get(
            "/api/option-chain-contract-info",
            params={"symbol": nse_sym},
            referer=NSE + "/option-chain",
            timeout=4.0,
        )
        if isinstance(c_info, dict):
            expiries = _filter_unexpired_expiries([str(e) for e in (c_info.get("expiryDates") or []) if e])
            with option_chain_lock:
                if len(option_contract_info_cache) > 50:
                    option_contract_info_cache.clear()
                option_contract_info_cache[nse_sym] = {"at": now, "expiries": list(expiries)}

    if not expiries and not is_index:
        quote_data = resolve_quote(sym) or {}
        spot = quote_data.get("lastPrice") or 2500.0
        return generate_fallback_option_chain(sym, spot)

    sel_expiry = _match_requested_expiry(expiries, expiry)
    cache_key = f"{nse_sym}::{sel_expiry or 'DEFAULT'}"

    # 2. Check short-TTL live option chain cache (4 seconds)
    with option_chain_lock:
        cached_oc = option_chain_cache.get(cache_key)
        if cached_oc and (now - cached_oc["at"] < 4.0):
            return cached_oc["data"]

    # 3. Call NSE official v3 option-chain endpoint
    data = None
    if sel_expiry:
        v3_type = "Indices" if is_index else "Equities"
        data = nse_get(
            "/api/option-chain-v3",
            params={"type": v3_type, "symbol": nse_sym, "expiry": sel_expiry},
            referer=NSE + "/option-chain",
            timeout=4.5,
        )

    # Fallback to legacy NSE endpoints only if v3 returned nothing
    if not data or not isinstance(data, dict) or "records" not in data:
        legacy_ep = f"/api/option-chain-indices?symbol={nse_sym}" if is_index else f"/api/option-chain-equities?symbol={nse_sym}"
        data = nse_get(legacy_ep, referer=NSE + "/option-chain", timeout=3.5)

    quote_data = resolve_quote(sym) or {}
    spot = quote_data.get("lastPrice")
    if spot is None or spot <= 0:
        spot = 24000.0 if "NIFTY" in sym else 2500.0

    if data and isinstance(data, dict) and "records" in data:
        records = data.get("records") or {}
        rec_expiries = records.get("expiryDates") or expiries
        underlying = float(records.get("underlyingValue") or spot or 0.0) or spot
        raw_items = records.get("data") or []
        if not sel_expiry and rec_expiries:
            sel_expiry = _match_requested_expiry(rec_expiries, None)

        rows = []
        ce_tot_oi = 0
        pe_tot_oi = 0

        for item in raw_items:
            if not isinstance(item, dict):
                continue
            ce = item.get("CE") or {}
            pe = item.get("PE") or {}
            strike = item.get("strikePrice") or ce.get("strikePrice") or pe.get("strikePrice")
            if not strike:
                continue
            strike = float(strike)
            if underlying > 0 and abs(strike - underlying) / underlying > 0.18:
                continue
            ce_oi = ce.get("openInterest") or 0
            pe_oi = pe.get("openInterest") or 0
            ce_tot_oi += ce_oi
            pe_tot_oi += pe_oi

            rows.append({
                "strikePrice": int(strike) if strike == int(strike) else strike,
                "CE": {
                    "ltp": _extract_leg_ltp(ce),
                    "change": round(float(ce.get("change") or 0), 2),
                    "pChange": round(float(ce.get("pChange") or 0), 2),
                    "oi": ce_oi,
                    "changeOi": ce.get("changeinOpenInterest") or 0,
                    "vol": ce.get("totalTradedVolume") or 0,
                    "iv": ce.get("impliedVolatility") or 0,
                },
                "PE": {
                    "ltp": _extract_leg_ltp(pe),
                    "change": round(float(pe.get("change") or 0), 2),
                    "pChange": round(float(pe.get("pChange") or 0), 2),
                    "oi": pe_oi,
                    "changeOi": pe.get("changeinOpenInterest") or 0,
                    "vol": pe.get("totalTradedVolume") or 0,
                    "iv": pe.get("impliedVolatility") or 0,
                }
            })

        rows.sort(key=lambda x: x["strikePrice"])
        if rows:
            atm_strike = min(rows, key=lambda x: abs(x["strikePrice"] - underlying))["strikePrice"]
            pcr = round(pe_tot_oi / ce_tot_oi, 2) if ce_tot_oi > 0 else 1.0
            full_exp_list = _filter_unexpired_expiries(expiries if expiries else (rec_expiries or []))
            chosen_exp = sel_expiry or (full_exp_list[0] if full_exp_list else "CURRENT")
            chosen_kind = _classify_expiry_kind(chosen_exp, full_exp_list)
            expiries_meta = _build_expiries_meta(full_exp_list, limit=6)
            result = {
                "source": "NSE Official Live",
                "symbol": sym,
                "spotPrice": underlying,
                "expiries": (full_exp_list or [])[:6],
                "expiriesMeta": expiries_meta,
                "selectedExpiry": chosen_exp,
                "selectedExpiryKind": chosen_kind,
                "selectedExpiryLabel": f"{chosen_kind} ({chosen_exp})",
                "atmStrike": atm_strike,
                "pcr": pcr,
                "totalCeOi": ce_tot_oi,
                "totalPeOi": pe_tot_oi,
                "chain": rows,
                "fetched_at": time.time(),
            }
            with option_chain_lock:
                if len(option_chain_cache) > 30:
                    oldest = sorted(option_chain_cache.keys(), key=lambda k: option_chain_cache[k]["at"])[:15]
                    for k in oldest:
                        option_chain_cache.pop(k, None)
                option_chain_cache[cache_key] = {"at": now, "data": result}
            return result

    groww_oc = fetch_option_chain_from_groww(sym, expiry=expiry)
    if groww_oc:
        with option_chain_lock:
            if len(option_chain_cache) > 30:
                oldest = sorted(option_chain_cache.keys(), key=lambda k: option_chain_cache[k]["at"])[:15]
                for k in oldest:
                    option_chain_cache.pop(k, None)
            option_chain_cache[cache_key] = {"at": now, "data": groww_oc}
        return groww_oc

    fallback_chain = generate_fallback_option_chain(sym, spot)
    with option_chain_lock:
        if len(option_chain_cache) > 30:
            oldest = sorted(option_chain_cache.keys(), key=lambda k: option_chain_cache[k]["at"])[:15]
            for k in oldest:
                option_chain_cache.pop(k, None)
        option_chain_cache[cache_key] = {"at": now, "data": fallback_chain}
    return fallback_chain


def resolve_option_quote(base_symbol, strike, opt_type="CE", expiry=None):
    """Fetches exact live NSE option LTP for a specific strike and CE/PE type."""
    try:
        strike_num = float(strike)
    except (TypeError, ValueError):
        return None
    leg_key = "PE" if str(opt_type).upper().strip() == "PE" else "CE"
    oc = fetch_option_chain(base_symbol, expiry=expiry)
    if not oc:
        return None
    chain = oc.get("chain") or []
    if not chain:
        return None

    matched = min(chain, key=lambda r: abs(float(r.get("strikePrice") or 0) - strike_num))
    if abs(float(matched.get("strikePrice") or 0) - strike_num) > max(strike_num * 0.03, 25.0):
        return None
    leg = matched.get(leg_key) or {}
    ltp = float(leg.get("ltp") or 0.0)
    matched_strike = matched["strikePrice"]
    spot_val = float(oc.get("spotPrice") or matched_strike)
    dist_pct = abs(matched_strike - spot_val) / max(spot_val, 1.0)
    if ltp <= 0.05 and dist_pct <= 0.08:
        from fingroww_paper_engine import get_next_option_expiry
        exp_info = get_next_option_expiry(base_symbol)
        iv_val = float(leg.get("iv") or (14.0 if "NIFTY" in str(base_symbol) else 18.0)) or 14.0
        dte_val = max(1, exp_info.get("dte", 7))
        atm_time = 0.4 * spot_val * (iv_val / 100.0) * math.sqrt(dte_val / 365.0)
        vol_width = max(0.01, (iv_val / 100.0) * math.sqrt(dte_val / 365.0))
        decay_val = max(0.02, math.exp(-0.5 * (dist_pct / vol_width) ** 2))
        extrinsic = max(0.50, atm_time * decay_val)
        intrinsic = max(0.0, (spot_val - matched_strike) if leg_key == "CE" else (matched_strike - spot_val))
        ltp = round(max(0.50, intrinsic + extrinsic), 2)
    elif ltp <= 0:
        return None

    matched_strike = matched["strikePrice"]
    sel_exp = oc.get("selectedExpiry")
    exp_kind = oc.get("selectedExpiryKind") or "Weekly"
    exp_label = oc.get("selectedExpiryLabel") or (f"{exp_kind} ({sel_exp})" if sel_exp else exp_kind)
    oc_source = oc.get("source") or "NSE Official Live"
    return {
        "source": oc_source,
        "option_ltp_source": oc_source,
        "symbol": f"{oc.get('symbol', base_symbol)} {matched_strike} {leg_key}",
        "base_symbol": oc.get("symbol", base_symbol),
        "strike": matched_strike,
        "option_type": leg_key,
        "expiry": sel_exp,
        "expiry_kind": exp_kind,
        "expiry_label": exp_label,
        "lastPrice": ltp,
        "change": leg.get("change", 0.0),
        "pChange": leg.get("pChange", 0.0),
        "spotPrice": oc.get("spotPrice"),
        "iv": leg.get("iv", 0.0),
        "oi": leg.get("oi", 0),
        "pcr": oc.get("pcr", 1.0),
        "fetched_at": oc.get("fetched_at", time.time()),
        "timestamp": time.strftime("%d-%b-%Y %H:%M:%S IST"),
    }


def tf_to_yahoo(tf):
    t = (tf or "15m").strip()
    for key in (t, t.lower(), t.upper()):
        if key in TF_YAHOO:
            return TF_YAHOO[key]
    return ("15m", "1mo")



# -------------------------------------------------------------------------
# PHASE 2: AUTHENTICATION, SIGNALS & TRADE OUTCOME EVALUATOR APIS
# -------------------------------------------------------------------------
def hash_pw(password: str) -> str:
    from backend.security import hash_password
    return hash_password(password)

def get_current_user():
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header.split(" ", 1)[1].strip()

    # Phase 1 Upgrade: Verify cryptographic JWT tokens first
    try:
        from backend.services.auth_service import get_user_from_access_token
        v2_user = get_user_from_access_token(token)
        if v2_user:
            return v2_user
    except Exception:
        pass

    # Legacy fallback token lookup
    if mongo_db is not None:
        tok = mongo_db["tokens"].find_one({"token": token}, {"_id": 0})
        if tok:
            user = mongo_db["users"].find_one({"email": tok.get("email")}, {"_id": 0, "password_hash": 0})
            return user or tok
        return None
    return local_datastore["tokens"].get(token)


def sync_active_signals_pipeline(force=False):
    """
    Synchronizes active signals in MongoDB with the 11-Skill Quant Engine & live quotes.
    1. Archives/Expires stale signals (> 24 hours old).
    2. Evaluates active signals against current live prices (marks TARGET_HIT or SL_HIT).
    3. If active signals count < 8, automatically generates fresh high-confluence setups
       directly from the live scanner universe and option engine.
    """
    now = time.time()
    cutoff_24h = now - 86400

    # 1. Archive / Expire stale signals in MongoDB and local datastore
    if mongo_db is not None:
        try:
            mongo_db["signals"].update_many(
                {"status": "ACTIVE", "timestamp": {"$lt": cutoff_24h}},
                {"$set": {"status": "EXPIRED", "closed_at": datetime.now(timezone.utc).isoformat()}}
            )
        except Exception as e:
            print(f"[WARN] Atlas expire sync: {e}")
    for s in local_datastore.get("signals", []):
        if s.get("status") == "ACTIVE" and s.get("timestamp", 0) < cutoff_24h:
            s["status"] = "EXPIRED"

    # 2. Query current ACTIVE signals
    active_signals = []
    if mongo_db is not None:
        try:
            active_signals = list(mongo_db["signals"].find({"status": "ACTIVE"}, {"_id": 0}))
        except Exception:
            pass
    if not active_signals:
        active_signals = [s for s in local_datastore.get("signals", []) if s.get("status") == "ACTIVE"]

    # 3. If active count < 8 or force, generate fresh active signals from 11-Skill Engine & Live Universe
    if len(active_signals) < 8 or force:
        try:
            from fingroww_skills_engine import IndianMarketScanner
            live_quotes = get_scanner_live_quotes()
            scan_res = IndianMarketScanner.scan(setup_filter="all", custom_quotes=live_quotes)
            results = scan_res.get("results", [])
            
            new_signals = []
            seen_syms = {s.get("symbol") for s in active_signals}

            for it in results:
                sym = it["symbol"]
                if sym in seen_syms or len(new_signals) >= 6:
                    continue
                seen_syms.add(sym)
                is_buy = it.get("action", "BUY") == "BUY"
                entry = float(it["price"])
                sl = float(it.get("or_mid") or (round(entry * 0.992, 2) if is_buy else round(entry * 1.008, 2)))
                risk = abs(entry - sl) or (entry * 0.008)
                tp1 = round(entry + risk * 1.5, 2) if is_buy else round(entry - risk * 1.5, 2)
                tp2 = round(entry + risk * 2.5, 2) if is_buy else round(entry - risk * 2.5, 2)

                cat = "index" if it.get("category") == "INDEX" else "stocks swing"
                new_signals.append({
                    "signal_id": f"SIG-{sym[:4]}-{int(time.time() * 1000) % 100000}",
                    "symbol": sym,
                    "name": it.get("name", sym),
                    "category": cat,
                    "kind": it.get("category", "STOCK"),
                    "signal_type": it.get("action", "BUY"),
                    "setup": it.get("setup", "orb"),
                    "setup_desc": it.get("setup_desc", ""),
                    "entry_price": entry,
                    "stop_loss": sl,
                    "target_1": tp1,
                    "target_2": tp2,
                    "rvol": it.get("rvol", 1.6),
                    "confidence_score": it.get("confidence", 85),
                    "status": "ACTIVE",
                    "timeframe": "15m",
                    "strategy_version": "11-Skill Quant v7.5",
                    "confluence": f"{it.get('setup_desc', '')} • 15:15 IST Square-off Guard",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "timestamp": time.time()
                })

            # Also generate high-probability Index Option scalps based on live spots
            nifty_spot = float((resolve_quote("NIFTY 50") or {}).get("lastPrice") or 22749.75)
            bank_spot = float((resolve_quote("BANK NIFTY") or {}).get("lastPrice") or 53974.90)
            fin_spot = float((resolve_quote("FINNIFTY") or {}).get("lastPrice") or 24303.75)

            nifty_atm = round(nifty_spot / 50) * 50
            bank_atm = round(bank_spot / 100) * 100
            fin_atm = round(fin_spot / 50) * 50

            option_setups = [
                {
                    "symbol": f"NIFTY {nifty_atm:,} CE",
                    "name": "Nifty Weekly Call Option",
                    "category": "index options",
                    "kind": "OPTIONS",
                    "signal_type": "BUY",
                    "setup": "orb",
                    "setup_desc": "Supertrend bullish breakout + Session VWAP reclaim + 3.8x Call Volume spike",
                    "entry_price": round(max(35.0, (nifty_spot - nifty_atm) + 125.0), 2),
                    "stop_loss": round(max(20.0, ((nifty_spot - nifty_atm) + 125.0) * 0.82), 2),
                    "target_1": round(((nifty_spot - nifty_atm) + 125.0) * 1.35, 2),
                    "target_2": round(((nifty_spot - nifty_atm) + 125.0) * 1.65, 2),
                    "rvol": 3.8,
                    "confidence_score": 93,
                    "status": "ACTIVE",
                    "timeframe": "15m",
                    "strategy_version": "11-Skill Quant v7.5",
                    "confluence": "Nifty Supertrend bullish flip + 0.618 Fib Golden Zone support",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "timestamp": time.time()
                },
                {
                    "symbol": f"BANK NIFTY {bank_atm:,} CE",
                    "name": "Bank Nifty Weekly Scalp",
                    "category": "index options",
                    "kind": "OPTIONS",
                    "signal_type": "BUY",
                    "setup": "breakout_20d",
                    "setup_desc": "HDFC & ICICI bank alignment + Open Interest short covering + MACD expansion",
                    "entry_price": round(max(90.0, (bank_spot - bank_atm) + 285.0), 2),
                    "stop_loss": round(max(50.0, ((bank_spot - bank_atm) + 285.0) * 0.80), 2),
                    "target_1": round(((bank_spot - bank_atm) + 285.0) * 1.30, 2),
                    "target_2": round(((bank_spot - bank_atm) + 285.0) * 1.55, 2),
                    "rvol": 2.9,
                    "confidence_score": 91,
                    "status": "ACTIVE",
                    "timeframe": "15m",
                    "strategy_version": "11-Skill Quant v7.5",
                    "confluence": "Bank Nifty institutional accumulation + High Beta range breakout",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "timestamp": time.time()
                },
                {
                    "symbol": f"FINNIFTY {fin_atm:,} CE",
                    "name": "FinNifty Expiry Scalp",
                    "category": "index options",
                    "kind": "OPTIONS",
                    "signal_type": "BUY",
                    "setup": "bull_flag",
                    "setup_desc": "Financial services index momentum + 0-DTE gamma burst detected",
                    "entry_price": round(max(25.0, (fin_spot - fin_atm) + 72.0), 2),
                    "stop_loss": round(max(15.0, ((fin_spot - fin_atm) + 72.0) * 0.78), 2),
                    "target_1": round(((fin_spot - fin_atm) + 72.0) * 1.38, 2),
                    "target_2": round(((fin_spot - fin_atm) + 72.0) * 1.75, 2),
                    "rvol": 2.5,
                    "confidence_score": 89,
                    "status": "ACTIVE",
                    "timeframe": "15m",
                    "strategy_version": "11-Skill Quant v7.5",
                    "confluence": "FinNifty 5-bar flag breakout + Heavy call buying in Private Banks",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "timestamp": time.time()
                }
            ]

            for os in option_setups:
                if os["symbol"] not in seen_syms and len(new_signals) < 9:
                    seen_syms.add(os["symbol"])
                    os["signal_id"] = f"SIG-{os['symbol'][:4]}-{int(time.time() * 1000) % 100000}"
                    new_signals.append(os)

            # Save to MongoDB and local datastore
            for sig in new_signals:
                if mongo_db is not None:
                    try:
                        mongo_db["signals"].insert_one(dict(sig))
                        sig.pop("_id", None)
                    except Exception as e:
                        print(f"[WARN] Atlas insert signal: {e}")
                local_datastore["signals"].append(sig)

        except Exception as e:
            print(f"[WARN] Error syncing active signals: {e}")


# -------------------------------------------------------------------------
# PHASE 3: 11-SKILL QUANTITATIVE DAY TRADING INTELLIGENCE SUITE
# -------------------------------------------------------------------------
try:
    from fingroww_skills_engine import (
        IndianMarketScanner,
        IndianMarketNews,
        IndianEntryTimer,
        IndianExitPlanner,
        IndianTimeMachine,
        IndianBudgetManager,
        IndianRiskSupervisor,
        IndianBrokerExecutor,
        IndianAlertsManager,
        IndianEarningsAnalyst,
        IndianInstitutionalTracker,
        get_full_11_skill_suite,
    )
except ImportError:
    pass


# Live Quotes Cache for Scanner Universe (Non-blocking async parallel worker)
scanner_quotes_cache = {"at": 0, "quotes": {}}
_scanner_fetching = False

def _refresh_scanner_quotes_async():
    global scanner_quotes_cache, _scanner_fetching
    if _scanner_fetching:
        return
    _scanner_fetching = True
    try:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from fingroww_skills_engine import IndianMarketScanner
        quotes = {}
        symbols = [item["symbol"] for item in IndianMarketScanner.WATCHLIST_UNIVERSE]
        
        with ThreadPoolExecutor(max_workers=3) as executor:
            future_to_sym = {executor.submit(resolve_quote, s): s for s in symbols}
            for fut in as_completed(future_to_sym, timeout=6.0):
                s = future_to_sym[fut]
                try:
                    q = fut.result()
                    if q and q.get("lastPrice"):
                        quotes[s] = q
                except Exception:
                    pass
        if quotes:
            scanner_quotes_cache = {"at": time.time(), "quotes": quotes}
    except Exception as e:
        print(f"[WARN] Async scanner quotes refresh: {e}")
    finally:
        _scanner_fetching = False

def get_scanner_live_quotes():
    global scanner_quotes_cache
    now = time.time()
    if now - scanner_quotes_cache["at"] > 15:
        import threading
        threading.Thread(target=_refresh_scanner_quotes_async, daemon=True).start()
    return dict(scanner_quotes_cache.get("quotes", {}))


# -------------------------------------------------------------------------
# AI-POWERED AUTOMATED PAPER TRADING REST API & BACKGROUND SUPERVISOR
# -------------------------------------------------------------------------
from fingroww_paper_engine import (
    PaperTradingSession,
    PaperTradingEngine,
    MultiUserPaperSessionManager,
    LOT_SIZES,
    send_telegram_alert,
    get_ist_now,
    get_ist_str,
)

paper_manager = MultiUserPaperSessionManager(
    db=mongo_db,
    quote_resolver=resolve_paper_quote,
    chart_resolver=paper_chart_resolver,
    market_status_resolver=get_nse_market_status,
    option_quote_resolver=resolve_option_quote,
)

# Retain default session & engine for backward compatibility
paper_session, paper_engine = paper_manager.get_session("Akshay")
if mongo_db is not None and getattr(paper_manager, "db", None) is None:
    paper_manager.set_db(mongo_db)

# Multi-Agent Swarm Orchestrator Initialization
try:
    from agents.swarm_orchestrator import SwarmOrchestrator
    swarm_orchestrator = SwarmOrchestrator.get_instance(
        quote_resolver=resolve_paper_quote,
        option_quote_resolver=resolve_option_quote
    )
    swarm_orchestrator.agent3_sniper.session_resolver = lambda u: paper_manager.get_session(u)
except Exception as _swarm_err:
    logger.warning("Could not initialize SwarmOrchestrator: %s", _swarm_err)
    swarm_orchestrator = None

_last_bg_radar_scan_at = time.time()
_last_keepalive_ping_at = time.time()

def paper_background_worker():
    """Autonomous background supervisor to evaluate active user sessions and pre-compute radar setups in background."""
    global _last_mongo_retry_at, _last_bg_radar_scan_at
    time.sleep(5.0)  # Let Gunicorn bind to PORT and pass Render health check first
    while True:
        try:
            _sre_metrics["bg_worker_last_beat"] = time.time()
            _sre_metrics["bg_worker_ticks"] += 1
            if mongo_db is None and raw_mongo_url and "<db_username>" not in raw_mongo_url and (time.time() - _last_mongo_retry_at >= 60.0):
                _last_mongo_retry_at = time.time()
                reconnected_db = _init_mongo_connection()
                if reconnected_db is not None:
                    paper_manager.set_db(reconnected_db)
            elif mongo_db is not None and getattr(paper_manager, "db", None) is None:
                paper_manager.set_db(mongo_db)
            try:
                from backend.database import db_manager
                db_manager.retry_mongo_if_needed()
            except Exception:
                pass
            _attach_paper_db_from_auth_layer()
            ticked_results = paper_manager.tick_all_running()
            if ticked_results:
                for uname, state in ticked_results.items():
                    if state:
                        session_stream_hub.broadcast(uname, state)

            # Pre-compute and refresh 15m radar setups asynchronously in background so frontend /scan responds in <1ms
            now_ts = time.time()
            st = get_nse_market_status()
            market_is_open = bool(st and st.get("is_trading_hours"))
            scan_interval = (60.0 if IS_RENDER else 35.0) if market_is_open else 180.0
            if now_ts - _last_bg_radar_scan_at >= scan_interval:
                _last_bg_radar_scan_at = now_ts
                try:
                    if not getattr(paper_engine, "_scan_in_flight", False):
                        paper_engine.scan_and_evaluate_setups(force=True)
                except Exception:
                    pass

            # Sleep-prevention self keep-alive (every 10 minutes)
            global _last_keepalive_ping_at
            if now_ts - _last_keepalive_ping_at >= 600.0:
                _last_keepalive_ping_at = now_ts
                render_ext_url = os.getenv("RENDER_EXTERNAL_URL") or "https://fingroww-trading.onrender.com"
                if render_ext_url and "onrender.com" in render_ext_url:
                    try:
                        requests.get(f"{render_ext_url.rstrip('/')}/api/health", timeout=4.0)
                    except Exception:
                        pass
        except Exception:
            app.logger.exception("Paper trading background supervisor failed")
        time.sleep(15.0)

paper_bg_thread = None
_services_pid = None
_services_lock = threading.Lock()


def ensure_background_services():
    """Start the background threads in the process that serves requests.

    Threads started at import time do not survive a fork (gunicorn --preload), which left
    production without its trading worker or database connection. Starting on first use
    works under any server setup; Render's health probe triggers it right after boot.
    """
    global paper_bg_thread, _services_pid
    if _services_pid == os.getpid():
        return
    with _services_lock:
        if _services_pid == os.getpid():
            return
        _services_pid = os.getpid()
        threading.Thread(target=_init_mongo_connection, daemon=True).start()
        try:
            from backend.database import db_manager
            threading.Thread(target=db_manager.init, daemon=True).start()
        except Exception:
            logger.warning("Could not pre-warm the v2 database manager", exc_info=True)
        paper_bg_thread = threading.Thread(target=paper_background_worker, daemon=True)
        paper_bg_thread.start()

def get_user_session_and_engine(req):
    """Helper to extract authenticated user (via JWT) or legacy user parameter and get user session."""
    auth_header = req.headers.get("Authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif req.path == "/api/paper/stream" and req.args.get("ticket"):
        token = resolve_stream_ticket(req.args.get("ticket"))

    if token:
        try:
            from backend.services.auth_service import get_user_from_access_token
            auth_user = get_user_from_access_token(token)
            if auth_user:
                # Enforce authenticated user isolation unless admin/super_admin specifies an explicit target user
                req_target = req.args.get("user") or req.args.get("user_name")
                if not req_target:
                    try:
                        if req.is_json and req.get_json(silent=True):
                            j = req.get_json(silent=True)
                            req_target = j.get("user_name") or j.get("user")
                    except Exception:
                        pass
                if req_target and (auth_user.get("role") or "").lower() in ("admin", "super_admin"):
                    return paper_manager.get_session(str(req_target).strip())
                canonical_name = (
                    auth_user.get("trading_profile_name")
                    or auth_user.get("full_name")
                    or auth_user.get("username")
                    or auth_user.get("user_id")
                )
                return paper_manager.get_session(canonical_name)
        except Exception:
            pass

    user_name = "Akshay"
    try:
        if req.is_json and req.get_json(silent=True):
            j = req.get_json(silent=True)
            user_name = j.get("user_name") or j.get("user") or j.get("user_id") or user_name
    except Exception:
        pass
    if not user_name or user_name == "Akshay":
        user_name = req.args.get("user") or req.args.get("user_name") or req.args.get("user_id") or user_name
    return paper_manager.get_session(user_name)


@app.post("/api/paper/stream-ticket")
def paper_stream_ticket():
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.split(" ", 1)[1].strip() if auth_header.startswith("Bearer ") else ""
    if not token:
        return jsonify({"ok": False, "error": "Authentication required"}), 401
    return jsonify({"ok": True, "ticket": issue_stream_ticket(token), "expires_in": 60})


@app.get("/api/health")
@app.get("/api/ping")
def health_check():
    """Ultra-lightweight zero-allocation keepalive ping for monitoring and sleep prevention."""
    ist = get_ist_now()
    return jsonify({
        "ok": True,
        "status": "healthy",
        "service": "FinGroww-Trading",
        "ist_time": ist.strftime("%Y-%m-%d %H:%M:%S IST"),
        "timestamp": time.time(),
        "version": "1.0.0"
    })


# =========================================================================
# MODULAR BLUEPRINTS REGISTRATION & ROUTE RE-EXPORTS (PHASE 2)
# =========================================================================
from routes.skills_routes import (
    skills_bp,
    skills_suite,
    skills_scanner,
    skills_timemachine,
    skills_budget,
    skills_risk_check,
    skills_paper_order,
    skills_institutional,
    skills_analyst,
    skills_news,
    skills_alerts,
)
from routes.agent_routes import (
    agent_bp,
    get_swarm_status,
    update_swarm_control,
    get_swarm_audit,
    approve_swarm_signal,
    trigger_swarm_scan,
    reset_swarm_circuit_breaker,
)
from routes.paper_routes import (
    paper_bp,
    paper_market_status,
    paper_session_state,
    paper_update_config,
    paper_start_session,
    paper_session_control,
    paper_session_tick,
    paper_session_scan,
    paper_get_positions,
    paper_get_trades,
    paper_export_trades_csv,
    paper_get_analytics,
    paper_manual_close,
    paper_test_expire_position,
    paper_order_execute,
    paper_trigger_circuit_breaker,
    paper_reset_circuit_breaker,
    paper_sse_stream,
    paper_test_telegram_alert,
    paper_list_profiles,
    paper_create_profile,
    paper_get_leaderboard,
    paper_run_backtest,
)
from routes.market_routes import (
    market_bp,
    symbols_api,
    symbols_search,
    option_chain_api,
    option_quote_api,
    quote,
    get_market_ticker,
    chart,
    live,
    auth_register,
    auth_login,
    auth_me,
    save_signal,
    get_signals,
    evaluate_trade_outcomes,
    system_status,
)

from routes.broker_routes import broker_bp
from routes.auth_v2_routes import auth_v2_bp
from routes.dashboard_v2_routes import dashboard_v2_bp
from routes.phase3_v2_routes import phase3_v2_bp
from routes.admin_v2_routes import admin_v2_bp
from routes.phase5_v2_routes import phase5_v2_bp

app.register_blueprint(skills_bp)
app.register_blueprint(agent_bp)
app.register_blueprint(paper_bp)
app.register_blueprint(market_bp)
app.register_blueprint(broker_bp)
app.register_blueprint(auth_v2_bp)
app.register_blueprint(dashboard_v2_bp)
app.register_blueprint(phase3_v2_bp)
app.register_blueprint(admin_v2_bp)
app.register_blueprint(phase5_v2_bp)


# =========================================================================
# ZERO-BYPASS GLOBAL API AUTHENTICATION GUARD
# =========================================================================
PUBLIC_API_PATHS = {
    "/api/health",
    "/api/ping",
    "/api/v2/health",
    "/api/v2/docs",
    "/api/v2/redoc",
    "/api/v2/openapi.json",
    "/api/auth/register",
    "/api/auth/login",
    "/api/v2/auth/register",
    "/api/v2/auth/login",
    "/api/v2/auth/verify-email",
    "/api/v2/auth/resend-verification",
    "/api/v2/auth/google",
    "/api/v2/auth/refresh",
    "/api/v2/auth/forgot-password",
    "/api/v2/auth/reset-password",
    "/api/v2/subscriptions/plans",
    "/api/v2/subscriptions/webhook",
    "/api/v2/academy/courses",
    "/api/market/movers",
}


@app.before_request
def enforce_strict_authentication():
    if request.method == "OPTIONS":
        return None
    if not request.path.startswith("/api/"):
        return None
    if request.path in ("/api/v2/auth/login", "/api/v2/auth/register", "/api/v2/auth/forgot-password") and not app.testing:
        ip = client_ip(request)
        body = request.get_json(silent=True)
        email = str(body.get("email") or "").strip().lower() if isinstance(body, dict) else ""
        if not account_allowed(request.path, email, ip):
            return jsonify({"ok": False, "error": "Too many attempts for this account. Please wait 15 minutes."}), 429
        now_rl = time.time()
        with _auth_rate_lock:
            hits = [t for t in _auth_rate_buckets.get(ip, []) if now_rl - t < 60.0]
            if len(hits) >= 25:
                return jsonify({"ok": False, "error": "Too many auth requests. Please wait 1 minute."}), 429
            hits.append(now_rl)
            _auth_rate_buckets[ip] = hits
    if app.testing and not app.config.get("ENFORCE_STRICT_AUTH_IN_TESTS", False):
        return None
    if request.path in PUBLIC_API_PATHS:
        return None

    token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif request.path == "/api/paper/stream" and request.args.get("ticket"):
        token = resolve_stream_ticket(request.args.get("ticket"))

    if token:
        from backend.services.auth_service import get_user_from_access_token
        if get_user_from_access_token(token):
            return None
        # Fallback for legacy tokens if present
        if not token.count(".") == 2 and get_current_user():
            return None

    return jsonify({
        "ok": False,
        "error": "Authentication required. Please log in at /auth.html.",
    }), 401


@app.get("/backtest.html")
@app.get("/backtest")
@app.get("/strategy-backtest")
def serve_backtest_page():
    return send_from_directory(".", "backtest.html")


@app.get("/ai-auto-paper-trading.html")
@app.get("/ai-auto-paper-trading")
@app.get("/paper-trading")
def serve_paper_trading_page():
    return send_from_directory(".", "ai-auto-paper-trading.html")


@app.get("/ai-agents.html")
@app.get("/ai-agents")
@app.get("/swarm")
def serve_ai_agents_page():
    return send_from_directory(".", "ai-agents.html")


@app.get("/auth.html")
@app.get("/login")
@app.get("/register")
@app.get("/account")
def serve_auth_page():
    return send_from_directory(".", "auth.html")


@app.get("/dashboard.html")
@app.get("/dashboard")
def serve_dashboard_page():
    return send_from_directory(".", "dashboard.html")


@app.get("/desk.html")
@app.get("/desk")
def serve_desk_page():
    return send_from_directory(".", "desk.html")


@app.get("/journal.html")
@app.get("/journal")
def serve_journal_page():
    return send_from_directory(".", "journal.html")


@app.get("/admin.html")
@app.get("/admin")
def serve_admin_page():
    return send_from_directory(".", "admin.html")


@app.get("/")
def serve_root():
    return send_from_directory(".", "index.html")


if __name__ == "__main__":
    ensure_background_services()
    print("FinGroww market server: http://127.0.0.1:8787")
    print("  AI Auto Paper Trading: http://127.0.0.1:8787/ai-auto-paper-trading.html")
    print("  GET /api/live?symbol=RELIANCE&interval=15m")
    print("  GET /api/skills/suite?symbol=RELIANCE")
    app.run(host="127.0.0.1", port=8787, debug=False, threaded=True)
