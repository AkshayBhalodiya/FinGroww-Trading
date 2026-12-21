"""MultiUserPaperSessionManager — split out of fingroww_paper_engine.py.

Module-level helpers/state are reached through `_core` at call time so that
`patch("fingroww_paper_engine.<name>")` in tests keeps working. Import the class
from fingroww_paper_engine (the public entry point), not from here.
"""

import sqlite3
import threading
import time

import fingroww_paper_engine as _core


class MultiUserPaperSessionManager:
    """
    Manages profile-isolated paper trading sessions.
    Each user/profile has independent capital, preferences, active positions, and trade history.
    Persists to MongoDB Atlas and durable local SQLite & disk datastore.
    """
    def __init__(self, db=None, quote_resolver=None, chart_resolver=None, market_status_resolver=None, option_quote_resolver=None):
        self._manager_lock = threading.RLock()
        self.db = db
        self.quote_resolver = quote_resolver
        self.chart_resolver = chart_resolver
        self.market_status_resolver = market_status_resolver
        self.option_quote_resolver = option_quote_resolver
        self.sessions = {} # { user_name: PaperTradingSession }
        self.engines = {}  # { user_name: PaperTradingEngine }
        self._init_defaults()

    def _hydrate_existing_profile(self, uname):
        """Loads an already-persisted profile into memory without overwriting DB or holding _manager_lock during I/O."""
        uname = (uname or "").strip()
        if not uname:
            return None, None
        with self._manager_lock:
            if uname in self.sessions:
                return self.sessions[uname], self.engines[uname]
            db_ref = self.db
        sess = _core.PaperTradingSession(user_name=uname, db=db_ref)
        eng = _core.PaperTradingEngine(
            session=sess,
            quote_resolver=self.quote_resolver,
            chart_resolver=self.chart_resolver,
            market_status_resolver=self.market_status_resolver,
            option_quote_resolver=self.option_quote_resolver,
        )
        with self._manager_lock:
            if uname in self.sessions:
                return self.sessions[uname], self.engines[uname]
            self.sessions[uname] = sess
            self.engines[uname] = eng
            return sess, eng

    def set_db(self, db):
        """Attaches or refreshes MongoDB handle after startup and syncs profiles without holding _manager_lock."""
        if db is None:
            return
        with self._manager_lock:
            self.db = db
            _core.PAPER_DB_STATUS["connected"] = True
            sess_list = list(self.sessions.values())
            existing_names = set(self.sessions.keys())

        for sess in sess_list:
            uname = getattr(sess, "user_name", "") or ""
            if uname.startswith(("UnitTest_", "E2E_", "CC_", "AutoTradeLiveCheck", "RestApi_")):
                continue
            sess.db = db
            try:
                existing_doc = db["paper_profiles"].find_one({"user_name": uname})
                if existing_doc:
                    if not getattr(sess, "_restored_from_db", False):
                        sess.load_from_db()
                        _core.logger.info("Successfully reloaded persisted profile [%s] from MongoDB Atlas (status: %s)", uname, sess.status)
                else:
                    sess.save_to_db()
            except Exception as exc:
                _core.logger.warning("Could not sync local profile %s to MongoDB: %s", uname, exc)

        try:
            for doc in db["paper_profiles"].find({}, {"_id": 0, "user_name": 1}).limit(50):
                uname = (doc.get("user_name") or "").strip()
                if uname and uname not in existing_names and not uname.startswith(("UnitTest_", "E2E_", "CC_", "AutoTradeLiveCheck", "RestApi_")):
                    self._hydrate_existing_profile(uname)
                    existing_names.add(uname)
        except Exception as exc:
            _core.logger.warning("Could not discover MongoDB profiles during reconnect: %s", exc)

    def _init_defaults(self):
        """Discovers and restores all user profiles from MongoDB Atlas, SQLite, & disk store."""
        with self._manager_lock:
            known_profiles = {}

            # 1. Load from persistent disk/in-memory store
            with _core._DATASTORE_LOCK:
                for uname, pdata in _core.LOCAL_USER_DATASTORE.get("profiles", {}).items():
                    if uname and isinstance(pdata, dict):
                        known_profiles[uname] = dict(pdata)
                for uname, sdata in _core.LOCAL_USER_DATASTORE.get("sessions", {}).items():
                    if uname and uname not in known_profiles and isinstance(sdata, dict):
                        known_profiles[uname] = {"user_name": uname}

            # 2. Load all profiles from durable local SQLite store
            try:
                for pdata in _core._load_local_paper_profiles():
                    uname = (pdata.get("user_name") or "").strip()
                    if uname and uname not in known_profiles:
                        known_profiles[uname] = pdata
            except Exception as exc:
                _core.logger.warning("Could not load SQLite profiles on startup: %s", exc)

            # 3. Load all profiles from MongoDB Atlas if connected
            mongo_check_failed = False
            if self.db is not None:
                try:
                    for doc in self.db["paper_profiles"].find({}, {"_id": 0}):
                        uname = (doc.get("user_name") or "").strip()
                        if uname:
                            known_profiles[uname] = doc
                    for sdoc in self.db["paper_sessions"].find({}, {"_id": 0, "user_name": 1}):
                        uname = (sdoc.get("user_name") or "").strip()
                        if uname and uname not in known_profiles:
                            known_profiles[uname] = {"user_name": uname}
                except Exception as exc:
                    mongo_check_failed = True
                    _core.logger.warning("Could not discover MongoDB profiles on startup: %s", exc)

            # 4. Hydrate ALL discovered existing profiles so active/custom users never vanish on worker restart
            for uname in list(known_profiles.keys()):
                try:
                    self._hydrate_existing_profile(uname)
                except Exception:
                    _core.logger.exception("Failed restoring profile %s on startup", uname)

            # 5. Ensure standard benchmark profiles exist if not already present anywhere
            default_benchmarks = [
                {"user_name": "Akshay", "instruments": ["EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_OPTIONS"], "capital": 100000.0, "style": "HIGH_WINRATE", "risk": "MODERATE"},
                {"user_name": "Vijay_Options_Pro", "instruments": ["INDEX_OPTIONS", "STOCK_OPTIONS"], "capital": 50000.0, "style": "SCALPING", "risk": "AGGRESSIVE"},
                {"user_name": "Rahul_Futures_Swing", "instruments": ["INDEX_FUTURES", "STOCK_FUTURES"], "capital": 200000.0, "style": "SWING", "risk": "CONSERVATIVE"},
                {"user_name": "Pooja_Equity_Value", "instruments": ["EQUITY"], "capital": 75000.0, "style": "POSITIONAL", "risk": "MODERATE"},
            ]
            for p in default_benchmarks:
                uname = p["user_name"]
                if uname in self.sessions:
                    continue
                existing = None
                if self.db is not None and not mongo_check_failed:
                    try:
                        existing = self.db["paper_profiles"].find_one({"user_name": uname})
                    except Exception as e:
                        mongo_check_failed = True
                        _core.logger.warning("Could not check MongoDB profile %s: %s", uname, e)
                if not existing:
                    try:
                        existing = _core._load_local_paper_record(uname)
                    except (OSError, sqlite3.Error, TypeError, ValueError):
                        _core.logger.exception("Could not check local profile %s", uname)
                with _core._DATASTORE_LOCK:
                    in_local = uname in _core.LOCAL_USER_DATASTORE["profiles"]
                if not existing and not in_local:
                    sess = _core.PaperTradingSession(
                        user_name=uname,
                        config={
                            "initial_capital": p["capital"],
                            "instruments": p["instruments"],
                            "trading_style": p["style"],
                            "risk_profile": p["risk"],
                            "holding_duration_mins": 15 if p["style"] in ("INTRADAY", "HIGH_WINRATE") else (1440 if p["style"] == "SWING" else 10080),
                        },
                        db=self.db
                    )
                    if not mongo_check_failed and not sess._db_load_error:
                        sess.save_to_db()
                    self.sessions[uname] = sess
                    self.engines[uname] = _core.PaperTradingEngine(
                        session=sess,
                        quote_resolver=self.quote_resolver,
                        chart_resolver=self.chart_resolver,
                        market_status_resolver=self.market_status_resolver,
                        option_quote_resolver=self.option_quote_resolver,
                    )

    def get_session(self, user_name="Akshay"):
        uname = (user_name or "Akshay").strip()
        need_restore_sess = None
        with self._manager_lock:
            if uname in self.sessions:
                sess = self.sessions[uname]
                eng = self.engines[uname]
                if self.db is not None and not getattr(sess, "_restored_from_db", False):
                    sess.db = self.db
                    need_restore_sess = sess
                else:
                    return sess, eng
            db_ref = self.db

        if need_restore_sess is not None:
            need_restore_sess.load_from_db()
            return need_restore_sess, eng

        sess = _core.PaperTradingSession(user_name=uname, db=db_ref)
        eng = _core.PaperTradingEngine(
            session=sess,
            quote_resolver=self.quote_resolver,
            chart_resolver=self.chart_resolver,
            market_status_resolver=self.market_status_resolver,
            option_quote_resolver=self.option_quote_resolver,
        )
        created_new = False
        with self._manager_lock:
            if uname in self.sessions:
                return self.sessions[uname], self.engines[uname]
            self.sessions[uname] = sess
            self.engines[uname] = eng
            created_new = True
        # Only persist a newly created default/requested profile if nothing existed AND no DB read failed
        if created_new and not sess._restored_from_db and not sess._db_load_error:
            sess.save_to_db()
        return sess, eng

    def create_profile(self, user_name, config=None):
        uname = (user_name or "").strip()
        if not uname:
            return None, "Profile name cannot be empty."
        if not _core._VALID_PROFILE_NAME.fullmatch(uname):
            return None, "Profile name may only contain letters, numbers, spaces and . _ - @ (max 64 characters)."
        with self._manager_lock:
            with _core._DATASTORE_LOCK:
                in_local = uname in _core.LOCAL_USER_DATASTORE["profiles"]
            if uname in self.sessions or in_local:
                return None, f"Profile [{uname}] already exists."
            try:
                if _core._load_local_paper_record(uname):
                    return None, f"Profile [{uname}] already exists."
            except (OSError, sqlite3.Error, TypeError, ValueError) as e:
                _core.logger.warning("Could not check local SQLite profile %s: %s", uname, e)
            if self.db is not None:
                try:
                    if self.db["paper_profiles"].find_one({"user_name": uname}):
                        return None, f"Profile [{uname}] already exists."
                except Exception as e:
                    _core.logger.warning("Could not check MongoDB profile %s: %s", uname, e)

            sess = _core.PaperTradingSession(user_name=uname, config=config, db=self.db)
            eng = _core.PaperTradingEngine(
                session=sess,
                quote_resolver=self.quote_resolver,
                chart_resolver=self.chart_resolver,
                market_status_resolver=self.market_status_resolver,
                option_quote_resolver=self.option_quote_resolver,
            )
            self.sessions[uname] = sess
            self.engines[uname] = eng
            sess.save_to_db()
            self._profiles_cache_at = 0.0
            self._persisted_cache_at = 0.0
            return sess, f"Profile [{uname}] created and persisted!"

    def reset_all_profiles(self):
        """Admin: resets every profile's money and history but keeps each profile's own chosen capital.

        Sessions go back to IDLE, so each user starts again by pressing Start. Returns a per-profile
        summary of what was cleared so the caller can keep a record.
        """
        names = set(self.sessions.keys())
        try:
            for prof in self.list_profiles():
                uname = (prof.get("user_name") or "").strip()
                if uname:
                    names.add(uname)
        except Exception as exc:
            _core.logger.warning("reset_all_profiles: could not list persisted profiles: %s", exc)
        results = []
        for uname in sorted(names):
            try:
                sess, _eng = self.get_session(uname)
                before = {"total_pnl": round(float(sess.total_pnl or 0.0), 2), "trades": len(sess.closed_trades or [])}
                sess.reset()
                sess.save_to_db()
                results.append({"user_name": uname, "capital": sess.initial_capital, "before": before, "ok": True})
            except Exception as exc:
                _core.logger.exception("reset_all_profiles failed for %s", uname)
                results.append({"user_name": uname, "ok": False, "error": str(exc)})
        self._persisted_profiles_cache = {}
        self._persisted_cache_at = 0
        return results

    def list_profiles(self):
        """Returns list of all registered profile names and up-to-date metrics across all users."""
        now = time.time()
        if hasattr(self, "_persisted_profiles_cache") and (now - getattr(self, "_persisted_cache_at", 0) < 45.0):
            prof_map = {u: dict(d) for u, d in self._persisted_profiles_cache.items()}
        else:
            prof_map = {}

            # 1. Fetch all profiles from MongoDB Atlas if available
            if self.db is not None:
                try:
                    cursor = self.db["paper_profiles"].find({}, {"_id": 0}, max_time_ms=2500).sort("net_pnl", -1)
                    for doc in cursor:
                        u = (doc.get("user_name") or "").strip()
                        if u:
                            prof_map[u] = doc
                except Exception as e:
                    _core.logger.warning("Could not load profiles from MongoDB: %s", e)

            # 2. Load from local SQLite store
            try:
                persisted_profiles = _core._load_local_paper_profiles()
                for profile in persisted_profiles:
                    u = (profile.get("user_name") or "").strip()
                    if u and (u not in prof_map or _core._document_updated_at(profile) >= _core._document_updated_at(prof_map[u])):
                        prof_map[u] = profile
            except Exception:
                pass

            # 3. Merge with disk/in-memory store safely under lock
            with _core._DATASTORE_LOCK:
                for u, pdata in _core.LOCAL_USER_DATASTORE.get("profiles", {}).items():
                    if u and isinstance(pdata, dict) and (u not in prof_map or _core._document_updated_at(pdata) >= _core._document_updated_at(prof_map[u])):
                        prof_map[u] = dict(pdata)

            self._persisted_profiles_cache = {u: dict(d) for u, d in prof_map.items()}
            self._persisted_cache_at = now

        # 4. Synchronize with active in-memory sessions and self-heal any running profiles outside _manager_lock
        with self._manager_lock:
            existing_names = set(self.sessions.keys())

        for uname, pdata in list(prof_map.items()):
            if uname not in existing_names and pdata.get("status") in ("RUNNING", "STOPPED_NEW_TRADES"):
                try:
                    self._hydrate_existing_profile(uname)
                except Exception:
                    _core.logger.exception("Failed self-healing running profile %s", uname)

        with self._manager_lock:
            session_snapshot = list(self.sessions.items())

        for uname, sess in session_snapshot:
            ret_pct = round((sess.total_pnl / sess.initial_capital) * 100, 2) if sess.initial_capital > 0 else 0.0
            analytics = sess.get_performance_analytics()
            ai_analytics = sess.get_performance_analytics(execution_type="AUTO")
            man_analytics = sess.get_performance_analytics(execution_type="MANUAL")
            open_syms = [p.get("symbol") for p in sess.positions]
            prof_map[uname] = {
                "user_name": sess.user_name,
                "user_id": sess.user_id,
                "instruments": sess.config.get("instruments", ["EQUITY"]),
                "trading_style": sess.config.get("trading_style", "HIGH_WINRATE"),
                "risk_profile": sess.config.get("risk_profile", "MODERATE"),
                "holding_duration_mins": sess.config.get("holding_duration_mins", 15),
                "initial_capital": sess.initial_capital,
                "account_equity": sess.account_equity,
                "available_balance": sess.available_balance,
                "net_pnl": sess.total_pnl,
                "return_pct": ret_pct,
                "win_rate": analytics.get("win_rate", 0.0),
                "total_trades": analytics.get("total_trades", 0),
                "winning_trades": analytics.get("winning_trades", 0),
                "losing_trades": analytics.get("losing_trades", 0),
                "profit_factor": analytics.get("profit_factor", 0.0),
                "ai_net_pnl": ai_analytics.get("net_pnl", 0.0),
                "ai_win_rate": ai_analytics.get("win_rate", 0.0),
                "ai_trades_count": ai_analytics.get("total_trades", 0),
                "manual_net_pnl": man_analytics.get("net_pnl", 0.0),
                "manual_win_rate": man_analytics.get("win_rate", 0.0),
                "manual_trades_count": man_analytics.get("total_trades", 0),
                "max_drawdown_pct": sess.max_drawdown_pct,
                "open_positions_count": len(sess.positions),
                "active_stocks": open_syms,
                "status": sess.status,
                "last_active": _core.get_ist_str(),
            }

        # 5. Fallback if still empty
        if not prof_map:
            self.get_session("Akshay")
            with _core._DATASTORE_LOCK:
                prof_map["Akshay"] = dict(_core.LOCAL_USER_DATASTORE["profiles"].get("Akshay", {}))

        res = list(prof_map.values())
        self._profiles_cache = res
        self._profiles_cache_at = time.time()
        return res

    def get_leaderboard(self, only_active=False, mode="mix", period="all"):
        """
        Returns sorted, universally consistent leaderboard ranking users by Net PnL and Return %.
        Supports 3 filter modes:
          1) 'mix': Combined (AI Auto Trades + Manual Trades)
          2) 'ai_only': Only AI Auto Trades performance
          3) 'manual_only': Only Manual Trades performance
        and 4 time windows (period): 'today', 'week', 'month', 'all' (lifetime, default).
        """
        profiles = [dict(p) for p in self.list_profiles() if not _core._is_test_profile(p.get("user_name"))]
        try:
            from backend.services import trading_control_service as _tcs
            _hidden = _tcs.hidden_leaderboard_names()
            profiles = [p for p in profiles if p.get("user_name") not in _hidden]
        except Exception:
            pass
        if only_active:
            profiles = [p for p in profiles if p.get("status") in ("RUNNING", "STOPPED_NEW_TRADES")]

        clean_period = str(period or "all").strip().lower()
        if clean_period not in _core.LEADERBOARD_PERIODS:
            clean_period = "all"

        clean_mode = str(mode or "mix").strip().lower()
        if clean_mode in ("ai", "ai_only", "auto", "auto_only", "only_ai"):
            clean_mode = "ai_only"
        elif clean_mode in ("manual", "manual_only", "only_manual"):
            clean_mode = "manual_only"
        else:
            clean_mode = "mix"

        for p in profiles:
            uname = p.get("user_name")
            sess = self.sessions.get(uname)
            if sess:
                ai_ana = sess.get_performance_analytics(execution_type="AUTO")
                man_ana = sess.get_performance_analytics(execution_type="MANUAL")
                p["total_ai_trades"] = ai_ana.get("total_trades", 0)
                p["total_manual_trades"] = man_ana.get("total_trades", 0)
                p["ai_net_pnl"] = ai_ana.get("net_pnl", 0.0)
                p["manual_net_pnl"] = man_ana.get("net_pnl", 0.0)

                init_cap = max(sess.initial_capital, 1.0)
                if clean_mode == "ai_only":
                    p["net_pnl"] = ai_ana.get("net_pnl", 0.0)
                    p["return_pct"] = round((p["net_pnl"] / init_cap) * 100, 2)
                    p["win_rate"] = ai_ana.get("win_rate", 0.0)
                    p["total_trades"] = ai_ana.get("total_trades", 0)
                    p["winning_trades"] = ai_ana.get("winning_trades", 0)
                    p["losing_trades"] = ai_ana.get("losing_trades", 0)
                    p["profit_factor"] = ai_ana.get("profit_factor", 0.0)
                    p["mode_filter"] = "AI_ONLY"
                elif clean_mode == "manual_only":
                    p["net_pnl"] = man_ana.get("net_pnl", 0.0)
                    p["return_pct"] = round((p["net_pnl"] / init_cap) * 100, 2)
                    p["win_rate"] = man_ana.get("win_rate", 0.0)
                    p["total_trades"] = man_ana.get("total_trades", 0)
                    p["winning_trades"] = man_ana.get("winning_trades", 0)
                    p["losing_trades"] = man_ana.get("losing_trades", 0)
                    p["profit_factor"] = man_ana.get("profit_factor", 0.0)
                    p["mode_filter"] = "MANUAL_ONLY"
                else:
                    p["mode_filter"] = "MIX"

                if clean_period != "all":
                    exec_filter = {"ai_only": "AUTO", "manual_only": "MANUAL"}.get(clean_mode)
                    per = sess.get_period_performance(clean_period, execution_type=exec_filter)
                    p["net_pnl"] = per["net_pnl"]
                    p["return_pct"] = round((per["net_pnl"] / init_cap) * 100, 2)
                    p["win_rate"] = per["win_rate"]
                    p["total_trades"] = per["total_trades"]
                    p["winning_trades"] = per["winning_trades"]
                    p["losing_trades"] = per["losing_trades"]
                    p["profit_factor"] = per["profit_factor"]
            else:
                p["mode_filter"] = clean_mode.upper()
                if clean_period != "all":
                    # Profile not loaded in memory: no trade history available for this window
                    for k in ("net_pnl", "return_pct", "win_rate", "profit_factor"):
                        p[k] = 0.0
                    for k in ("total_trades", "winning_trades", "losing_trades"):
                        p[k] = 0
            p["period"] = clean_period

        # Sort by Net PnL (descending), Return % (descending), Win Rate (descending)
        profiles.sort(key=lambda x: (x.get("net_pnl", 0.0), x.get("return_pct", 0.0), x.get("win_rate", 0.0)), reverse=True)
        for idx, p in enumerate(profiles):
            p["rank"] = idx + 1
            net = p.get("net_pnl", 0.0)
            if idx == 0 and net > 0:
                p["badge"] = "🥇 Champion"
            elif idx == 1 and net > 0:
                p["badge"] = "🥈 Runner Up"
            elif idx == 2 and net > 0:
                p["badge"] = "🥉 3rd Place"
            elif net > 0:
                p["badge"] = "⚡ In Profit"
            elif net < 0:
                p["badge"] = "🔻 Drawdown"
            else:
                p["badge"] = "⏸️ Break-even"
        return profiles

    def tick_all_running(self):
        """Evaluates every active user session running concurrently."""
        results = {}
        with self._manager_lock:
            items = [(uname, sess, self.engines.get(uname)) for uname, sess in self.sessions.items()]
        for uname, sess, eng in items:
            if _core._is_test_profile(uname):
                continue
            try:
                # Any profile holding open positions must keep being monitored (SL / target / expiry),
                # including PAUSED, IDLE and COMPLETED ones; tick() only opens new trades when RUNNING.
                if eng and (sess.status in ("RUNNING", "STOPPED_NEW_TRADES") or sess.positions):
                    results[uname] = eng.tick()
            except Exception:
                _core.logger.exception("Paper trading tick failed for profile %s", uname)
        # Write the coalesced disk datastore if a save marked it dirty and the interval elapsed
        try:
            _core.flush_datastore_if_dirty()
        except Exception:
            _core.logger.exception("Paper datastore flush failed")
        return results

    def get_engine_diagnostics(self):
        """Returns live auto-trade diagnostics across all paper & real trading profiles for Super Admin."""
        with self._manager_lock:
            items = [(uname, sess, self.engines.get(uname)) for uname, sess in self.sessions.items()]

        market_open = False
        market_status_str = "UNKNOWN"
        if self.market_status_resolver:
            try:
                st = self.market_status_resolver()
                market_open = bool(st and st.get("is_trading_hours"))
                market_status_str = st.get("market_status", "UNKNOWN") if st else "UNKNOWN"
            except Exception:
                pass

        try:
            from brokers import broker_manager
        except Exception:
            broker_manager = None

        diagnostics = []
        for uname, sess, eng in items:
            if uname.startswith(("UnitTest_", "E2E_", "CC_", "AutoTradeLiveCheck", "RestApi_")):
                continue
            trading_mode = broker_manager.get_trading_mode(uname) if broker_manager else "PAPER"
            broker_client = broker_manager.get_client(uname) if broker_manager else None
            broker_connected = bool(broker_client and broker_client.is_connected)
            broker_name = getattr(broker_client, "broker_name", None) if broker_client else None

            can_trade, can_trade_reason = sess.can_open_new_trade(market_is_open=market_open)
            skip_logs = [
                l for l in (sess.logs or [])
                if l.get("type") in ("AUTO_ENTRY_SKIPPED", "REAL_BROKER_ORDER_FAILED", "REAL_BROKER_SL_WARN", "CIRCUIT_BREAKER_TRIGGERED")
            ][:5]

            diagnostics.append({
                "user_name": uname,
                "status": sess.status,
                "trading_mode": trading_mode,
                "broker_name": broker_name,
                "broker_connected": broker_connected,
                "available_balance": round(float(sess.available_balance or 0.0), 2),
                "account_equity": round(float(sess.account_equity or 0.0), 2),
                "open_positions": len(sess.positions or []),
                "max_open_positions": int(sess.config.get("max_open_positions", 10)),
                "circuit_breaker": bool(getattr(sess, "is_circuit_breaker_triggered", False)),
                "circuit_breaker_reason": getattr(sess, "circuit_breaker_reason", ""),
                "can_open_new_trade": can_trade,
                "can_trade_reason": can_trade_reason,
                "scanned_signals_count": len(sess.scanned_signals or []),
                "last_scan_at": getattr(eng, "last_scan_at", 0.0) if eng else 0.0,
                "last_scan_duration_sec": getattr(eng, "last_scan_duration_sec", 0.0) if eng else 0.0,
                "last_scan_timed_out": getattr(eng, "last_scan_timed_out", False) if eng else False,
                "last_skip_reason": getattr(eng, "last_skip_reason", None) if eng else None,
                "last_auto_trade_at": getattr(eng, "last_auto_trade_at", 0.0) if eng else 0.0,
                "last_tick_at": getattr(sess, "last_tick_at", 0.0),
                "recent_issues": skip_logs,
            })

        diagnostics.sort(key=lambda d: (0 if d["status"] == "RUNNING" else 1, -d["open_positions"], d["user_name"]))
        return {
            "market_is_open": market_open,
            "market_status": market_status_str,
            "total_profiles": len(diagnostics),
            "running_count": sum(1 for d in diagnostics if d["status"] == "RUNNING"),
            "blocked_count": sum(1 for d in diagnostics if d["status"] == "RUNNING" and (not d["can_open_new_trade"] or d["last_skip_reason"])),
            "profiles": diagnostics,
        }
