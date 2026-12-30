"""
FinGroww Trading Intelligence — Market Data, Option Chain & Signals REST API Blueprint.
Modularized under routes/market_routes.py.
"""

import time
import uuid
import hashlib
from datetime import datetime, timezone
from flask import Blueprint, request, jsonify
from backend.services.entitlements_service import gate_request
import fingroww_market_server as srv

market_bp = Blueprint("market_api", __name__)


# -------------------------------------------------------------------------
# SYMBOLS & SEARCH APIS
# -------------------------------------------------------------------------
@market_bp.get("/api/symbols")
def symbols_api():
    """Full NSE EQ universe + major indices (cached ~24h). Optional ?fo_only=1 filter."""
    try:
        fo_only = request.args.get("fo_only") == "1" or request.args.get("kind") == "fo"
        items = srv.load_equity_symbols()
        if fo_only:
            items = [x for x in items if x.get("is_fo")]
        return jsonify({"count": len(items), "symbols": items})
    except Exception as exc:
        return jsonify({"error": str(exc), "symbols": srv.INDEX_SYMBOLS}), 502


@market_bp.get("/api/symbols/search")
def symbols_search():
    q = request.args.get("q", "")
    limit = min(max(int(request.args.get("limit", 30)), 5), 80)
    fo_only = request.args.get("fo_only") == "1" or request.args.get("kind") == "fo"
    try:
        results = srv.search_symbols(q, limit=limit, fo_only=fo_only)
        return jsonify({"q": q, "count": len(results), "results": results})
    except Exception as exc:
        return jsonify({"error": str(exc), "results": []}), 502


# -------------------------------------------------------------------------
# OPTION CHAIN & QUOTES APIS
# -------------------------------------------------------------------------
@market_bp.get("/api/option-chain")
def option_chain_api():
    symbol = srv.normalize_symbol(request.args.get("symbol", "NIFTY 50"))
    expiry = request.args.get("expiry")
    try:
        res = srv.fetch_option_chain(symbol, expiry=expiry)
        if isinstance(res, dict) and not res.get("lotSize"):
            lot = srv.LOT_SIZES.get(symbol)
            if lot:
                res["lotSize"] = lot
        if isinstance(res, dict) and isinstance(res.get("chain"), list):
            res = dict(res)
            res["chain"] = _flag_impossible_prices(res["chain"])
        return jsonify(res)
    except Exception as exc:
        return jsonify({"error": str(exc), "symbol": symbol}), 502


def _flag_impossible_prices(chain):
    """A call cannot cost more than the call at a lower strike, and a put cannot cost more than the put at a higher
    strike. When a row breaks that rule its price is stale or wrong, so mark it instead of showing it as a real price."""
    rows = sorted((dict(r) for r in chain if isinstance(r, dict) and r.get("strikePrice") is not None),
                  key=lambda r: float(r["strikePrice"]))
    best = None
    for r in rows:  # calls: price must not rise as the strike rises
        ce = r.get("CE")
        if not isinstance(ce, dict) or not ce.get("ltp"):
            continue
        if best is not None and float(ce["ltp"]) > best + 0.05:
            r["CE"] = dict(ce, ltpSuspect=True)
        else:
            best = float(ce["ltp"])
    best = None
    for r in reversed(rows):  # puts: price must not rise as the strike falls
        pe = r.get("PE")
        if not isinstance(pe, dict) or not pe.get("ltp"):
            continue
        if best is not None and float(pe["ltp"]) > best + 0.05:
            r["PE"] = dict(pe, ltpSuspect=True)
        else:
            best = float(pe["ltp"])
    return rows


@market_bp.get("/api/option-quote")
def option_quote_api():
    symbol = srv.normalize_symbol(request.args.get("symbol", "NIFTY 50"))
    strike = request.args.get("strike")
    opt_type = request.args.get("type", "CE")
    expiry = request.args.get("expiry")
    q = srv.resolve_option_quote(symbol, strike, opt_type, expiry=expiry)
    if not q:
        return jsonify({"error": "Live NSE option quote unavailable", "symbol": symbol, "strike": strike, "type": opt_type}), 502
    return jsonify(q)


def _resolve_user_broker_quote(req, symbol: str):
    """If the authenticated user is in REAL mode with a connected broker, prefer their broker's live quote."""
    try:
        from routes.broker_routes import _extract_user
        from brokers import broker_manager
        uname = _extract_user(req)
        q = broker_manager.get_live_quote(uname, symbol)
        if q and q.get("lastPrice"):
            return q
    except Exception:
        pass
    return None


@market_bp.get("/api/quote")
def quote():
    symbol = srv.normalize_symbol(request.args.get("symbol", "RELIANCE"))
    try:
        data = _resolve_user_broker_quote(request, symbol) or srv.resolve_quote(symbol)
        if data and data.get("synthetic"):
            data = None  # a stored reference price is not a quote; never show it as one
        if not data or data.get("lastPrice") is None:
            return jsonify({"error": "No live quote available", "symbol": symbol}), 502
        return jsonify(data)
    except Exception as exc:
        return jsonify({"error": str(exc), "symbol": symbol}), 502


import concurrent.futures

_ticker_cache = {"ts": 0.0, "items": []}
_ticker_cache_lock = concurrent.futures.thread.threading.Lock() if hasattr(concurrent.futures, 'thread') else None

import threading
_ticker_refresh_lock = threading.Lock()


def _feed_meta(items, ts):
    """Honest freshness metadata: when the data was fetched and whether any source is a delayed feed."""
    srcs = sorted({str(i.get("source") or "") for i in items if i.get("source")})
    delayed = bool(srcs) and any("yahoo" in x.lower() for x in srcs)
    return {
        "as_of": int(ts) if ts else None,
        "age_s": int(max(0, time.time() - ts)) if ts else None,
        "delayed": delayed,
        "sources": srcs,
    }


def _ticker_payload(items):
    return {"ok": True, "count": len(items), "data": items, "rows": items,
            **_feed_meta(items, _ticker_cache.get("ts") or 0)}


@market_bp.get("/api/market/ticker")
@market_bp.get("/api/market/all")
def get_market_ticker():
    now = time.time()
    # 15s in-memory cache for ultra-fast response
    if _ticker_cache["items"] and (now - _ticker_cache["ts"] < 15.0):
        items = _ticker_cache["items"]
        return jsonify(_ticker_payload(items))

    # Single-flight guard: if another thread is already refreshing and we have cached items, return immediately
    acquired = _ticker_refresh_lock.acquire(blocking=False)
    if not acquired:
        if _ticker_cache["items"]:
            items = _ticker_cache["items"]
            return jsonify(_ticker_payload(items))
        _ticker_refresh_lock.acquire()
        acquired = True

    try:
        # Re-check cache after acquiring lock
        if _ticker_cache["items"] and (time.time() - _ticker_cache["ts"] < 15.0):
            items = _ticker_cache["items"]
            return jsonify(_ticker_payload(items))

        symbols = [
            "NIFTY 50", "BANK NIFTY", "SENSEX", "FINNIFTY", "MIDCPNIFTY",
            "RELIANCE", "HDFCBANK", "INFY", "TCS", "ICICIBANK", "SBIN", "BHARTIARTL"
        ]

        def _fetch_one(sym):
            try:
                q = srv.resolve_quote(sym)
                if q and q.get("lastPrice") and not q.get("synthetic"):
                    lp = float(q["lastPrice"])
                    pchg = float(q.get("pChange") or 0.0)
                    chg = float(q.get("change") or (lp * pchg / 100.0) if pchg else 0.0)
                    high = float(q.get("dayHigh") or q.get("high") or (lp * 1.006))
                    low = float(q.get("dayLow") or q.get("low") or (lp * 0.994))
                    return {
                        "symbol": sym,
                        "name": sym,
                        "lastPrice": lp,
                        "ltp": lp,
                        "pChange": pchg,
                        "change": chg,
                        "changePct": pchg,
                        "high": high,
                        "low": low,
                        "dayHigh": high,
                        "dayLow": low,
                        "pChangeFormatted": f"{'+' if pchg >= 0 else ''}{pchg:.2f}%",
                        "source": q.get("source", "Real NSE/Yahoo Feed"),
                        "up": pchg >= 0
                    }
            except Exception:
                pass
            return None

        try:
            executor = concurrent.futures.ThreadPoolExecutor(max_workers=12)
            try:
                futs = [executor.submit(_fetch_one, s) for s in symbols]
                done, _ = concurrent.futures.wait(futs, timeout=3.5)
                items = []
                for f in done:
                    try:
                        res = f.result()
                        if res is not None:
                            items.append(res)
                    except Exception:
                        pass
            finally:
                executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            items = []

        if items:
            _ticker_cache["ts"] = time.time()
            _ticker_cache["items"] = items
        elif _ticker_cache["items"]:
            items = _ticker_cache["items"]

        return jsonify(_ticker_payload(items))
    finally:
        if acquired:
            try:
                _ticker_refresh_lock.release()
            except RuntimeError:
                pass


_movers_cache = {"ts": 0.0, "payload": None}
# Last good quote per symbol. Slow quotes that finish after the response deadline still land here, so
# breadth and the screener list do not shrink and grow between refreshes.
_mover_quotes = {}
_MOVER_MAX_AGE_S = 600.0
_movers_lock = threading.Lock()

_MOVERS_SECTOR_MAP = {
    "HDFCBANK": "Banking & Finance",
    "ICICIBANK": "Banking & Finance",
    "SBIN": "Banking & Finance",
    "AXISBANK": "Banking & Finance",
    "KOTAKBANK": "Banking & Finance",
    "BAJFINANCE": "Banking & Finance",
    "TCS": "IT & Tech",
    "INFY": "IT & Tech",
    "HCLTECH": "IT & Tech",
    "WIPRO": "IT & Tech",
    "TECHM": "IT & Tech",
    "RELIANCE": "Energy & Oil",
    "ONGC": "Energy & Oil",
    "BPCL": "Energy & Oil",
    "NTPC": "Energy & Oil",
    "POWERGRID": "Energy & Oil",
    "TATAMOTORS": "Auto",
    "MARUTI": "Auto",
    "M&M": "Auto",
    "SUNPHARMA": "Pharma & Health",
    "CIPLA": "Pharma & Health",
    "DRREDDY": "Pharma & Health",
    "TATASTEEL": "Metals & Infra",
    "HINDALCO": "Metals & Infra",
    "LT": "Metals & Infra",
    "ITC": "FMCG & Consumer",
    "HINDUNILVR": "FMCG & Consumer",
    "TITAN": "FMCG & Consumer",
    "BHARTIARTL": "Telecom",
    "HAL": "Defence & CapGoods",
}


@market_bp.get("/api/market/movers")
def get_market_movers():
    """Returns live Top Gainers, Top Losers, Top Volume, Top Sectors, and Market Breadth."""
    now = time.time()
    force = request.args.get("force") in ("1", "true", "yes")
    if not force and _movers_cache["payload"] and (now - _movers_cache["ts"] < 20.0):
        return jsonify(_movers_cache["payload"])

    acquired = _movers_lock.acquire(blocking=False)
    if not acquired:
        if _movers_cache["payload"]:
            return jsonify(_movers_cache["payload"])
        _movers_lock.acquire()
        acquired = True

    try:
        if not force and _movers_cache["payload"] and (time.time() - _movers_cache["ts"] < 20.0):
            return jsonify(_movers_cache["payload"])

        def _fetch_mover(sym):
            try:
                q = srv.resolve_quote(sym)
                if q and q.get("lastPrice") and not q.get("synthetic"):
                    lp = float(q["lastPrice"])
                    pchg = float(q.get("pChange") or 0.0)
                    chg = float(q.get("change") or (lp * pchg / 100.0 if pchg else 0.0))
                    vol = float(q.get("totalTradedVolume") or q.get("volume") or 0.0)
                    turnover_cr = round((lp * vol) / 1e7, 2) if vol > 0 else 0.0
                    item = {
                        "symbol": sym,
                        "sector": _MOVERS_SECTOR_MAP.get(sym, "Other"),
                        "lastPrice": round(lp, 2),
                        "change": round(chg, 2),
                        "pChange": round(pchg, 2),
                        "dayHigh": round(float(q.get("dayHigh") or q.get("high") or lp), 2),
                        "dayLow": round(float(q.get("dayLow") or q.get("low") or lp), 2),
                        "volume": int(vol),
                        "turnoverCr": turnover_cr,
                        "source": q.get("source", "NSE/Yahoo Live"),
                    }
                    _mover_quotes[sym] = (time.time(), item)
                    return item
            except Exception:
                pass
            return None

        items = []
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=12)
        try:
            futs = [executor.submit(_fetch_mover, s) for s in _MOVERS_SECTOR_MAP.keys()]
            done, _ = concurrent.futures.wait(futs, timeout=5.0)
        finally:
            # Do not cancel: quotes that are still in flight finish in the background and fill the cache.
            executor.shutdown(wait=False)

        cutoff = time.time() - _MOVER_MAX_AGE_S
        items = [it for (ts, it) in list(_mover_quotes.values()) if ts >= cutoff]

        if not items and _movers_cache["payload"]:
            return jsonify(_movers_cache["payload"])

        top_gainers = sorted(items, key=lambda x: x["pChange"], reverse=True)[:8]
        top_losers = sorted(items, key=lambda x: x["pChange"])[:8]
        top_volume = sorted(items, key=lambda x: (x["volume"], x["turnoverCr"]), reverse=True)[:8]

        sector_agg = {}
        for it in items:
            sec = it["sector"]
            bucket = sector_agg.setdefault(sec, {
                "sector": sec, "pchanges": [], "gainers": 0, "losers": 0,
                "total_volume": 0, "leader": it,
            })
            bucket["pchanges"].append(it["pChange"])
            bucket["total_volume"] += it["volume"]
            if it["pChange"] >= 0:
                bucket["gainers"] += 1
            else:
                bucket["losers"] += 1
            if abs(it["pChange"]) > abs(bucket["leader"]["pChange"]):
                bucket["leader"] = it

        top_sectors = []
        for sec, b in sector_agg.items():
            avg_p = round(sum(b["pchanges"]) / len(b["pchanges"]), 2) if b["pchanges"] else 0.0
            top_sectors.append({
                "sector": sec,
                "avg_pchange": avg_p,
                "gainers": b["gainers"],
                "losers": b["losers"],
                "stock_count": len(b["pchanges"]),
                "total_volume": b["total_volume"],
                "leader_symbol": b["leader"]["symbol"],
                "leader_pchange": b["leader"]["pChange"],
                "leader_price": b["leader"]["lastPrice"],
            })
        top_sectors.sort(key=lambda x: x["avg_pchange"], reverse=True)

        adv = sum(1 for x in items if x["pChange"] > 0)
        dec = sum(1 for x in items if x["pChange"] < 0)
        unch = len(items) - adv - dec
        payload = {
            "ok": True,
            "count": len(items),
            "market_breadth": {
                "advances": adv,
                "declines": dec,
                "unchanged": unch,
                "sentiment": "BULLISH" if adv > dec else ("BEARISH" if dec > adv else "NEUTRAL"),
            },
            "top_gainers": top_gainers,
            "top_losers": top_losers,
            "top_volume": top_volume,
            "top_sectors": top_sectors,
            "tracked": len(_MOVERS_SECTOR_MAP),
            "stocks": sorted(items, key=lambda x: x["symbol"]),
            "updated_at": srv.get_ist_str() if hasattr(srv, "get_ist_str") else time.strftime("%H:%M:%S"),
            **_feed_meta(items, sorted(ts for (ts, _it) in _mover_quotes.values() if ts >= cutoff)[len(items) // 2] if items else 0),
        }
        if items:
            _movers_cache["ts"] = time.time()
            _movers_cache["payload"] = payload
        return jsonify(payload)
    finally:
        if acquired:
            try:
                _movers_lock.release()
            except RuntimeError:
                pass


@market_bp.get("/api/chart")
def chart():
    symbol = srv.normalize_symbol(request.args.get("symbol", "RELIANCE"))
    tf = request.args.get("interval") or request.args.get("days") or "15m"
    interval, range_ = srv.tf_to_yahoo(tf)
    try:
        ticker = srv.yahoo_ticker(symbol)
        rows, meta = srv.fetch_yahoo_chart(ticker, interval, range_)
        if len(rows) < 10:
            return jsonify({"error": "Insufficient candle history", "symbol": symbol}), 502
        return jsonify(
            {
                "source": "Yahoo Finance (free)",
                "symbol": symbol,
                "ticker": ticker,
                "interval": interval,
                "range": range_,
                "lastPrice": meta.get("regularMarketPrice") or rows[-1]["c"],
                "data": rows,
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc), "symbol": symbol}), 502


@market_bp.get("/api/live")
def live():
    """Single call: live quote + OHLC series for the dashboard."""
    symbol = srv.normalize_symbol(request.args.get("symbol", "RELIANCE"))
    tf = request.args.get("interval") or "15m"
    interval, range_ = srv.tf_to_yahoo(tf)
    try:
        ticker = srv.yahoo_ticker(symbol)
        rows, meta = srv.fetch_yahoo_chart(ticker, interval, range_)
        quote_data = _resolve_user_broker_quote(request, symbol) or srv.resolve_quote(symbol)
        if not quote_data:
            quote_data = {}
        price = quote_data.get("lastPrice")
        if price is None:
            price = meta.get("regularMarketPrice") or (rows[-1]["c"] if rows else None)
        if price is None:
            return jsonify({"error": "No live data", "symbol": symbol}), 502
        payload = {
            "source": quote_data.get("source", "Yahoo Finance (free)"),
            "symbol": symbol,
            "lastPrice": price,
            "quote": quote_data,
            "series": rows,
            "candles": rows,
            "data": rows,
            "chart": {
                "candles": rows,
                "series": rows,
                "symbol": symbol,
                "interval": interval,
                "source": quote_data.get("source", "Yahoo Finance (free)"),
            },
            "interval": interval,
            "count": len(rows),
            "ok": True,
        }
        if len(rows) < 30:
            payload["warning"] = "Limited history — indicators may be less reliable"
        return jsonify(payload)
    except Exception as exc:
        return jsonify({"error": str(exc), "symbol": symbol}), 502


# -------------------------------------------------------------------------
# AUTHENTICATION APIS (UPGRADED TO SCRYPT + JWT WITH LEGACY PARITY)
# -------------------------------------------------------------------------
@market_bp.post("/api/auth/register")
def auth_register():
    from backend.services import auth_service
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    name = (data.get("name") or data.get("full_name") or "").strip() or (email.split("@")[0] if "@" in email else "Trader")

    if not email or "@" not in email or len(password) < 6:
        return jsonify({"error": "Valid email and minimum 6-character password required"}), 400

    try:
        res = auth_service.register_user(
            email=email,
            password=password,
            full_name=name,
            ip_address=request.remote_addr or "unknown",
            user_agent=request.headers.get("User-Agent", "unknown"),
        )
        if res.get("pending_approval"):
            return jsonify(res), 201
        return jsonify({
            "ok": True,
            "message": "User registered successfully",
            "token": res["access_token"],
            "access_token": res["access_token"],
            "refresh_token": res["refresh_token"],
            "user": res["user"],
        }), 201
    except auth_service.AuthError as exc:
        return jsonify({"error": exc.message}), exc.status_code


@market_bp.post("/api/auth/login")
def auth_login():
    from backend.services import auth_service
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    try:
        res = auth_service.login_user(
            email=email,
            password=password,
            ip_address=request.remote_addr or "unknown",
            user_agent=request.headers.get("User-Agent", "unknown"),
        )
        return jsonify({
            "ok": True,
            "token": res["access_token"],
            "access_token": res["access_token"],
            "refresh_token": res["refresh_token"],
            "user": res["user"],
        })
    except auth_service.AuthError as exc:
        return jsonify({"error": exc.message}), exc.status_code


@market_bp.get("/api/auth/me")
def auth_me():
    user = srv.get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized or expired token"}), 401
    return jsonify({"ok": True, "user": user})


# -------------------------------------------------------------------------
# SIGNALS & TRADE OUTCOME EVALUATOR APIS
# -------------------------------------------------------------------------
@market_bp.post("/api/signals")
def save_signal():
    """Save an analytical signal generated by the algorithm."""
    data = request.get_json(silent=True) or {}
    sym = srv.normalize_symbol(data.get("symbol", "NIFTY 50"))
    tf = data.get("timeframe", "15m")
    sig_type = (data.get("signal") or data.get("signal_type") or "WAIT").upper()
    entry = float(data.get("entry_price") or data.get("entry") or 0.0)
    sl = float(data.get("stop_loss") or data.get("sl") or 0.0)
    tp1 = float(data.get("target_1") or data.get("tp") or 0.0)
    tp2 = float(data.get("target_2") or 0.0)
    score = float(data.get("confidence_score") or data.get("score") or 80.0)
    category = data.get("category", "stocks")

    if entry <= 0:
        quote_data = srv.resolve_quote(sym) or {}
        entry = float(quote_data.get("lastPrice") or 1000.0)
    if sl <= 0:
        sl = round(entry * 0.985 if sig_type == "BUY" else entry * 1.015, 2)
    if tp1 <= 0:
        tp1 = round(entry * 1.015 if sig_type == "BUY" else entry * 0.985, 2)

    signal_doc = {
        "signal_id": f"SIG-{sym[:4]}-{int(time.time()*1000)%100000}",
        "symbol": sym,
        "name": data.get("name", sym),
        "category": category,
        "timeframe": tf,
        "signal_type": sig_type,
        "entry_price": entry,
        "stop_loss": sl,
        "target_1": tp1,
        "target_2": tp2,
        "confidence_score": score,
        "rvol": float(data.get("rvol") or 1.5),
        "setup": data.get("setup", "orb"),
        "setup_desc": data.get("setup_desc", ""),
        "confluence": data.get("confluence", "11-Skill Confluence Validated"),
        "strategy_version": "v7.5",
        "data_source": "NSE/Yahoo Verified",
        "status": "ACTIVE",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "timestamp": time.time()
    }

    saved = False
    if srv.mongo_db is not None:
        try:
            srv.mongo_db["signals"].insert_one(dict(signal_doc))
            signal_doc.pop("_id", None)
            saved = True
        except Exception as err:
            srv.logger.warning("Atlas sync fallback: %s", err)

    if not saved:
        srv.local_datastore["signals"].append(signal_doc)
        if len(srv.local_datastore["signals"]) > 200:
            srv.local_datastore["signals"].pop(0)

    return jsonify({"ok": True, "signal": signal_doc}), 201


@market_bp.get("/api/signals")
def get_signals():
    """Retrieve signals with optional status, category, and symbol filters. The live radar (ACTIVE) is a Pro feature; history stays open."""
    status_filter = request.args.get("status")
    if status_filter == "ACTIVE":
        blocked = gate_request("setup_alerts")
        if blocked is not None:
            return blocked
    category = request.args.get("category")
    sym = request.args.get("symbol")
    limit = min(max(int(request.args.get("limit", 20)), 1), 100)

    if status_filter == "ACTIVE" or not status_filter:
        srv.sync_active_signals_pipeline(force=False)

    query = {}
    if status_filter:
        if status_filter == "CLOSED":
            query["status"] = {"$in": ["TARGET_HIT", "SL_HIT", "CLOSED", "WIN", "LOSS"]}
        else:
            query["status"] = status_filter
    if sym:
        query["symbol"] = srv.normalize_symbol(sym)
    if category:
        query["category"] = {"$regex": category, "$options": "i"}

    items = []
    fetched = False
    if srv.mongo_db is not None:
        try:
            cursor = srv.mongo_db["signals"].find(query, {"_id": 0}).sort("timestamp", -1).limit(limit)
            items = list(cursor)
            fetched = True
        except Exception as err:
            srv.logger.warning("Atlas read fallback: %s", err)

    if not fetched:
        raw_items = srv.local_datastore["signals"]
        if status_filter:
            if status_filter == "CLOSED":
                raw_items = [x for x in raw_items if x.get("status") in ["TARGET_HIT", "SL_HIT", "CLOSED", "WIN", "LOSS"]]
            else:
                raw_items = [x for x in raw_items if x.get("status") == status_filter]
        if sym:
            raw_items = [x for x in raw_items if x.get("symbol") == srv.normalize_symbol(sym)]
        if category:
            raw_items = [x for x in raw_items if category.lower() in x.get("category", "").lower()]
        items = sorted(raw_items, key=lambda x: x.get("timestamp", 0), reverse=True)[:limit]

    seen_keys, uniq = set(), []
    for x in items:
        k = (x.get("symbol"), x.get("signal_type"), x.get("status"))
        if k in seen_keys:
            continue
        seen_keys.add(k)
        uniq.append(x)
    items = uniq
    return jsonify({"count": len(items), "signals": items, "generated_at": datetime.now(timezone.utc).isoformat()})


@market_bp.get("/api/trade-outcomes")
def evaluate_trade_outcomes():
    """Automatically evaluate active signals against current spot quotes to compute verified win rate & PnL."""
    signals = []
    if srv.mongo_db is not None:
        signals = list(srv.mongo_db["signals"].find({"status": "ACTIVE"}, {"_id": 0}))
    else:
        signals = [s for s in srv.local_datastore["signals"] if s.get("status") == "ACTIVE"]

    evaluated_trades = []
    wins = 0
    losses = 0
    gross_win = 0.0
    gross_loss = 0.0

    live_quotes = srv.get_scanner_live_quotes()
    for s in signals:
        sym = s.get("symbol", "NIFTY 50")
        quote_item = live_quotes.get(sym)
        if isinstance(quote_item, dict) and quote_item.get("synthetic"):
            continue  # never settle a setup against a reference price
        if isinstance(quote_item, dict):
            curr_price = float(quote_item.get("lastPrice") or 0.0)
        elif isinstance(quote_item, (int, float)):
            curr_price = float(quote_item)
        else:
            curr_price = 0.0

        if curr_price <= 0:
            continue

        sig_type = s.get("signal_type", "BUY")
        entry = s.get("entry_price", curr_price)
        tp = s.get("target_1", entry * 1.01)
        sl = s.get("stop_loss", entry * 0.99)

        outcome = None
        if sig_type == "BUY":
            if curr_price >= tp:
                outcome = {"result": "TARGET_HIT", "exit_price": tp, "pnl": tp - entry, "reason": "Target 1 Hit 🎯"}
            elif curr_price <= sl:
                outcome = {"result": "SL_HIT", "exit_price": sl, "pnl": sl - entry, "reason": "Stop Loss Hit"}
        elif sig_type == "SELL":
            if curr_price <= tp:
                outcome = {"result": "TARGET_HIT", "exit_price": tp, "pnl": entry - tp, "reason": "Target 1 Hit 🎯"}
            elif curr_price >= sl:
                outcome = {"result": "SL_HIT", "exit_price": sl, "pnl": entry - sl, "reason": "Stop Loss Hit"}

        if outcome:
            s["status"] = outcome["result"]
            s["exit_price"] = outcome["exit_price"]
            s["pnl"] = outcome["pnl"]
            s["outcome_reason"] = outcome["reason"]
            s["closed_at"] = datetime.now(timezone.utc).isoformat()
            evaluated_trades.append(s)

            if srv.mongo_db is not None and s.get("signal_id"):
                try:
                    srv.mongo_db["signals"].update_one(
                        {"signal_id": s["signal_id"]},
                        {"$set": {
                            "status": s["status"],
                            "exit_price": s["exit_price"],
                            "pnl": s["pnl"],
                            "outcome_reason": s["outcome_reason"],
                            "closed_at": s["closed_at"]
                        }}
                    )
                except Exception:
                    pass

            if outcome["result"] == "TARGET_HIT":
                wins += 1
                gross_win += outcome["pnl"]
            else:
                losses += 1
                gross_loss += abs(outcome["pnl"])

    closed_history = []
    if srv.mongo_db is not None:
        try:
            closed_history = list(srv.mongo_db["signals"].find({"status": {"$in": ["TARGET_HIT", "SL_HIT", "WIN", "LOSS"]}}, {"_id": 0}).sort("timestamp", -1).limit(10))
        except Exception:
            pass
    if not closed_history:
        closed_history = [s for s in srv.local_datastore["signals"] if s.get("status") in ["TARGET_HIT", "SL_HIT", "WIN", "LOSS"]]

    all_outcomes = evaluated_trades + [x for x in closed_history if x not in evaluated_trades]

    # Real forward outcomes only: never invent sample trades or default ratios.
    seen_ids = set()
    unique = []
    for x in all_outcomes:
        key = x.get("signal_id") or (x.get("symbol"), x.get("created_at") or x.get("timestamp"), x.get("entry_price"))
        if key in seen_ids:
            continue
        seen_ids.add(key)
        unique.append(x)
    all_outcomes = unique

    n_win = sum(1 for x in all_outcomes if x.get("status") in ("TARGET_HIT", "WIN"))
    n_loss = sum(1 for x in all_outcomes if x.get("status") in ("SL_HIT", "LOSS"))
    total_closed = n_win + n_loss
    win_rate = round(n_win / total_closed * 100, 1) if total_closed > 0 else None
    pf_win = sum(abs(float(x.get("pnl") or 0)) for x in all_outcomes if x.get("status") in ("TARGET_HIT", "WIN"))
    pf_loss = sum(abs(float(x.get("pnl") or 0)) for x in all_outcomes if x.get("status") in ("SL_HIT", "LOSS"))
    profit_factor = round(pf_win / pf_loss, 2) if pf_loss > 0 and total_closed > 0 else None

    return jsonify({
        "status": "Forward outcomes of recorded signals (target or stop reached); history, not a forecast",
        "win_rate_percent": win_rate,
        "win_rate": win_rate,
        "win_rate_pct": win_rate,
        "profit_factor": profit_factor,
        "total_evaluated_trades": total_closed,
        "recent_outcomes": all_outcomes[:15]
    })


@market_bp.get("/api/system/status")
@market_bp.get("/api/system/metrics")
def system_status():
    """Return backend infrastructure health, data latency & MongoDB status."""
    from cache_manager import global_quote_cache, live_paper_quote_cache, session_stream_hub, redis_bridge
    return jsonify({
        "server_time": datetime.now(timezone.utc).isoformat(),
        "database": {
            "status": srv.mongo_status,
            "engine": "MongoDB Atlas" if srv.mongo_db is not None else "Resilient In-Memory Datastore",
            "signals_stored": srv.mongo_db["signals"].count_documents({}) if srv.mongo_db is not None else len(srv.local_datastore["signals"])
        },
        "market_proxy": {
            "source": "NSE Direct + Yahoo Finance API",
            "cache_size": len(srv.paper_live_quote_cache),
            "multi_user_sessions": len(srv.paper_manager.sessions) if srv.paper_manager else 0,
            "swarm_active": bool(srv.swarm_orchestrator and getattr(srv.swarm_orchestrator, "is_active", True))
        },
        "caching_and_streaming": {
            "general_quote_cache": global_quote_cache.get_metrics(),
            "paper_live_quote_cache": live_paper_quote_cache.get_metrics(),
            "redis_connected": redis_bridge.is_connected,
            "active_sse_subscribers": session_stream_hub.get_subscriber_count(),
            "total_sse_broadcasts": session_stream_hub.total_broadcasts
        }
    })
