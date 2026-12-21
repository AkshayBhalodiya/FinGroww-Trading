"""PaperTradingSession — split out of fingroww_paper_engine.py.

Module-level helpers/state are reached through `_core` at call time so that
`patch("fingroww_paper_engine.<name>")` in tests keeps working. Import the class
from fingroww_paper_engine (the public entry point), not from here.
"""

import math
import re
import sqlite3
import threading
import time
import uuid
from datetime import timedelta

import fingroww_paper_engine as _core



def _tick05(value):
    """Round a price to the NSE 0.05 tick so orders never carry values like 76.72000000000116."""
    return round(round(float(value) / 0.05) * 0.05, 2)


class PaperTradingSession:
    """Manages virtual capital, open positions, closed trade history, and execution state for a user."""

    def __init__(self, user_name="Akshay", session_id=None, config=None, db=None, user_id=None):
        self._state_lock = threading.RLock()
        self.user_name = (user_name or "Akshay").strip()
        stable_user_id = uuid.uuid5(uuid.NAMESPACE_URL, f"fingroww-paper-user:{self.user_name.casefold()}").hex[:12].upper()
        self.user_id = user_id or f"USR-{stable_user_id}"
        self.session_id = session_id or f"PTS-{self.user_name[:4].upper()}-{int(time.time())}"
        self.db = db
        self.status = "IDLE" # IDLE, RUNNING, PAUSED, STOPPED_NEW_TRADES
        self.created_at = _core.get_ist_str()
        self.last_updated = _core.get_ist_str()
        self.last_tick_at = 0.0

        # Circuit Breaker state
        self.is_circuit_breaker_triggered = False
        self.circuit_breaker_reason = ""
        self.circuit_breaker_triggered_at = None

        # Configuration defaults
        self.config = {
            "initial_capital": 100000.0,
            "instruments": ["EQUITY"],  # cash equity only by default; options and futures are opt-in
            "market_caps": ["LARGE_CAP", "MID_CAP", "SMALL_CAP"],
            "market": "NSE",
            "trading_style": "HIGH_WINRATE", # HIGH_WINRATE, INTRADAY, SCALPING, SWING, POSITIONAL, LONG_TERM
            "holding_duration_mins": 1440, # 1 Day (1440 mins) default; 1, 5, 15, 30, 60, days, weeks, months, or -1 (Open/Target)
            "risk_profile": "MODERATE", # CONSERVATIVE, MODERATE, AGGRESSIVE
            "max_risk_per_trade_pct": 1.0,
            "daily_loss_limit_inr": None,
            "max_daily_drawdown_pct": _core.DEFAULT_MAX_DAILY_DD_PCT, # Daily Max Drawdown Circuit Breaker limit %
            "circuit_breaker_action": "HALT_NEW", # HALT_NEW or CLOSE_ALL
            "tsl_mode": "TIERED", # TIERED (Breakeven/Lock) or DYNAMIC (continuous trail)
            "tsl_trail_pct": 1.5,
            "max_open_positions": 5,
            "min_confidence_score": 75,
            "max_total_exposure_pct": 30.0,
            "auto_square_off_time": "15:15",
            "auto_stop_on_exit": False, # If True, engine automatically stops after all positions exit
            "telegram_alerts_enabled": False,
        }
        if config:
            self.config.update(config)

        # Financial Balances
        cap = float(self.config.get("initial_capital", 100000.0))
        self.initial_capital = cap
        self.available_balance = cap
        self.allocated_margin = 0.0
        self.realized_pnl = 0.0
        self.unrealized_pnl = 0.0
        self.total_pnl = 0.0
        self.total_charges = 0.0
        self.total_slippage = 0.0
        self.account_equity = cap
        self.peak_equity = cap
        self.max_drawdown_inr = 0.0
        self.max_drawdown_pct = 0.0

        # Daily risk window: peak_equity / max_drawdown_* above track the CURRENT IST trading day and
        # are reset at each new day so the "daily" circuit breaker never blocks a profile forever.
        self.trading_day = None
        self.day_start_total_pnl = 0.0
        self.lifetime_max_drawdown_inr = 0.0
        self.lifetime_max_drawdown_pct = 0.0
        self._circuit_breaker_manually_reset = False

        # Data stores
        self.positions = []       # Active open trades
        self.closed_trades = []   # Completed trade records
        self.logs = []            # Decision and audit logs
        self.scanned_signals = [] # Recent AI trade setups evaluated
        self._db_load_error = False
        self._synced_closed_trade_ids = set()      # trade_ids already in MongoDB paper_trades
        self._sqlite_synced_trade_ids = set()      # trade_ids already in SQLite paper_trades_history
        self._history_reset_at = None              # "YYYY-mm-dd HH:MM:SS" IST of last reset(); older trades are ignored
        self._last_saved_at = 0.0
        self._last_saved_signature = None
        self._sl_cooldowns = {}   # {base_symbol: last_sl_exit_ts}

        # Try to restore from database if exists
        self._restored_from_db = self.load_from_db()

        if not self.logs:
            self.log_event("SESSION_INIT", f"Trader profile [{self.user_name}] initialized with Rs.{cap:,.2f} virtual capital.")

    def log_event(self, event_type, message, details=None):
        entry = {
            "id": f"LOG-{int(time.time()*1000)%1000000}",
            "timestamp": _core.get_ist_str(),
            "type": event_type,
            "message": message,
            "details": details or {},
        }
        self.logs.insert(0, entry)
        if len(self.logs) > 150:
            self.logs.pop()

    @_core._session_locked
    def update_config(self, new_config):
        if not new_config:
            return
        for k in ["instruments", "market_caps", "market", "trading_style", "holding_duration_mins", "risk_profile",
                  "max_risk_per_trade_pct", "daily_loss_limit_inr", "max_open_positions",
                  "auto_stop_on_exit", "stop_loss_pct", "target_pct", "max_daily_drawdown_pct",
                  "circuit_breaker_action", "tsl_mode", "tsl_trail_pct", "telegram_bot_token",
                  "telegram_chat_id", "telegram_alerts_enabled"]:
            if k in new_config:
                self.config[k] = new_config[k]

        # Risk profile adjustments
        rp = self.config.get("risk_profile", "MODERATE")
        if rp == "CONSERVATIVE":
            self.config["max_risk_per_trade_pct"] = 0.5
            self.config["min_rr"] = 2.0
        elif rp == "AGGRESSIVE":
            self.config["max_risk_per_trade_pct"] = 2.0
            self.config["min_rr"] = 1.5
        else: # MODERATE
            self.config["max_risk_per_trade_pct"] = 1.0
            self.config["min_rr"] = 1.8

        self.last_updated = _core.get_ist_str()
        self.log_event("CONFIG_UPDATE", f"Trading configuration updated. Risk profile: {rp}, Max trades: {self.config['max_open_positions']}")

    @_core._session_locked
    def reset_circuit_breaker(self):
        """Manually resets the daily drawdown circuit breaker to allow new trades."""
        self.is_circuit_breaker_triggered = False
        self.circuit_breaker_reason = ""
        self.circuit_breaker_triggered_at = None
        self.max_drawdown_inr = 0.0
        self.max_drawdown_pct = 0.0
        self.peak_equity = self.account_equity
        self._circuit_breaker_manually_reset = True
        self.status = "RUNNING"
        self.log_event("CIRCUIT_BREAKER_RESET", "Daily Max Drawdown Circuit Breaker manually reset. Trading allowed and resumed.")

    @_core._session_locked
    def start(self):
        self.status = "RUNNING"
        self.log_event("SESSION_START", "AI Auto Paper Trading engine started. Autonomous execution active.")

    @_core._session_locked
    def pause(self):
        self.status = "PAUSED"
        self.log_event("SESSION_PAUSED", "Trading paused. Existing positions remain monitored but no new entries will be taken.")

    @_core._session_locked
    def resume(self):
        self.status = "RUNNING"
        self.log_event("SESSION_RESUMED", "Trading resumed. Autonomous scanning and entry reactivated.")

    @_core._session_locked
    def stop_new_trades(self):
        self.status = "STOPPED_NEW_TRADES"
        self.log_event("SESSION_STOP_NEW", "Stopped new trades. Monitoring open positions until target, stop loss, or duration exit.")

    @_core._session_locked
    def reset(self, initial_capital=None):
        if initial_capital is not None:
            self.config["initial_capital"] = max(0.0, float(initial_capital))
        cap = float(self.config.get("initial_capital", 100000.0))
        self.initial_capital = cap
        self.available_balance = cap
        self.allocated_margin = 0.0
        self.realized_pnl = 0.0
        self.unrealized_pnl = 0.0
        self.total_pnl = 0.0
        self.total_charges = 0.0
        self.total_slippage = 0.0
        self.account_equity = cap
        self.peak_equity = cap
        self.max_drawdown_inr = 0.0
        self.max_drawdown_pct = 0.0
        self.positions = []
        self.closed_trades = []
        self._synced_closed_trade_ids.clear()
        self._sqlite_synced_trade_ids.clear()
        # Trade history now lives in per-trade stores, so a reset must clear those too, or the old
        # trades would be merged back in on the next load. The timestamp guards against a store
        # that is unreachable right now.
        self._history_reset_at = _core.get_ist_now().strftime("%Y-%m-%d %H:%M:%S")
        self._purge_persisted_trade_history()
        self.status = "IDLE"
        self.is_circuit_breaker_triggered = False
        self.circuit_breaker_reason = ""
        self.circuit_breaker_triggered_at = None
        self.trading_day = None
        self.day_start_total_pnl = 0.0
        self.lifetime_max_drawdown_inr = 0.0
        self.lifetime_max_drawdown_pct = 0.0
        self._circuit_breaker_manually_reset = False
        self.log_event("SESSION_RESET", f"Paper trading session reset. Capital restored to ₹{cap:,.2f}.")

    @_core._session_locked
    def roll_trading_day_if_needed(self):
        """
        Starts a fresh daily risk window on the first check of each new IST day:
        clears the circuit breaker, re-bases daily drawdown on current equity and daily P&L on current total P&L.
        Returns True when a rollover happened.
        """
        today = _core.get_ist_now().strftime("%Y-%m-%d")
        if self.trading_day == today:
            return False
        if self.trading_day is None:
            # Brand-new in-memory session: adopt today as its first trading day without discarding state.
            self.trading_day = today
            return False

        was_halted = bool(self.is_circuit_breaker_triggered)
        self.trading_day = today
        self.day_start_total_pnl = float(self.total_pnl or 0.0)
        self.peak_equity = self.account_equity
        self.max_drawdown_inr = 0.0
        self.max_drawdown_pct = 0.0
        self.is_circuit_breaker_triggered = False
        self.circuit_breaker_reason = ""
        self.circuit_breaker_triggered_at = None
        self._circuit_breaker_manually_reset = False
        self.log_event(
            "DAILY_RISK_RESET",
            "New trading day: daily drawdown & loss limits reset"
            + (" and circuit breaker cleared." if was_halted else "."),
        )
        return True

    def can_open_new_trade(self, is_manual=False, market_is_open=False):
        """Enforces pre-trade risk supervisor checks."""
        self.roll_trading_day_if_needed()

        # 1. Circuit Breaker Check
        if getattr(self, "is_circuit_breaker_triggered", False):
            return False, f"CIRCUIT_BREAKER_ACTIVE: {getattr(self, 'circuit_breaker_reason', 'Daily Max Drawdown breached.')}"

        # 1b. Admin kill switch: stops automatic entries for everyone. Manual trades stay allowed.
        if not is_manual:
            try:
                from backend.services import trading_control_service as _tcs
                _lim = _tcs.get_ai_limits()
                if _lim.get("kill_switch"):
                    return False, f"KILL_SWITCH_ACTIVE: automatic trading is paused by an administrator ({_lim.get('kill_reason') or 'no reason given'})."
            except Exception:
                pass

        # 2. Daily Max Drawdown Check
        max_dd_limit = float(self.config.get("max_daily_drawdown_pct") or _core.DEFAULT_MAX_DAILY_DD_PCT)
        if self._get_connected_real_broker():
            max_dd_limit = min(max_dd_limit, _core.REAL_MODE_MAX_DAILY_DD_PCT)
        current_dd_inr = max(0.0, self.peak_equity - self.account_equity)
        current_dd_pct = (current_dd_inr / self.peak_equity * 100.0) if self.peak_equity > 0 else 0.0
        # If max_drawdown_pct was manually set or exceeds limit, check current drawdown or active breaker
        effective_dd_pct = max(current_dd_pct, self.max_drawdown_pct)
        if max_dd_limit > 0 and current_dd_pct >= max_dd_limit:
            self.is_circuit_breaker_triggered = True
            self.circuit_breaker_reason = f"Daily max drawdown reached {current_dd_pct:.1f}% (Limit: {max_dd_limit:.1f}%). New trades halted."
            self.circuit_breaker_triggered_at = _core.get_ist_str()
            self.log_event("CIRCUIT_BREAKER_TRIGGERED", self.circuit_breaker_reason)
            _core.send_telegram_alert(f"⚠️ <b>FinGroww Circuit Breaker</b>: {self.circuit_breaker_reason}", self.config)
            return False, self.circuit_breaker_reason
        elif max_dd_limit > 0 and not getattr(self, "_circuit_breaker_manually_reset", False) and self.max_drawdown_pct >= max_dd_limit:
            self.is_circuit_breaker_triggered = True
            self.circuit_breaker_reason = f"Daily max drawdown reached {self.max_drawdown_pct:.1f}% (Limit: {max_dd_limit:.1f}%). New trades halted."
            self.circuit_breaker_triggered_at = _core.get_ist_str()
            self.log_event("CIRCUIT_BREAKER_TRIGGERED", self.circuit_breaker_reason)
            _core.send_telegram_alert(f"⚠️ <b>FinGroww Circuit Breaker</b>: {self.circuit_breaker_reason}", self.config)
            return False, self.circuit_breaker_reason

        if not is_manual and not market_is_open:
            if self.status != "RUNNING":
                return False, f"Session is in {self.status} state."

            ist = _core.get_ist_now()
            cur_mins = ist.hour * 60 + ist.minute
            if ist.weekday() >= 5 or cur_mins < 555 or cur_mins >= 915:
                return False, "New trades are allowed only on NSE weekdays from 09:15 to 15:15 IST."

        # Max open positions check
        max_pos = int(self.config.get("max_open_positions", 10))
        if len(self.positions) >= max_pos:
            return False, f"Maximum concurrent positions reached ({len(self.positions)}/{max_pos})."

        # Daily loss limit check (if configured) — measured on TODAY's P&L, not lifetime P&L
        daily_loss_limit = self.config.get("daily_loss_limit_inr")
        if daily_loss_limit is not None and float(daily_loss_limit) > 0:
            todays_pnl = float(self.total_pnl or 0.0) - float(self.day_start_total_pnl or 0.0)
            if todays_pnl <= -float(daily_loss_limit):
                return False, f"Daily max loss limit ₹{float(daily_loss_limit):,.2f} breached. New trades halted."

        # Available capital check (only enforce virtual balance in PAPER mode; REAL mode checks live broker funds)
        if not self._get_connected_real_broker() and self.available_balance < 3000.0:
            return False, "Insufficient virtual balance for required margin."

        return True, "All pre-trade risk checks passed."

    @staticmethod
    def _calculate_option_current_price(pos, raw_spot_price):
        """
        Calculates estimated option premium from underlying spot price movement.
        Prevents raw index spot price (e.g. 23,054) from being used as option current/exit price (e.g. 230).
        Uses delta sensitivity (default ATM delta = 0.50).
        """
        try:
            entry_premium = float(pos.get("original_entry_price") or pos.get("entry_price", 0.0))
            if entry_premium <= 0:
                entry_premium = float(pos.get("entry_price", 100.0))

            opt_type = pos.get("option_type")
            sym = pos.get("symbol", "").upper()
            if not opt_type:
                opt_type = "PE" if "PE" in sym else "CE"
            else:
                opt_type = opt_type.upper()

            underlying_entry = float(pos.get("underlying_entry_price") or pos.get("underlying_price") or 0.0)
            if underlying_entry <= 0:
                underlying_entry = float(raw_spot_price)

            delta = float(pos.get("delta") or 0.50)
            spot_diff = float(raw_spot_price) - underlying_entry

            if opt_type == "PE":
                curr_premium = entry_premium - (spot_diff * delta)
            else:  # CE
                curr_premium = entry_premium + (spot_diff * delta)

            # Option premium cannot drop below minimum tick (0.05)
            return max(0.05, round(curr_premium, 2))
        except Exception as exc:
            _core.logger.warning("Error calculating option current price for %s: %s", pos.get("symbol"), exc)
            return float(pos.get("current_price") or pos.get("entry_price") or 100.0)

    @_core._session_locked
    def execute_trade(self, setup, quote_resolver=None, market_is_open=False, option_quote_resolver=None, is_manual=False):
        """Executes a paper order with realistic slippage, margin allocation, and charges."""
        is_manual = is_manual or setup.get("is_manual", False) or setup.get("allow_offline", False)
        if not is_manual:
            try:
                from agents.decision_execution_agents import RiskManagerAgent
                ks = RiskManagerAgent.get_kill_switch(getattr(self, "user_name", None))
                if ks and ks.active:
                    return None, f"Kill switch active ({ks.scope}): {ks.reason or 'Auto-trading halted'}."
            except Exception:
                pass
        if not market_is_open and not is_manual:
            return None, "NSE market is closed or its status is unavailable; no trade was opened."
        can_trade, reason = self.can_open_new_trade(is_manual=is_manual, market_is_open=market_is_open)
        if not can_trade:
            return None, reason

        sym = setup["symbol"]
        inst_type = setup.get("instrument_type", "EQUITY")
        side = setup.get("side", "BUY")
        raw_entry = float(setup["entry_price"])
        sl = float(setup["stop_loss"])
        tp = float(setup["target_price"])
        holding_duration_mins = float(self.config.get("holding_duration_mins", 1440))
        risk_distance = float(setup.get("risk_distance") or abs(raw_entry - sl))
        reward_risk = float(setup.get("reward_risk") or self.config.get("min_rr", 1.8))

        supported_types = ("EQUITY", "INDEX_FUTURES", "INDEX_OPTIONS", "STOCK_FUTURES", "STOCK_OPTIONS")
        if side not in ("BUY", "SELL") or inst_type not in supported_types:
            return None, f"Instrument type [{inst_type}] is not supported for auto trading."
        live_quote = None
        if quote_resolver:
            base_sym = setup.get("base_symbol", sym)
            try:
                live_quote = quote_resolver(base_sym)
            except Exception as exc:
                _core.logger.warning("Live entry quote failed for %s: %s", base_sym, exc)
                return None, f"Could not get a fresh quote for {base_sym}."
            if not _core._is_fresh_nse_quote(live_quote):
                return None, f"Could not get a fresh quote for {base_sym}; no trade was opened."
            if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                # Prefer live NSE option chain contract LTP over synthesized spot percentage
                raw_entry = float(setup["entry_price"])
                if option_quote_resolver and setup.get("strike"):
                    try:
                        opt_q = option_quote_resolver(
                            base_sym,
                            setup.get("strike"),
                            setup.get("option_type") or ("PE" if "PE" in sym.upper() else "CE"),
                            setup.get("expiry_date"),
                        )
                        if opt_q and _core._is_fresh_nse_quote(opt_q) and float(opt_q.get("lastPrice") or 0) > 0:
                            raw_entry = float(opt_q["lastPrice"])
                        elif not is_manual:
                            scan_age = time.time() - float(setup.get("scanned_at") or 0.0)
                            if scan_age <= 90.0 and raw_entry > 0:
                                spot_now = float(live_quote.get("lastPrice") or 0.0)
                                spot_scan = float(setup.get("underlying_entry_price") or setup.get("underlying_price") or spot_now)
                                opt_type_str = (setup.get("option_type") or ("PE" if "PE" in sym.upper() else "CE")).upper()
                                delta_sign = -1.0 if opt_type_str == "PE" else 1.0
                                delta_val = float(setup.get("delta") or 0.50)
                                raw_entry = max(0.05, round(raw_entry + (spot_now - spot_scan) * delta_val * delta_sign, 2))
                            else:
                                return None, f"Could not get a fresh live NSE option quote for {sym}; no trade was opened."
                    except Exception as exc:
                        _core.logger.warning("Live option entry quote failed for %s: %s", sym, exc)
                        if not is_manual:
                            scan_age = time.time() - float(setup.get("scanned_at") or 0.0)
                            if scan_age <= 90.0 and raw_entry > 0:
                                spot_now = float(live_quote.get("lastPrice") or 0.0)
                                spot_scan = float(setup.get("underlying_entry_price") or setup.get("underlying_price") or spot_now)
                                opt_type_str = (setup.get("option_type") or ("PE" if "PE" in sym.upper() else "CE")).upper()
                                delta_sign = -1.0 if opt_type_str == "PE" else 1.0
                                delta_val = float(setup.get("delta") or 0.50)
                                raw_entry = max(0.05, round(raw_entry + (spot_now - spot_scan) * delta_val * delta_sign, 2))
                            else:
                                return None, f"Live option quote error for {sym}; no trade was opened."

                orig_scanned_entry = float(setup.get("entry_price") or 0.0)
                structural_tp = float(setup.get("target_price") or 0.0)

                # ANTI-CHASING GUARD (OPTIONS):
                # Reject if option already reached or consumed > 60% of the target,
                # or if the option price surged > 10% above scan price while queued.
                if not is_manual and orig_scanned_entry > 0 and structural_tp > orig_scanned_entry:
                    if raw_entry >= structural_tp:
                        return None, f"Late entry skipped: {sym} target already reached (LTP ₹{raw_entry:.2f} >= ₹{structural_tp:.2f})."
                    move_consumed_pct = ((raw_entry - orig_scanned_entry) / (structural_tp - orig_scanned_entry)) * 100.0
                    price_surge_pct = ((raw_entry - orig_scanned_entry) / orig_scanned_entry) * 100.0
                    if move_consumed_pct > 60.0 or price_surge_pct > 10.0:
                        _core.logger.info("Chasing Guard: %s drifted +%.1f%% (consumed %.1f%% of move). Skipping late entry.", sym, price_surge_pct, move_consumed_pct)
                        return None, f"Late entry skipped: {sym} surged +{price_surge_pct:.1f}% (chasing guard)."

                risk_distance = float(setup.get("risk_distance") or round(raw_entry * 0.25, 2))
                if risk_distance >= raw_entry:
                    risk_distance = round(raw_entry * 0.25, 2)
                reward_risk = float(setup.get("reward_risk", self.config.get("min_rr", 1.8)))

                # Structural target consistency: maintain original target and dynamically tighten stop loss
                if structural_tp > raw_entry and reward_risk > 0:
                    tp = structural_tp
                    remaining_gain = tp - raw_entry
                    dynamic_risk = min(risk_distance, remaining_gain / reward_risk)
                    sl = max(0.05, round(raw_entry - dynamic_risk, 2))
                else:
                    sl = max(0.05, round(raw_entry - risk_distance, 2))
                    tp = round(raw_entry + (risk_distance * reward_risk), 2)
            else:
                raw_entry = float(live_quote["lastPrice"])
                raw_sl = float(setup.get("stop_loss", 0.0))
                calc_dist = abs(raw_entry - raw_sl) if raw_sl > 0 else 0.0
                risk_distance = float(setup.get("risk_distance") or calc_dist)
                raw_tp = float(setup.get("target_price", 0.0))
                calc_rr = round(abs(raw_tp - raw_entry) / max(risk_distance, 0.01), 2) if raw_tp > 0 and risk_distance > 0 else 0.0
                reward_risk = float(setup.get("reward_risk") or calc_rr or self.config.get("min_rr", 1.8))
                if risk_distance <= 0 or reward_risk <= 0:
                    return None, f"Invalid ATR risk levels for {sym}; no trade was opened."
                
                structural_tp = float(setup.get("target_price") or 0.0)
                if side == "BUY":
                    if structural_tp > raw_entry:
                        tp = structural_tp
                        remaining_gain = tp - raw_entry
                        dynamic_risk = min(risk_distance, remaining_gain / reward_risk)
                        sl = round(raw_entry - dynamic_risk, 2)
                    else:
                        sl = raw_entry - risk_distance
                        tp = raw_entry + (risk_distance * reward_risk)
                else:
                    if 0 < structural_tp < raw_entry:
                        tp = structural_tp
                        remaining_gain = raw_entry - tp
                        dynamic_risk = min(risk_distance, remaining_gain / reward_risk)
                        sl = round(raw_entry + dynamic_risk, 2)
                    else:
                        sl = raw_entry + risk_distance
                        tp = raw_entry - (risk_distance * reward_risk)

        # Check for duplicate open trade on identical symbol
        for pos in self.positions:
            if pos["symbol"] == sym and pos["side"] == side:
                return None, f"Position already active for {sym} {side}."

        # Apply realistic execution slippage
        exec_price = _core.PaperTradeCostModel.apply_slippage(raw_entry, side, inst_type)
        slippage_amt = round(abs(exec_price - raw_entry), 2)

        if quote_resolver:
            if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                sl = max(0.05, round(exec_price - risk_distance, 2))
                tp = round(exec_price + (risk_distance * reward_risk), 2)
            else:
                structural_tp = float(setup.get("target_price") or 0.0)
                if side == "BUY":
                    if structural_tp > exec_price:
                        tp = structural_tp
                        remaining_gain = tp - exec_price
                        dynamic_risk = min(risk_distance, remaining_gain / reward_risk)
                        sl = round(exec_price - dynamic_risk, 2)
                    else:
                        sl = round(exec_price - risk_distance, 2)
                        tp = round(exec_price + (risk_distance * reward_risk), 2)
                else:
                    if 0 < structural_tp < exec_price:
                        tp = structural_tp
                        remaining_gain = exec_price - tp
                        dynamic_risk = min(risk_distance, remaining_gain / reward_risk)
                        sl = round(exec_price + dynamic_risk, 2)
                    else:
                        sl = round(exec_price + risk_distance, 2)
                        tp = round(exec_price - (risk_distance * reward_risk), 2)

        # Apply user-configured per-trade Stop Loss % and Target %
        cfg_sl_pct = self.config.get("stop_loss_pct")
        cfg_tp_pct = self.config.get("target_pct")

        if cfg_sl_pct is not None and float(cfg_sl_pct) > 0:
            user_sl = float(cfg_sl_pct)
            if side == "BUY":
                sl = max(0.05, round(exec_price * (1.0 - (user_sl / 100.0)), 2))
            else:
                sl = round(exec_price * (1.0 + (user_sl / 100.0)), 2)

        if cfg_tp_pct is not None and str(cfg_tp_pct).strip() != "" and float(cfg_tp_pct) > 0:
            user_tp = float(cfg_tp_pct)
            if side == "BUY":
                tp = round(exec_price * (1.0 + (user_tp / 100.0)), 2)
            else:
                tp = max(0.05, round(exec_price * (1.0 - (user_tp / 100.0)), 2))

        if side == "BUY" and not sl < exec_price < tp:
            return None, f"Invalid stop-loss or target relative to live entry for {sym}."
        if side == "SELL" and not tp < exec_price < sl:
            return None, f"Invalid stop-loss or target relative to live entry for {sym}."

        # Risk calculation
        risk_per_unit = abs(exec_price - sl)
        if risk_per_unit <= 0:
            risk_per_unit = max(exec_price * 0.01, 1.0)

        # Determine effective capital & available balance (REAL broker funds in REAL mode; virtual in PAPER mode)
        real_client_active = self._get_connected_real_broker()
        eff_initial_cap = self.initial_capital
        eff_avail_bal = self.available_balance
        if real_client_active:
            try:
                ok_rf, rf_data, _ = real_client_active.get_funds()
                if ok_rf and isinstance(rf_data, dict) and rf_data.get("available_cash") is not None:
                    eff_avail_bal = float(rf_data.get("available_cash") or 0.0)
                    eff_initial_cap = float(rf_data.get("total_balance") or (eff_avail_bal + float(rf_data.get("used_margin") or 0.0)))
            except Exception:
                pass

        # Position Sizing based on risk profile
        risk_pct = float(self.config.get("max_risk_per_trade_pct", 1.0)) / 100.0
        max_risk_inr = eff_initial_cap * risk_pct
        max_qty_by_risk = math.floor(max_risk_inr / risk_per_unit)

        # Max margin allowed for this trade: 35% of current available balance
        max_margin = eff_avail_bal * 0.35
        base_sym = setup.get("base_symbol", sym)
        lot_size = _core.LOT_SIZES.get(sym.upper()) or _core.LOT_SIZES.get(base_sym.upper())
        if not lot_size:
            for k, v in _core.LOT_SIZES.items():
                if k in sym.upper() or k in base_sym.upper():
                    lot_size = v
                    break
        lot_size = lot_size or 1

        product_type = "FUT"
        is_long_term = False
        is_intraday = False
        if "FUTURE" in inst_type:
            # Futures intraday MIS margin (~10% in Indian market)
            margin_per_unit = exec_price * 0.10
            max_qty_by_margin = math.floor(max_margin / margin_per_unit) if margin_per_unit > 0 else 0
            raw_lots = math.floor(min(max_qty_by_risk, max_qty_by_margin) / lot_size)
            if raw_lots < 1:
                # A forced single lot must not blow far past the per-trade risk budget on auto entries.
                if not is_manual and lot_size * risk_per_unit > 2 * max_risk_inr:
                    return None, f"1 lot of {sym} Futures risks Rs.{lot_size * risk_per_unit:,.0f}, above 2x the Rs.{max_risk_inr:,.0f} per-trade limit"
                req_margin = lot_size * margin_per_unit
                if eff_avail_bal >= req_margin:
                    lots = 1
                else:
                    return None, f"Insufficient margin for 1 lot of {sym} Futures (requires Rs.{req_margin:,.2f}, available Rs.{eff_avail_bal:,.2f})"
            else:
                lots = raw_lots
            actual_qty = lots * lot_size
            allocated_capital = round(actual_qty * margin_per_unit, 2)
        elif "OPTION" in inst_type:
            # Option buying requires 100% premium margin
            premium = exec_price
            max_qty_by_margin = math.floor(max_margin / premium) if premium > 0 else 0
            raw_lots = math.floor(min(max_qty_by_risk, max_qty_by_margin) / lot_size)
            if raw_lots < 1:
                req_margin = lot_size * premium
                if eff_avail_bal >= req_margin:
                    lots = 1
                else:
                    return None, f"Insufficient margin for 1 lot of {sym} Options (requires Rs.{req_margin:,.2f}, available Rs.{eff_avail_bal:,.2f})"
            else:
                lots = raw_lots
            actual_qty = lots * lot_size
            allocated_capital = round(actual_qty * premium, 2)
        else: # EQUITY
            is_long_term = (
                self.config.get("trading_style") == "LONG_TERM"
                or holding_duration_mins >= 375
                or setup.get("is_long_term", False)
                or setup.get("product_type") == "CNC"
            )
            if is_long_term:
                # Long-Term CNC Cash Delivery requires 100% margin upfront (no leverage)
                margin_per_unit = exec_price * 1.0
                product_type = "CNC"
                is_intraday = False
            else: # Intraday MIS (5x leverage approx)
                margin_per_unit = exec_price * 0.20
                product_type = "MIS"
                is_intraday = True

            max_qty_by_margin = math.floor(max_margin / margin_per_unit) if margin_per_unit > 0 else 1
            actual_qty = max(1, min(max_qty_by_risk, max_qty_by_margin))
            lots = 1
            allocated_capital = round(actual_qty * margin_per_unit, 2)

        # Entry charges (delivery charges model for CNC equity)
        is_delivery = inst_type == "EQUITY" and is_long_term
        entry_costs = _core.PaperTradeCostModel.calculate_charges(inst_type, side, exec_price, actual_qty, is_delivery=is_delivery)
        required_balance = round(allocated_capital + entry_costs["total"], 2)
        if required_balance > eff_avail_bal:
            bal_label = "real broker balance" if real_client_active else "virtual balance"
            return None, (
                f"Insufficient {bal_label}. Required ₹{required_balance:,.2f} "
                f"including charges, available ₹{eff_avail_bal:,.2f}."
            )

        # Margin and entry charges are both unavailable once the order is filled.
        self.available_balance = round(self.available_balance - required_balance, 2)
        self.allocated_margin += allocated_capital
        self.total_charges += entry_costs["total"]
        self.total_slippage += (slippage_amt * actual_qty)

        now_ist = _core.get_ist_now()
        if holding_duration_mins > 0:
            target_exit_dt = now_ist + timedelta(seconds=int(holding_duration_mins * 60))
            target_exit_str = target_exit_dt.strftime("%Y-%m-%d %H:%M:%S")
            target_exit_ts = time.time() + (holding_duration_mins * 60)
            dur_display = _core.format_duration_display(int(holding_duration_mins * 60))
        else:
            target_exit_str = "OPEN"
            target_exit_ts = 0.0
            dur_display = "Until Target/SL"

        if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
            underlying_entry = float(live_quote["lastPrice"]) if (quote_resolver and live_quote) else float(setup.get("underlying_price") or 0.0)
            opt_type = setup.get("option_type")
            raw_s = setup.get("strike") or 0
            try:
                fs = float(raw_s)
                strike = int(fs) if fs == int(fs) else round(fs, 2)
            except (TypeError, ValueError):
                strike = 0
            if not opt_type or not strike:
                m = re.search(r'(\d+(?:\.\d+)?)\s*(CE|PE)', sym.upper())
                if m:
                    if not strike:
                        ms = float(m.group(1))
                        strike = int(ms) if ms == int(ms) else round(ms, 2)
                    if not opt_type:
                        opt_type = m.group(2)
            if not opt_type:
                opt_type = "CE" if "CE" in sym.upper() else ("PE" if "PE" in sym.upper() else "CE")
            if underlying_entry <= 0 and strike > 0:
                underlying_entry = float(strike)
            delta = float(setup.get("delta") or 0.50)
        else:
            underlying_entry = None
            opt_type = None
            strike = None
            delta = None
            opt_pcr = None
            opt_oi = None

        trade_id = f"PT-{now_ist.strftime('%m%d')}-{uuid.uuid4().hex[:8].upper()}"
        position = {
            "trade_id": trade_id,
            "symbol": sym,
            "base_symbol": setup.get("base_symbol", sym),
            "name": setup.get("name", sym),
            "instrument_type": inst_type,
            "product_type": product_type if inst_type == "EQUITY" else ("OPT" if "OPTION" in inst_type else "FUT"),
            "execution_type": "MANUAL" if is_manual else "AUTO",
            "market_cap": setup.get("market_cap", "LARGE_CAP"),
            "is_delivery": is_delivery,
            "is_long_term": is_long_term if inst_type == "EQUITY" else False,
            "side": side,
            "entry_time": now_ist.strftime("%Y-%m-%d %H:%M:%S"),
            "entry_timestamp": time.time(),
            "target_exit_time": target_exit_str,
            "target_exit_timestamp": target_exit_ts,
            "holding_duration_mins": holding_duration_mins,
            "holding_duration_display": dur_display,
            "is_intraday": is_intraday if inst_type == "EQUITY" else (holding_duration_mins <= 375),
            "entry_price": exec_price,
            "original_entry_price": raw_entry,
            "current_price": exec_price,
            "underlying_entry_price": underlying_entry,
            "option_type": opt_type,
            "strike": strike,
            "expiry_date": setup.get("expiry_date"),
            "expiry_kind": setup.get("expiry_kind"),
            "expiry_label": setup.get("expiry_label"),
            "delta": delta,
            "quantity": actual_qty,
            "lots": lots if ("FUTURE" in inst_type or "OPTION" in inst_type) else 1,
            "lot_size": lot_size,
            "allocated_margin": allocated_capital,
            "used_amount": allocated_capital,
            "target_price": tp,
            "stop_loss": sl,
            "initial_stop_loss": sl,
            "stop_loss_pct": float(cfg_sl_pct) if (cfg_sl_pct is not None and float(cfg_sl_pct) > 0) else None,
            "target_pct": float(cfg_tp_pct) if (cfg_tp_pct is not None and str(cfg_tp_pct).strip() != "" and float(cfg_tp_pct) > 0) else None,
            "trailing_state": "INITIAL",
            "trailing_label": "Standard SL Active",
            "risk_reward": round(abs(tp - exec_price) / risk_per_unit, 2) if (tp is not None and tp > 0) else None,
            "max_risk_inr": round(actual_qty * risk_per_unit, 2),
            "strategy": setup.get("strategy", "AI Quantitative Momentum"),
            "confidence_score": setup.get("confidence_score", 84),
            "signal_rationale": setup.get("rationale"),
            "signal_indicators": setup.get("signal_indicators", {}),
            "market_data_source": setup.get("market_data_source", "MANUAL"),
            "market_data_timestamp": setup.get("market_data_timestamp"),
            "risk_distance": round(risk_per_unit, 4),
            "status": "OPEN",
            "unrealized_pnl": 0.0,
            "pnl_pct": 0.0,
            "entry_charges": entry_costs["total"],
            "total_charges": entry_costs["total"],
            "slippage": round(slippage_amt * actual_qty, 2),
            "last_updated": _core.get_ist_str(),
        }

        real_ok, real_order, real_err = self._execute_real_broker_order(
            sym=sym,
            quantity=actual_qty,
            side=side,
            inst_type=inst_type,
            exec_price=exec_price,
            stop_loss=sl,
            target_price=tp,
            tag="FINGROWW_AI_AUTO",
            expiry_date=setup.get("expiry_date"),
            expiry_kind=setup.get("expiry_kind"),
        )
        if real_err:
            self.allocated_margin = max(0.0, round(self.allocated_margin - allocated_capital, 2))
            self.available_balance = round(self.available_balance + allocated_capital + entry_costs["total"], 2)
            self.total_charges = max(0.0, round(self.total_charges - entry_costs["total"], 2))
            self.total_slippage = max(0.0, round(self.total_slippage - (slippage_amt * actual_qty), 2))
            self.log_event("REAL_BROKER_ORDER_FAILED", f"Broker rejected {side} {actual_qty} {sym}: {real_err}")
            return None, f"Real Broker Order Rejected: {real_err}"
        if real_ok and real_order:
            position["execution_mode"] = "REAL_BROKER"
            position["broker_name"] = real_order.get("broker") or "BROKER"
            position["broker_order_id"] = real_order.get("order_id")
            if real_order.get("sl_order_id"):
                position["broker_sl_order_id"] = real_order.get("sl_order_id")
            if real_order.get("fill_price") and float(real_order["fill_price"]) > 0:
                position["entry_price"] = round(float(real_order["fill_price"]), 2)
                position["current_price"] = position["entry_price"]

        self.positions.append(position)
        tp_str = f"₹{tp:,.2f}" if (tp is not None and tp > 0) else "None (Open)"
        self.log_event("ORDER_FILLED", f"Filled {side} {actual_qty} {sym} ({inst_type}) @ ₹{exec_price:,.2f}. Target: {tp_str}, SL: ₹{sl:,.2f}")
        _core.send_telegram_alert(
            f"🚀 <b>FinGroww Trade Executed</b>\n\n"
            f"<b>Symbol:</b> {position['symbol']} ({position['side']})\n"
            f"<b>Entry:</b> ₹{position['entry_price']:,.2f} | <b>Qty:</b> {position['quantity']}\n"
            f"<b>Target:</b> {tp_str} | <b>SL:</b> ₹{position['stop_loss']:,.2f}\n"
            f"<b>Strategy:</b> {position['strategy']}\n"
            f"<i>Trader: {self.user_name}</i>",
            self.config
        )
        self._recalculate_equity()
        self.save_to_db()
        return position, "Success"

    def _get_connected_real_broker(self):
        """Returns connected broker client if user is in REAL trading mode."""
        try:
            from brokers import broker_manager
            if broker_manager.get_trading_mode(self.user_name) == "REAL":
                client = broker_manager.get_client(self.user_name)
                if client and client.is_connected:
                    return client
        except Exception:
            pass
        return None

    def _execute_real_broker_order(
        self,
        sym: str,
        quantity: int,
        side: str,
        inst_type: str,
        exec_price: float,
        stop_loss=None,
        target_price=None,
        tag: str = "FINGROWW_ALGO",
        expiry_date=None,
        expiry_kind=None,
    ):
        """Routes order to connected real broker when in REAL mode. Returns (placed_bool, order_dict, error_str)."""
        try:
            from brokers import broker_manager
            is_real_mode = (broker_manager.get_trading_mode(self.user_name) == "REAL")
        except Exception:
            is_real_mode = False
        client = self._get_connected_real_broker()
        if not client:
            if is_real_mode:
                return False, None, "Real broker is disconnected or session token expired. Please reconnect your broker."
            return False, None, ""
        exch = "NFO" if ("OPTION" in str(inst_type).upper() or "FUTURE" in str(inst_type).upper()) else "NSE"
        style = str(self.config.get("trading_style", "HIGH_WINRATE")).upper()
        hold_mins = float(self.config.get("holding_duration_mins", 1440))
        if str(inst_type).upper() == "EQUITY":
            prod = "CNC" if (style == "LONG_TERM" or hold_mins >= 375) else "MIS"
        else:
            prod = "NRML" if (hold_mins >= 375 or style in ("SWING", "POSITIONAL", "LONG_TERM")) else "MIS"

        broker_sym = sym
        try:
            from brokers.symbol_mapper import format_broker_symbol
            broker_sym = format_broker_symbol(
                sym,
                broker=getattr(client, "broker_name", "ZERODHA"),
                expiry_date=expiry_date,
                expiry_kind=expiry_kind,
            )
        except Exception:
            broker_sym = sym

        ok, order_res, err = client.place_order(
            symbol=broker_sym,
            quantity=int(quantity),
            side=side,
            order_type="MARKET",
            price=float(exec_price or 0.0),
            product=prod,
            exchange=exch,
            tag=tag,
            stop_loss=stop_loss,
            target_price=target_price,
        )
        if not ok:
            return False, None, err or f"{client.broker_name} rejected order"
        out = dict(order_res or {})
        out.setdefault("broker", client.broker_name)

        # Verify order fill status / actual fill price on real broker (non-exit orders)
        if out.get("order_id") and not str(tag).startswith("FINGROWW_EXIT") and hasattr(client, "get_orders"):
            try:
                ok_ord, ord_list, _ = client.get_orders()
                if ok_ord and isinstance(ord_list, list):
                    matched_ord = next(
                        (o for o in ord_list if str(o.get("order_id") or "") == str(out["order_id"])),
                        None,
                    )
                    if matched_ord:
                        st_up = str(matched_ord.get("status") or "").upper()
                        if st_up in ("REJECTED", "CANCELLED"):
                            rej_msg = matched_ord.get("status_message") or matched_ord.get("reason") or f"Broker order {st_up}"
                            return False, None, rej_msg
                        avg_p = float(matched_ord.get("average_price") or matched_ord.get("price") or 0.0)
                        if st_up in ("COMPLETE", "FILLED", "TRADED") and avg_p > 0:
                            out["fill_price"] = avg_p
            except Exception:
                pass

        # Place protective SL-M order on real broker for entry trades when stop_loss is specified
        if stop_loss and float(stop_loss) > 0 and not str(tag).startswith("FINGROWW_EXIT"):
            try:
                sl_side = "SELL" if str(side).upper() == "BUY" else "BUY"
                sl_ok, sl_res, sl_err = client.place_order(
                    symbol=broker_sym,
                    quantity=int(quantity),
                    side=sl_side,
                    order_type="SL-M",
                    price=0.0,
                    trigger_price=round(float(stop_loss), 2),
                    product=prod,
                    exchange=exch,
                    tag=f"{tag[:14]}_SL",
                )
                if sl_ok and sl_res:
                    out["sl_order_id"] = sl_res.get("order_id")
                elif sl_err:
                    self.log_event("REAL_BROKER_SL_WARN", f"Broker SL-M order warning for {sym}: {sl_err}")
            except Exception as sl_exc:
                self.log_event("REAL_BROKER_SL_WARN", f"Broker SL-M exception for {sym}: {sl_exc}")

        return True, out, ""

    @_core._session_locked
    def execute_manual_trade(
        self,
        base_symbol,
        strike,
        option_type="CE",
        stop_loss=None,
        stop_loss_pct=None,
        target_price=None,
        algo_target=False,
        lots=1,
        holding_duration_mins=1440,
        quote_resolver=None,
        option_quote_resolver=None,
        market_is_open=True,
    ):
        """
        Executes a manual option trade directly initiated by the user.
        - Instrument / Index selection (NIFTY, BANK NIFTY, FINNIFTY, SENSEX, F&O stocks)
        - Custom strike selection
        - MANDATORY Stop-Loss validation
        - Custom Target OR FinGroww 1.8R Algorithmic Target
        - Realistic slippage, STT/charges, and margin allocation.
        """
        raw_sym = (base_symbol or "NIFTY 50").strip().upper()
        if raw_sym == "NIFTY":
            base_sym = "NIFTY 50"
        elif raw_sym in ("BANKNIFTY", "NIFTY BANK"):
            base_sym = "BANK NIFTY"
        else:
            base_sym = raw_sym

        opt_type = "PE" if str(option_type).upper().strip() == "PE" else "CE"
        try:
            strike_num = float(strike)
            strike_val = int(strike_num) if strike_num == int(strike_num) else round(strike_num, 2)
        except (TypeError, ValueError):
            return None, "A valid numeric strike price is required."

        sym = f"{base_sym} {strike_val} {opt_type}"
        is_index = base_sym in ("NIFTY 50", "BANK NIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX")
        inst_type = "INDEX_OPTIONS" if is_index else "STOCK_OPTIONS"

        # Check duplicate open trade
        for p in self.positions:
            if p.get("symbol") == sym and p.get("side") == "BUY":
                return None, f"A position is already active for {sym}."

        # Lot size
        lot_size = _core.LOT_SIZES.get(base_sym.upper())
        if not lot_size:
            for k, v in _core.LOT_SIZES.items():
                if k in base_sym.upper():
                    lot_size = v
                    break
        lot_size = lot_size or (25 if "NIFTY" in base_sym else (15 if "BANK" in base_sym else 1))
        num_lots = max(1, int(lots or 1))
        actual_qty = num_lots * lot_size

        # Resolve live / fair-value option entry price
        raw_entry = None
        expiry_date = None
        expiry_kind = None
        expiry_label = None
        spot_price = None
        opt_pcr = None
        opt_oi = None

        if option_quote_resolver:
            try:
                opt_q = option_quote_resolver(base_sym, strike_val, opt_type)
                if opt_q and float(opt_q.get("lastPrice") or 0) > 0:
                    raw_entry = float(opt_q["lastPrice"])
                    expiry_date = opt_q.get("expiry")
                    expiry_kind = opt_q.get("expiry_kind")
                    expiry_label = opt_q.get("expiry_label")
                    spot_price = opt_q.get("spotPrice")
                    opt_pcr = opt_q.get("pcr")
                    opt_oi = opt_q.get("oi")
            except Exception as exc:
                _core.logger.warning("Manual order quote resolver failed for %s: %s", sym, exc)

        if not expiry_label:
            exp_info = _core.get_next_option_expiry(base_sym)
            expiry_date = exp_info["date"]
            expiry_kind = exp_info["kind"]
            expiry_label = exp_info["label"]

        if not raw_entry or raw_entry <= 0:
            if quote_resolver:
                try:
                    q = quote_resolver(base_sym)
                    if q and q.get("lastPrice") and not q.get("synthetic"):
                        spot_price = float(q["lastPrice"])
                except Exception:
                    pass
            if (not spot_price or spot_price <= 0) and quote_resolver is None:
                # Offline engine (no quote feed wired in): reference spot, used only by tests/standalone runs
                spot_price = _core.DEFAULT_SPOTS.get(base_sym, 24500.0 if "NIFTY" in base_sym else 1000.0)
            if not spot_price or spot_price <= 0:
                return None, f"No live price available for {base_sym} right now, so the option cannot be priced. Try again shortly."

            # Synthetic option pricing based on moneyness
            dist_pct = (strike_val - spot_price) / max(spot_price, 1.0)
            if opt_type == "CE":
                intrinsic = max(0.0, spot_price - strike_val)
            else:
                intrinsic = max(0.0, strike_val - spot_price)
            time_val = spot_price * 0.015 * max(0.2, 1.0 - abs(dist_pct) * 5)
            raw_entry = max(1.0, round(intrinsic + time_val, 2))

        exec_price = _tick05(_core.PaperTradeCostModel.apply_slippage(raw_entry, "BUY", inst_type))
        slippage_amt = round(abs(exec_price - raw_entry), 2)

        # MANDATORY STOP LOSS VALIDATION
        has_sl = (stop_loss is not None and str(stop_loss).strip() != "" and float(stop_loss) > 0)
        has_sl_pct = (stop_loss_pct is not None and str(stop_loss_pct).strip() != "" and float(stop_loss_pct) > 0)
        if not has_sl and not has_sl_pct:
            return None, "Stop-Loss is strictly mandatory for all manual trades to protect your capital."

        sl_pct_val = 0.0
        if has_sl_pct:
            sl_pct_val = float(stop_loss_pct if stop_loss_pct is not None else 0)
            sl = max(0.05, _tick05(exec_price * (1.0 - (sl_pct_val / 100.0))))
        else:
            sl = _tick05(float(stop_loss if stop_loss is not None else 0))

        if sl >= exec_price:
            return None, f"Stop-Loss (₹{sl:,.2f}) must be strictly less than the entry price (₹{exec_price:,.2f})."
        if sl <= 0:
            return None, "Stop-Loss must be greater than zero."

        risk_distance = round(exec_price - sl, 2)

        # TARGET PRICE (Algo Target vs Custom)
        has_custom_tp = (target_price is not None and str(target_price).strip() != "" and float(target_price) > 0)
        if algo_target or not has_custom_tp:
            min_rr = float(self.config.get("min_rr", 1.8))
            tp = _tick05(exec_price + (risk_distance * min_rr))
            strat_name = "🎯 Manual (FinGroww 1.8R Algo Target)"
            is_algo_tp = True
        else:
            tp = _tick05(float(target_price if target_price is not None else 0))
            if tp <= exec_price:
                return None, f"Target Price (₹{tp:,.2f}) must be strictly greater than the entry price (₹{exec_price:,.2f})."
            strat_name = "👤 Manual Trade (Custom Target)"
            is_algo_tp = False

        # Margin and charges
        premium = exec_price
        allocated_capital = round(actual_qty * premium, 2)
        entry_costs = _core.PaperTradeCostModel.calculate_charges(inst_type, "BUY", exec_price, actual_qty, is_delivery=False)
        required_balance = round(allocated_capital + entry_costs["total"], 2)

        real_manual_client = self._get_connected_real_broker()
        eff_manual_avail = self.available_balance
        if real_manual_client:
            try:
                ok_mf, mf_data, _ = real_manual_client.get_funds()
                if ok_mf and isinstance(mf_data, dict) and mf_data.get("available_cash") is not None:
                    eff_manual_avail = float(mf_data.get("available_cash") or 0.0)
            except Exception:
                pass

        if required_balance > eff_manual_avail:
            bal_label = "real broker balance" if real_manual_client else "virtual balance"
            return None, (
                f"Insufficient {bal_label}. Required ₹{required_balance:,.2f} "
                f"(Margin: ₹{allocated_capital:,.2f} + Charges: ₹{entry_costs['total']:,.2f}), "
                f"available ₹{eff_manual_avail:,.2f}."
            )

        # Deduct balance & apply costs
        self.available_balance = round(self.available_balance - required_balance, 2)
        self.allocated_margin += allocated_capital
        self.total_charges += entry_costs["total"]
        self.total_slippage += (slippage_amt * actual_qty)

        now_ist = _core.get_ist_now()
        hold_mins = float(holding_duration_mins or 1440)
        if hold_mins > 0:
            target_exit_dt = now_ist + timedelta(seconds=int(hold_mins * 60))
            target_exit_str = target_exit_dt.strftime("%Y-%m-%d %H:%M:%S")
            target_exit_ts = time.time() + (hold_mins * 60)
            dur_display = _core.format_duration_display(int(hold_mins * 60))
        else:
            target_exit_str = "OPEN"
            target_exit_ts = 0.0
            dur_display = "Until Target/SL"

        trade_id = f"PT-{now_ist.strftime('%m%d')}-M{uuid.uuid4().hex[:7].upper()}"
        position = {
            "trade_id": trade_id,
            "symbol": sym,
            "base_symbol": base_sym,
            "name": f"{base_sym} {strike_val} {opt_type}",
            "instrument_type": inst_type,
            "product_type": "OPT",
            "execution_type": "MANUAL",
            "market_cap": "LARGE_CAP" if is_index else "MID_CAP",
            "is_delivery": False,
            "is_long_term": False,
            "side": "BUY",
            "entry_time": now_ist.strftime("%Y-%m-%d %H:%M:%S"),
            "entry_timestamp": time.time(),
            "target_exit_time": target_exit_str,
            "target_exit_timestamp": target_exit_ts,
            "holding_duration_mins": hold_mins,
            "holding_duration_display": dur_display,
            "is_intraday": hold_mins <= 375,
            "entry_price": exec_price,
            "original_entry_price": raw_entry,
            "current_price": exec_price,
            "underlying_entry_price": spot_price,
            "option_type": opt_type,
            "strike": strike_val,
            "expiry_date": expiry_date,
            "expiry_kind": expiry_kind or "Monthly",
            "expiry_label": expiry_label or f"Monthly ({expiry_date or 'Current'})",
            "delta": 0.50,
            "quantity": actual_qty,
            "lots": num_lots,
            "lot_size": lot_size,
            "allocated_margin": allocated_capital,
            "used_amount": allocated_capital,
            "target_price": tp,
            "stop_loss": sl,
            "initial_stop_loss": sl,
            "stop_loss_pct": sl_pct_val if has_sl_pct else round(abs(exec_price - sl) / exec_price * 100, 2),
            "target_pct": round(abs(tp - exec_price) / exec_price * 100, 2),
            "trailing_state": "INITIAL",
            "trailing_label": "Standard SL Active",
            "risk_reward": round(abs(tp - exec_price) / max(risk_distance, 0.01), 2),
            "max_risk_inr": round(actual_qty * risk_distance, 2),
            "strategy": strat_name,
            "is_algo_target": is_algo_tp,
            "confidence_score": 92,
            "signal_rationale": f"Manual Option Order: {sym} | Entry: ₹{exec_price:,.2f} | Mandatory SL: ₹{sl:,.2f} | Target: ₹{tp:,.2f} ({'Algo 1.8R' if is_algo_tp else 'Custom'})",
            "signal_indicators": {
                "spot_price": spot_price,
                "strike": strike_val,
                "pcr": opt_pcr,
                "oi": opt_oi,
            },
            "market_data_source": "NSE",
            "market_data_timestamp": int(time.time()),
            "risk_distance": risk_distance,
            "status": "OPEN",
            "unrealized_pnl": 0.0,
            "pnl_pct": 0.0,
            "entry_charges": entry_costs["total"],
            "total_charges": entry_costs["total"],
            "slippage": round(slippage_amt * actual_qty, 2),
            "last_updated": _core.get_ist_str(),
        }

        real_ok, real_order, real_err = self._execute_real_broker_order(
            sym=sym,
            quantity=actual_qty,
            side="BUY",
            inst_type=inst_type,
            exec_price=exec_price,
            stop_loss=sl,
            target_price=tp,
            tag="FINGROWW_MANUAL",
        )
        if real_err:
            self.allocated_margin = max(0.0, round(self.allocated_margin - allocated_capital, 2))
            self.available_balance = round(self.available_balance + allocated_capital + entry_costs["total"], 2)
            self.total_charges = max(0.0, round(self.total_charges - entry_costs["total"], 2))
            self.total_slippage = max(0.0, round(self.total_slippage - (slippage_amt * actual_qty), 2))
            self.log_event("REAL_BROKER_ORDER_FAILED", f"Broker rejected MANUAL BUY {actual_qty} {sym}: {real_err}")
            return None, f"Real Broker Order Rejected: {real_err}"
        if real_ok and real_order:
            position["execution_mode"] = "REAL_BROKER"
            position["broker_name"] = real_order.get("broker") or "BROKER"
            position["broker_order_id"] = real_order.get("order_id")
            if real_order.get("sl_order_id"):
                position["broker_sl_order_id"] = real_order.get("sl_order_id")
            if real_order.get("fill_price") and float(real_order["fill_price"]) > 0:
                position["entry_price"] = round(float(real_order["fill_price"]), 2)
                position["current_price"] = position["entry_price"]

        self.positions.append(position)
        self.log_event("MANUAL_ORDER_FILLED", f"👤 Manual Order Filled: BUY {actual_qty} {sym} @ ₹{exec_price:,.2f}. SL: ₹{sl:,.2f} (Mandatory), Target: ₹{tp:,.2f} ({'1.8R Algo' if is_algo_tp else 'Custom'}).")
        self._recalculate_equity()
        self.save_to_db()
        return position, "Success"

    @_core._session_locked
    def update_positions(self, quote_resolver, market_is_open=False, option_quote_resolver=None):
        """
        Refreshes live market prices for all open positions.
        Checks for Target Hit, Stop-Loss Hit, Holding Duration Expiry, or 15:15 IST Square-Off.
        """
        if not market_is_open:
            # Market closed: no live prices, but positions that can no longer legally be open
            # (expired options, intraday trades from a previous session) must still be settled.
            self._settle_positions_while_market_closed(quote_resolver)
            return

        now_ts = time.time()
        ist_now = _core.get_ist_now()
        is_eod_square_off = (ist_now.hour > 15 or (ist_now.hour == 15 and ist_now.minute >= 20))
        stale_quote_grace_secs = 900.0

        positions_to_close = []

        for pos in self.positions:
            sym = pos.get("base_symbol", pos["symbol"])
            inst_type = pos["instrument_type"]
            side = pos["side"]
            qty = pos["quantity"]
            entry_p = pos["entry_price"]
            tp = pos["target_price"]
            sl = pos["stop_loss"]

            # Fetch fresh market price (for options, prefer exact live NSE option chain contract LTP)
            curr_price = None
            if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS") and option_quote_resolver and pos.get("strike"):
                try:
                    opt_q = option_quote_resolver(
                        sym,
                        pos.get("strike"),
                        pos.get("option_type") or ("PE" if "PE" in pos["symbol"].upper() else "CE"),
                        pos.get("expiry_date"),
                    )
                    if opt_q and _core._is_fresh_nse_quote(opt_q) and float(opt_q.get("lastPrice") or 0) > 0:
                        curr_price = float(opt_q["lastPrice"])
                except Exception as exc:
                    _core.logger.warning("Live option quote failed for %s: %s", pos["symbol"], exc)

            if curr_price is None and quote_resolver:
                try:
                    q = quote_resolver(sym)
                    if _core._is_fresh_nse_quote(q):
                        raw_spot = float(q["lastPrice"])
                        if inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                            curr_price = self._calculate_option_current_price(pos, raw_spot)
                        else:
                            curr_price = raw_spot
                except Exception as exc:
                    _core.logger.warning("Live position quote failed for %s: %s", sym, exc)

            if curr_price is None or curr_price <= 0:
                # No fresh quote. Previously the position was silently skipped forever ("stuck").
                # Track staleness, surface it once, and still honour mandatory exits at the last known price.
                if not pos.get("quote_stale_since"):
                    pos["quote_stale_since"] = now_ts
                    self.log_event(
                        "POSITION_QUOTE_STALE",
                        f"No fresh live quote for [{pos['symbol']}]; holding at last price ₹{float(pos.get('current_price') or entry_p):,.2f} until data recovers.",
                    )
                pos["quote_stale"] = True
                stale_for = now_ts - float(pos.get("quote_stale_since") or now_ts)
                last_px = float(pos.get("current_price") or entry_p or 0.0)
                forced_reason = None
                if is_eod_square_off and _core._is_intraday_position(pos):
                    forced_reason = "INTRADAY_AUTO_SQUAREOFF"
                elif (
                    stale_for >= stale_quote_grace_secs
                    and pos.get("target_exit_timestamp")
                    and pos["target_exit_timestamp"] > 0
                    and now_ts >= pos["target_exit_timestamp"]
                ):
                    forced_reason = "TIME_EXPIRED"
                if forced_reason and last_px > 0:
                    positions_to_close.append((pos, forced_reason, last_px))
                continue

            if pos.get("quote_stale"):
                pos["quote_stale"] = False
                pos.pop("quote_stale_since", None)
            pos["current_price"] = curr_price

            # Calculate Unrealized PnL
            if side == "BUY":
                gross_pnl = (curr_price - entry_p) * qty
            else: # SELL
                gross_pnl = (entry_p - curr_price) * qty

            # Subtract estimated exit charges to show realistic net PnL
            is_delivery = pos.get("is_delivery", False)
            est_exit_charges = _core.PaperTradeCostModel.calculate_charges(inst_type, "SELL" if side == "BUY" else "BUY", curr_price, qty, is_delivery=is_delivery)["total"]
            net_unrealized = round(gross_pnl - float(pos.get("entry_charges", 0.0)) - est_exit_charges, 2)
            pos["unrealized_pnl"] = net_unrealized
            pos_margin = float(pos.get("allocated_margin") or (entry_p * qty) or 1.0)
            pos["pnl_pct"] = round((net_unrealized / max(pos_margin, 1.0)) * 100, 2)
            pos["last_updated"] = _core.get_ist_str()

            # Track peak / trough favorable price for continuous TSL
            peak_p = float(pos.get("peak_price") or entry_p)
            trough_p = float(pos.get("trough_price") or entry_p)
            if side == "BUY":
                if curr_price > peak_p:
                    pos["peak_price"] = curr_price
                    peak_p = curr_price
            else:
                if curr_price < trough_p:
                    pos["trough_price"] = curr_price
                    trough_p = curr_price

            # Continuous Dynamic TSL (if configured)
            tsl_mode = pos.get("tsl_mode") or self.config.get("tsl_mode", "TIERED")
            if tsl_mode == "DYNAMIC":
                trail_pct = float(self.config.get("tsl_trail_pct", 1.5))
                if side == "BUY":
                    dynamic_sl = round(peak_p * (1.0 - (trail_pct / 100.0)), 2)
                    if dynamic_sl > sl and dynamic_sl > entry_p:
                        pos["stop_loss"] = dynamic_sl
                        sl = dynamic_sl
                        pos["trailing_state"] = "DYNAMIC_TSL"
                        pos["trailing_label"] = f"📈 Dynamic TSL (₹{dynamic_sl:,.2f})"
                        self._sync_real_broker_sl(pos, dynamic_sl)
                else:
                    dynamic_sl = round(trough_p * (1.0 + (trail_pct / 100.0)), 2)
                    if dynamic_sl < sl and dynamic_sl < entry_p:
                        pos["stop_loss"] = dynamic_sl
                        sl = dynamic_sl
                        pos["trailing_state"] = "DYNAMIC_TSL"
                        pos["trailing_label"] = f"📉 Dynamic TSL (₹{dynamic_sl:,.2f})"
                        self._sync_real_broker_sl(pos, dynamic_sl)

            # --- 80%+ Win-Rate Dynamic Breakeven & Profit Lock-In Trailing System ---
            target_distance = abs(tp - entry_p) if (tp is not None and tp > 0) else 0.0
            if target_distance > 0:
                favorable_move = (curr_price - entry_p) if side == "BUY" else (entry_p - curr_price)
                progress_ratio = favorable_move / target_distance

                # Partial Profit Booking: 50% Scale-Out at >= 60% target when qty/lots >= 2
                if progress_ratio >= 0.60 and not pos.get("partial_booked"):
                    lot_sz = int(pos.get("lot_size") or 1)
                    cur_lots = int(pos.get("lots") or 1)
                    book_qty = 0
                    if ("FUTURE" in inst_type or "OPTION" in inst_type) and cur_lots >= 2:
                        book_qty = (cur_lots // 2) * lot_sz
                    elif qty >= 2 and inst_type == "EQUITY":
                        book_qty = qty // 2
                    if 0 < book_qty < qty:
                        scale_ratio = book_qty / qty
                        part_gross = round(((curr_price - entry_p) if side == "BUY" else (entry_p - curr_price)) * book_qty, 2)
                        rel_margin = round(float(pos.get("allocated_margin") or 0.0) * scale_ratio, 2)
                        self.allocated_margin = max(0.0, round(self.allocated_margin - rel_margin, 2))
                        self.available_balance = round(self.available_balance + rel_margin + part_gross, 2)
                        self.realized_pnl = round(self.realized_pnl + part_gross, 2)
                        pos["quantity"] = qty - book_qty
                        pos["allocated_margin"] = max(0.0, round(float(pos.get("allocated_margin") or 0.0) - rel_margin, 2))
                        if "FUTURE" in inst_type or "OPTION" in inst_type:
                            pos["lots"] = max(1, pos["quantity"] // max(1, lot_sz))
                        pos["partial_booked"] = True
                        pos["trailing_label"] = "💰 50% Booked + Runner"
                        qty = pos["quantity"]
                        if pos.get("execution_mode") == "REAL_BROKER":
                            ex_side = "SELL" if side == "BUY" else "BUY"
                            self._execute_real_broker_order(
                                sym=pos["symbol"], quantity=book_qty, side=ex_side,
                                inst_type=inst_type, exec_price=curr_price,
                                tag="FINGROWW_EXIT_PARTIAL",
                                expiry_date=pos.get("expiry_date"), expiry_kind=pos.get("expiry_kind"),
                            )
                        self.log_event("PARTIAL_PROFIT_BOOKED", f"Booked 50% ({book_qty} qty) of [{pos['symbol']}] @ ₹{curr_price:,.2f} (+₹{part_gross:,.2f}); remaining {qty} running risk-free.")

                # Tier 3: >= 90% target achieved -> Lock in +70% windfall profit
                if progress_ratio >= 0.90:
                    profit_lock_sl = round(entry_p + (target_distance * 0.70) if side == "BUY" else entry_p - (target_distance * 0.70), 2)
                    if (side == "BUY" and profit_lock_sl > sl) or (side == "SELL" and profit_lock_sl < sl):
                        pos["stop_loss"] = profit_lock_sl
                        sl = profit_lock_sl
                        pos["trailing_state"] = "PROFIT_LOCKED_MAX"
                        pos["trailing_label"] = "🏆 Locked +1.4R Windfall"
                        self._sync_real_broker_sl(pos, profit_lock_sl)
                        if not pos.get("logged_profit_lock_max"):
                            pos["logged_profit_lock_max"] = True
                            self.log_event("SL_PROFIT_LOCK_MAX", f"Position [{pos['symbol']}] reached 90% target! Trailed SL to lock in +70% windfall @ ₹{profit_lock_sl:,.2f}.")

                # Tier 2: >= 75% target achieved -> Lock in +40% profit
                elif progress_ratio >= 0.75 and pos.get("trailing_state") != "PROFIT_LOCKED_MAX":
                    profit_lock_sl = round(entry_p + (target_distance * 0.40) if side == "BUY" else entry_p - (target_distance * 0.40), 2)
                    if (side == "BUY" and profit_lock_sl > sl) or (side == "SELL" and profit_lock_sl < sl):
                        pos["stop_loss"] = profit_lock_sl
                        sl = profit_lock_sl
                        pos["trailing_state"] = "PROFIT_LOCKED"
                        pos["trailing_label"] = "🔒 Locked +0.8R Profit"
                        self._sync_real_broker_sl(pos, profit_lock_sl)
                        if not pos.get("logged_profit_lock"):
                            pos["logged_profit_lock"] = True
                            self.log_event("SL_PROFIT_LOCK", f"Position [{pos['symbol']}] achieved 75% target! Trailed SL to lock in profit @ ₹{profit_lock_sl:,.2f} (+40% gain).")

                # Tier 1: >= 45% target achieved (+0.8R) -> Move SL to Breakeven (Cost-to-Cost)
                elif progress_ratio >= 0.45 and pos.get("trailing_state") not in ("PROFIT_LOCKED", "PROFIT_LOCKED_MAX"):
                    buffer_pct = 0.0008 if inst_type not in ("INDEX_OPTIONS", "STOCK_OPTIONS") else 0.005
                    be_sl = round(entry_p * (1.0 + buffer_pct) if side == "BUY" else entry_p * (1.0 - buffer_pct), 2)
                    if (side == "BUY" and be_sl > sl) or (side == "SELL" and be_sl < sl):
                        pos["stop_loss"] = be_sl
                        sl = be_sl
                        pos["trailing_state"] = "BREAKEVEN"
                        pos["trailing_label"] = "🛡️ Breakeven Protected"
                        self._sync_real_broker_sl(pos, be_sl)
                        if not pos.get("logged_breakeven"):
                            pos["logged_breakeven"] = True
                            self.log_event("SL_TRAILED_BREAKEVEN", f"Position [{pos['symbol']}] reached +1R favorable! Trailed Stop-Loss to Breakeven @ ₹{be_sl:,.2f} (Risk = ₹0.00).")

            # Check Exit Conditions:
            exit_reason = None
            if side == "BUY":
                if tp is not None and tp > 0 and curr_price >= tp:
                    exit_reason = "TARGET_HIT"
                elif sl is not None and sl > 0 and curr_price <= sl:
                    if pos.get("trailing_state") in ("PROFIT_LOCKED", "PROFIT_LOCKED_MAX"):
                        exit_reason = "TRAILING_STOP_PROFIT_HIT"
                    elif pos.get("trailing_state") == "BREAKEVEN":
                        exit_reason = "BREAKEVEN_STOP_HIT"
                    else:
                        exit_reason = "STOP_LOSS_HIT"
            else: # SELL
                if tp is not None and tp > 0 and curr_price <= tp:
                    exit_reason = "TARGET_HIT"
                elif sl is not None and sl > 0 and curr_price >= sl:
                    if pos.get("trailing_state") in ("PROFIT_LOCKED", "PROFIT_LOCKED_MAX"):
                        exit_reason = "TRAILING_STOP_PROFIT_HIT"
                    elif pos.get("trailing_state") == "BREAKEVEN":
                        exit_reason = "BREAKEVEN_STOP_HIT"
                    else:
                        exit_reason = "STOP_LOSS_HIT"

            # Stagnant option theta decay protection: if option held >45 min and making no progress, auto-exit to prevent theta decay
            if not exit_reason and inst_type in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                entry_ts = float(pos.get("entry_timestamp") or 0.0)
                if entry_ts > 0 and (now_ts - entry_ts >= 2700):
                    favorable_move = (curr_price - entry_p) if side == "BUY" else (entry_p - curr_price)
                    if favorable_move <= 0.02 * entry_p and gross_pnl <= 0:
                        exit_reason = "THETA_STALL_PROTECTION"

            # Time Duration Check (only if positive target exit timestamp configured)
            if not exit_reason and pos.get("target_exit_timestamp") and pos["target_exit_timestamp"] > 0 and now_ts >= pos["target_exit_timestamp"]:
                exit_reason = "TIME_EXPIRED"

            # EOD Square-Off Check (Applies strictly to Intraday MIS trades <= 375 mins; NEVER for CNC delivery)
            if not exit_reason and is_eod_square_off and _core._is_intraday_position(pos):
                exit_reason = "INTRADAY_AUTO_SQUAREOFF"

            # Option contract expiry: settle on/after expiry day close instead of carrying a dead contract
            if not exit_reason and inst_type in _core.OPTION_INSTRUMENT_TYPES:
                exp_day = _core._parse_ist_date(pos.get("expiry_date"))
                if exp_day and (exp_day < ist_now.date() or (exp_day == ist_now.date() and is_eod_square_off)):
                    exit_reason = "OPTION_EXPIRED"

            if exit_reason:
                positions_to_close.append((pos, exit_reason, curr_price))

        # Close triggered positions
        for pos, reason, exit_price in positions_to_close:
            self._close_position(pos, reason, exit_price)

        # Check if auto_stop_on_exit is triggered or session was waiting to finish open trades
        if len(positions_to_close) > 0 and len(self.positions) == 0:
            if self.config.get("auto_stop_on_exit", False) or self.status == "STOPPED_NEW_TRADES":
                self.status = "COMPLETED"
                self.log_event("SESSION_COMPLETED", "All active positions reached holding duration expiry and auto-closed. Auto-paper trading engine completed.")

        self._recalculate_equity()
        # Runs every tick: persist immediately on trade/SL/status changes, price-only moves at most once a minute
        self.save_if_changed()

    @_core._session_locked
    def _settle_positions_while_market_closed(self, quote_resolver=None):
        """
        Closes positions that must not survive a closed market:
          - options whose expiry date has passed (or expiry day after 15:30 IST) -> OPTION_EXPIRED
          - intraday (MIS) trades entered on an earlier day, or still open after 15:20 today -> INTRADAY_AUTO_SQUAREOFF
        Without this, a missed 15:20 tick (server sleep / restart / quote outage) left them open forever.
        """
        if not self.positions:
            return 0
        ist_now = _core.get_ist_now()
        today = ist_now.date()
        now_mins = ist_now.hour * 60 + ist_now.minute
        past_square_off = now_mins >= 15 * 60 + 20
        past_close = now_mins >= 15 * 60 + 30

        to_close = []
        for pos in list(self.positions):
            reason = None
            exit_px = float(pos.get("current_price") or pos.get("entry_price") or 0.0)
            if pos.get("instrument_type") in _core.OPTION_INSTRUMENT_TYPES:
                exp_day = _core._parse_ist_date(pos.get("expiry_date"))
                if exp_day and (exp_day < today or (exp_day == today and past_close)):
                    reason = "OPTION_EXPIRED"
                    # Expiry-day settlement at intrinsic value when today's closing spot is available
                    if exp_day == today and quote_resolver and pos.get("strike"):
                        try:
                            q = quote_resolver(pos.get("base_symbol") or pos["symbol"])
                            spot = float((q or {}).get("lastPrice") or 0.0)
                            if spot > 0:
                                strike = float(pos["strike"])
                                is_put = (pos.get("option_type") or "").upper() == "PE" or " PE" in str(pos["symbol"]).upper()
                                intrinsic = max(0.0, (strike - spot) if is_put else (spot - strike))
                                exit_px = max(0.05, round(intrinsic, 2))
                        except Exception as exc:
                            _core.logger.warning("Expiry settlement quote failed for %s: %s", pos.get("symbol"), exc)
            if not reason and _core._is_intraday_position(pos):
                entry_day = _core._parse_ist_date(pos.get("entry_time"))
                if entry_day and (entry_day < today or past_square_off):
                    reason = "INTRADAY_AUTO_SQUAREOFF"
            if reason and exit_px > 0:
                to_close.append((pos, reason, exit_px))

        for pos, reason, exit_px in to_close:
            self._close_position(pos, reason, exit_px)
        if to_close:
            self.log_event(
                "STALE_POSITIONS_SETTLED",
                f"Settled {len(to_close)} position(s) that could not stay open while the market is closed "
                f"({', '.join(sorted({r for _, r, _ in to_close}))}).",
            )
            if not self.positions and self.status == "STOPPED_NEW_TRADES":
                self.status = "COMPLETED"
            self._recalculate_equity()
            self.save_to_db()
        return len(to_close)

    @_core._session_locked
    def _sync_real_broker_sl(self, pos, new_sl: float):
        """Syncs trailed stop-loss to the connected real broker's SL-M order."""
        if pos.get("execution_mode") != "REAL_BROKER" or not pos.get("broker_sl_order_id"):
            return
        try:
            client = self._get_connected_real_broker()
            if client and hasattr(client, "modify_order"):
                client.modify_order(
                    order_id=pos["broker_sl_order_id"],
                    trigger_price=round(float(new_sl), 2),
                    order_type="SL-M",
                )
                pos["broker_sl_synced_at"] = time.time()
        except Exception as exc:
            self.log_event("REAL_BROKER_SL_WARN", f"Could not sync trailed SL for {pos.get('symbol')}: {exc}")

    def _close_position(self, pos, reason, exit_price=None):
        """Closes an open position, calculates final P&L, fees, and updates balances."""
        if not any(
            open_pos.get("trade_id") == pos.get("trade_id")
            for open_pos in self.positions
        ):
            return False

        sym = pos["symbol"]
        side = pos["side"]
        qty = pos["quantity"]
        entry_p = pos["entry_price"]
        inst_type = pos["instrument_type"]

        exit_p = exit_price or pos["current_price"]
        # If opened via real broker, cancel pending SL-M order (if any) and place exit counter-order on connected broker
        if pos.get("execution_mode") == "REAL_BROKER":
            if pos.get("broker_sl_order_id"):
                try:
                    c_client = self._get_connected_real_broker()
                    if c_client:
                        c_client.cancel_order(pos["broker_sl_order_id"])
                except Exception:
                    pass
            exit_side = "SELL" if side == "BUY" else "BUY"
            real_ok, real_exit_order, real_err = self._execute_real_broker_order(
                sym=sym,
                quantity=qty,
                side=exit_side,
                inst_type=inst_type,
                exec_price=exit_p,
                tag=f"FINGROWW_EXIT_{reason}",
                expiry_date=pos.get("expiry_date"),
                expiry_kind=pos.get("expiry_kind"),
            )
            if real_ok and real_exit_order:
                pos["broker_exit_order_id"] = real_exit_order.get("order_id")
            elif real_err:
                self.log_event("REAL_BROKER_EXIT_WARN", f"Broker exit order warning for {sym}: {real_err}")
        # Apply exit slippage
        exec_exit_p = _core.PaperTradeCostModel.apply_slippage(exit_p, "SELL" if side == "BUY" else "BUY", inst_type)

        # Gross P&L
        if side == "BUY":
            gross_pnl = round((exec_exit_p - entry_p) * qty, 2)
        else:
            gross_pnl = round((entry_p - exec_exit_p) * qty, 2)

        # Exit Charges
        is_delivery = pos.get("is_delivery", False)
        exit_costs = _core.PaperTradeCostModel.calculate_charges(inst_type, "SELL" if side == "BUY" else "BUY", exec_exit_p, qty, is_delivery=is_delivery)
        total_charges = round(float(pos.get("entry_charges", 0.0)) + exit_costs["total"], 2)
        self.total_charges += exit_costs["total"]

        net_pnl = round(gross_pnl - total_charges, 2)
        # Breakeven protected and trailing stop profit hits count as wins/scratches
        is_win = (
            (net_pnl > 0)
            or (reason in ("BREAKEVEN_STOP_HIT", "TRAILING_STOP_PROFIT_HIT"))
            or (pos.get("trailing_state") in ("PROFIT_LOCKED", "BREAKEVEN") and gross_pnl >= 0)
        )

        # Entry charges were deducted when the position opened; settle only exit cash flow here.
        margin_to_release = pos["allocated_margin"]
        self.allocated_margin = max(0.0, round(self.allocated_margin - margin_to_release, 2))
        self.available_balance = round(
            self.available_balance + margin_to_release + gross_pnl - exit_costs["total"],
            2,
        )
        self.realized_pnl = round(self.realized_pnl + net_pnl, 2)

        entry_ts = pos.get("entry_timestamp", pos.get("opened_at", time.time()))
        exit_ts = time.time()
        holding_secs = int(exit_ts - entry_ts)
        holding_str = _core.format_duration_display(holding_secs)

        if reason == "STOP_LOSS_HIT":
            base_k = str(pos.get("base_symbol") or sym).upper()
            if not hasattr(self, "_sl_cooldowns"):
                self._sl_cooldowns = {}
            self._sl_cooldowns[base_k] = time.time()

        closed_trade = {
            "trade_id": pos.get("trade_id", f"PT-{int(time.time())}"),
            "symbol": sym,
            "name": pos.get("name", sym),
            "instrument_type": inst_type,
            "side": side,
            "entry_time": pos.get("entry_time", _core.get_ist_now().strftime("%Y-%m-%d %H:%M:%S")),
            "exit_time": _core.get_ist_now().strftime("%Y-%m-%d %H:%M:%S"),
            "entry_price": entry_p,
            "exit_price": exec_exit_p,
            "quantity": qty,
            "allocated_margin": pos.get("allocated_margin", round(entry_p * qty, 2)),
            "used_amount": pos.get("allocated_margin", round(entry_p * qty, 2)),
            "target_price": pos.get("target_price", 0.0),
            "stop_loss": pos.get("stop_loss", 0.0),
            "stop_loss_pct": pos.get("stop_loss_pct"),
            "target_pct": pos.get("target_pct"),
            "gross_pnl": gross_pnl,
            "net_pnl": net_pnl,
            "charges": total_charges,
            "slippage": pos.get("slippage", 0.0),
            "exit_reason": reason,
            "execution_type": pos.get("execution_type", "AUTO"),
            "is_algo_target": pos.get("is_algo_target", False),
            "trailing_state": pos.get("trailing_state", "INITIAL"),
            "strategy": pos.get("strategy", "15m Strategy"),
            "signal_rationale": pos.get("signal_rationale"),
            "signal_indicators": pos.get("signal_indicators", {}),
            "market_data_source": pos.get("market_data_source"),
            "market_data_timestamp": pos.get("market_data_timestamp"),
            "risk_distance": pos.get("risk_distance"),
            "is_win": is_win,
            "expiry_date": pos.get("expiry_date"),
            "expiry_kind": pos.get("expiry_kind"),
            "expiry_label": pos.get("expiry_label"),
            "holding_duration_str": holding_str,
            "holding_seconds": holding_secs,
            "return_pct": round((net_pnl / max(pos["allocated_margin"], 1.0)) * 100, 2),
            "closed_at": _core.get_ist_str(),
        }

        self.closed_trades.insert(0, closed_trade)
        if pos in self.positions:
            self.positions.remove(pos)

        pnl_badge = "🟢 PROFIT" if is_win else "🔴 LOSS"
        _core.send_telegram_alert(
            f"{'🟢' if is_win else '🔴'} <b>FinGroww Trade Closed</b>\n\n"
            f"<b>Symbol:</b> {sym} ({side})\n"
            f"<b>Exit Price:</b> ₹{exec_exit_p:,.2f} ({reason})\n"
            f"<b>Net P&L:</b> ₹{net_pnl:+,.2f} ({closed_trade['return_pct']:+.2f}%)\n"
            f"<b>Status:</b> {pnl_badge}\n"
            f"<i>Trader: {self.user_name}</i>",
            self.config
        )

        outcome_badge = "🟢 PROFIT" if is_win else "🔴 LOSS"
        if reason == "TIME_EXPIRED":
            self.log_event("DURATION_EXIT", f"⌛ Holding Duration Reached ({pos.get('holding_duration_display', '15m')}): Auto-closed {sym} @ ₹{exec_exit_p:,.2f} ({outcome_badge}). Net P&L: ₹{net_pnl:,.2f}")
        else:
            self.log_event("POSITION_CLOSED", f"{outcome_badge}: Closed {sym} @ ₹{exec_exit_p:,.2f} ({reason}). Net P&L: ₹{net_pnl:,.2f}")
        return True

    @_core._session_locked
    def test_expire_position(self, trade_id, quote_resolver=None, market_is_open=False, option_quote_resolver=None):
        """Immediately simulates holding duration expiry for an open trade to test auto-closure in real-time."""
        if not market_is_open:
            return False, "NSE market is closed or its status is unavailable."
        target_pos = None
        for p in self.positions:
            if p["trade_id"] == trade_id:
                target_pos = p
                break
        if not target_pos:
            return False, "Position not found."

        # Set target exit timestamp to 5 seconds in the past
        target_pos["target_exit_timestamp"] = time.time() - 5
        self.update_positions(quote_resolver, market_is_open=market_is_open, option_quote_resolver=option_quote_resolver)
        self.save_to_db()
        return True, f"Simulated duration expiry for {target_pos['symbol']} ({trade_id}). Auto-closed with TIME_EXPIRED."

    @_core._session_locked
    @_core._session_locked
    def update_position_targets(self, trade_id, stop_loss=None, target_price=None, clear_target=False, sl_pct=None, target_pct=None):
        """Modifies Stop-Loss and/or Target on an active open position (both AI Auto and Manual)."""
        target_pos = None
        for p in self.positions:
            if p.get("trade_id") == trade_id:
                target_pos = p
                break
        if not target_pos:
            return False, "Position not found."

        side = str(target_pos.get("side") or "BUY").upper()
        entry_p = float(target_pos.get("entry_price") or 0.0)
        new_sl = float(target_pos.get("stop_loss") or 0.0)
        new_tp = target_pos.get("target_price")

        if sl_pct is not None:
            try:
                pct_val = float(sl_pct)
                if pct_val <= 0 or pct_val > 95:
                    return False, "Stop Loss (%) must be between 0.1% and 95%."
                if side == "BUY":
                    new_sl = max(0.05, round(entry_p * (1.0 - pct_val / 100.0), 2))
                else:
                    new_sl = round(entry_p * (1.0 + pct_val / 100.0), 2)
            except (TypeError, ValueError):
                return False, "Invalid Stop Loss (%) value."
        elif stop_loss is not None:
            try:
                new_sl = round(float(stop_loss), 2)
            except (TypeError, ValueError):
                return False, "Invalid Stop Loss price."

        if new_sl <= 0:
            return False, "Stop Loss must be greater than 0."

        if clear_target:
            new_tp = None
        elif target_pct is not None:
            try:
                tp_pct_val = float(target_pct)
                if tp_pct_val <= 0 or tp_pct_val > 500:
                    return False, "Target (%) must be between 0.1% and 500%."
                if side == "BUY":
                    new_tp = round(entry_p * (1.0 + tp_pct_val / 100.0), 2)
                else:
                    new_tp = max(0.05, round(entry_p * (1.0 - tp_pct_val / 100.0), 2))
            except (TypeError, ValueError):
                return False, "Invalid Target (%) value."
        elif target_price is not None:
            try:
                tp_val = float(target_price)
                new_tp = round(tp_val, 2) if tp_val > 0 else None
            except (TypeError, ValueError):
                return False, "Invalid Target price."

        if new_tp is not None:
            if side == "BUY" and new_tp <= new_sl:
                return False, f"For BUY trades, Target (₹{new_tp:.2f}) must be higher than Stop Loss (₹{new_sl:.2f})."
            if side == "SELL" and new_tp >= new_sl:
                return False, f"For SELL trades, Target (₹{new_tp:.2f}) must be lower than Stop Loss (₹{new_sl:.2f})."

        target_pos["stop_loss"] = new_sl
        target_pos["target_price"] = new_tp
        target_pos["risk_distance"] = round(abs(entry_p - new_sl), 2)
        target_pos["custom_modified"] = True
        target_pos["modified_at"] = _core.get_ist_str()
        self._sync_real_broker_sl(target_pos, new_sl)

        tp_label = f"₹{new_tp:.2f}" if new_tp is not None else "Open"
        self.log_event(
            "POSITION_MODIFIED",
            f"Modified {target_pos.get('symbol')} ({target_pos.get('execution_type', 'AUTO')}): SL ₹{new_sl:.2f}, Target {tp_label}",
            {"trade_id": trade_id, "stop_loss": new_sl, "target_price": new_tp},
        )
        self.save_to_db()
        return True, f"Updated {target_pos.get('symbol')}: SL ₹{new_sl:.2f}, Target {tp_label}."

    def manual_close_position(self, trade_id, quote_resolver=None, market_is_open=False, option_quote_resolver=None, force=False):
        """Manually exits a position only with an open market and a fresh NSE quote, or if force=True."""
        target_pos = None
        for p in self.positions:
            if p["trade_id"] == trade_id:
                target_pos = p
                break
        if not target_pos:
            return False, "Position not found."

        if not market_is_open:
            if force:
                self._close_position(target_pos, "MANUAL_EXIT_OFFLINE", target_pos.get("current_price"))
                self._recalculate_equity()
                self.save_to_db()
                return True, "Position closed manually (offline mode)."
            return False, "NSE market is closed or its status is unavailable."

        base_sym = target_pos.get("base_symbol", target_pos["symbol"])
        if target_pos.get("instrument_type") in ("INDEX_OPTIONS", "STOCK_OPTIONS") and option_quote_resolver and target_pos.get("strike"):
            try:
                opt_q = option_quote_resolver(
                    base_sym,
                    target_pos.get("strike"),
                    target_pos.get("option_type") or ("PE" if "PE" in target_pos["symbol"].upper() else "CE"),
                    target_pos.get("expiry_date"),
                )
                if opt_q and _core._is_fresh_nse_quote(opt_q) and float(opt_q.get("lastPrice") or 0) > 0:
                    target_pos["current_price"] = float(opt_q["lastPrice"])
                    self._close_position(target_pos, "MANUAL_EXIT")
                    self._recalculate_equity()
                    self.save_to_db()
                    return True, "Position closed manually."
            except Exception as exc:
                _core.logger.warning("Manual close live option quote failed for %s: %s", target_pos["symbol"], exc)

        try:
            quote = quote_resolver(base_sym) if quote_resolver else None
        except Exception as exc:
            _core.logger.warning("Manual close quote failed for %s: %s", target_pos["symbol"], exc)
            quote = None
        if quote is None or not _core._is_fresh_nse_quote(quote):
            if force:
                self._close_position(target_pos, "MANUAL_EXIT", target_pos.get("current_price"))
                self._recalculate_equity()
                self.save_to_db()
                return True, "Position closed manually."
            return False, f"Could not get a fresh NSE quote for {target_pos['symbol']}; position remains open."

        raw_spot = float(quote["lastPrice"])
        if target_pos.get("instrument_type") in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
            target_pos["current_price"] = self._calculate_option_current_price(target_pos, raw_spot)
        else:
            target_pos["current_price"] = raw_spot
        self._close_position(target_pos, "MANUAL_EXIT")
        self._recalculate_equity()
        self.save_to_db()
        return True, "Position closed manually."

    @_core._session_locked
    def close_all_positions(self, reason="MANUAL_CLOSE_ALL", quote_resolver=None, market_is_open=False, option_quote_resolver=None):
        """Closes positions using fresh NSE quotes; leaves unquoted positions untouched."""
        if not market_is_open:
            return 0
        count = 0
        for pos in list(self.positions):
            base_sym = pos.get("base_symbol", pos["symbol"])
            if pos.get("instrument_type") in ("INDEX_OPTIONS", "STOCK_OPTIONS") and option_quote_resolver and pos.get("strike"):
                try:
                    opt_q = option_quote_resolver(
                        base_sym,
                        pos.get("strike"),
                        pos.get("option_type") or ("PE" if "PE" in pos["symbol"].upper() else "CE"),
                        pos.get("expiry_date"),
                    )
                    if opt_q and _core._is_fresh_nse_quote(opt_q) and float(opt_q.get("lastPrice") or 0) > 0:
                        pos["current_price"] = float(opt_q["lastPrice"])
                        self._close_position(pos, reason)
                        count += 1
                        continue
                except Exception as exc:
                    _core.logger.warning("Close-all live option quote failed for %s: %s", pos["symbol"], exc)

            try:
                quote = quote_resolver(base_sym) if quote_resolver else None
            except Exception as exc:
                _core.logger.warning("Close-all quote failed for %s: %s", pos["symbol"], exc)
                quote = None
            if quote is None or not _core._is_fresh_nse_quote(quote):
                continue
            raw_spot = float(quote["lastPrice"])
            if pos.get("instrument_type") in ("INDEX_OPTIONS", "STOCK_OPTIONS"):
                pos["current_price"] = self._calculate_option_current_price(pos, raw_spot)
            else:
                pos["current_price"] = raw_spot
            self._close_position(pos, reason)
            count += 1
        if count == 0:
            return 0
        self._recalculate_equity()
        self.save_to_db()
        self.log_event("CLOSE_ALL", f"Closed all {count} active positions ({reason}).")
        return count

    @_core._session_locked
    def _recalculate_equity(self):
        """Recalculates account balance, equity, total PnL, and max drawdown."""
        self.allocated_margin = round(
            sum(float(position.get("allocated_margin", 0.0)) for position in self.positions),
            2,
        )
        expected_available_balance = round(
            self.initial_capital
            + self.realized_pnl
            - self.allocated_margin
            - sum(float(position.get("entry_charges", 0.0)) for position in self.positions),
            2,
        )
        if abs(self.available_balance - expected_available_balance) > 0.01:
            _core.logger.error(
                "Reconciling paper cash balance for %s: stored=%.2f expected=%.2f",
                self.user_name,
                self.available_balance,
                expected_available_balance,
            )
            self.log_event(
                "ACCOUNT_RECONCILED",
                (
                    f"Available balance reconciled from ₹{self.available_balance:,.2f} "
                    f"to ₹{expected_available_balance:,.2f} using this profile's "
                    "capital, realized P&L, open-position margin, and entry charges."
                ),
            )
        self.available_balance = expected_available_balance
        unrealized = sum(p.get("unrealized_pnl", 0.0) for p in self.positions)
        self.unrealized_pnl = round(unrealized, 2)
        self.total_pnl = round(self.realized_pnl + self.unrealized_pnl, 2)
        self.account_equity = round(self.initial_capital + self.total_pnl, 2)

        # Track High Water Mark (Peak Equity) and Max Drawdown
        if self.account_equity > self.peak_equity:
            self.peak_equity = self.account_equity

        dd_inr = round(max(0.0, self.peak_equity - self.account_equity), 2)
        dd_pct = round((dd_inr / self.peak_equity) * 100, 2) if self.peak_equity > 0 else 0.0
        if dd_inr > self.max_drawdown_inr:
            self.max_drawdown_inr = dd_inr
        if dd_pct > self.max_drawdown_pct:
            self.max_drawdown_pct = dd_pct
        if self.max_drawdown_inr > self.lifetime_max_drawdown_inr:
            self.lifetime_max_drawdown_inr = self.max_drawdown_inr
        if self.max_drawdown_pct > self.lifetime_max_drawdown_pct:
            self.lifetime_max_drawdown_pct = self.max_drawdown_pct

    @_core._session_locked
    def get_state(self):
        """Returns the full state for frontend real-time rendering."""
        previous_accounting = (
            self.available_balance,
            self.allocated_margin,
            self.total_pnl,
            self.account_equity,
        )
        self._recalculate_equity()
        current_accounting = (
            self.available_balance,
            self.allocated_margin,
            self.total_pnl,
            self.account_equity,
        )
        if current_accounting != previous_accounting:
            self.save_to_db()
        ret_pct = round((self.total_pnl / self.initial_capital) * 100, 2) if self.initial_capital > 0 else 0.0

        broker_live = None
        client = self._get_connected_real_broker()
        if client:
            now_ts = time.time()
            cached = getattr(self, "_cached_broker_funds", None)
            cached_ts = getattr(self, "_cached_broker_funds_ts", 0.0)
            if not cached or (now_ts - cached_ts >= 4.0):
                try:
                    ok_f, funds_f, _ = client.get_funds()
                    if ok_f and funds_f:
                        self._cached_broker_funds = funds_f
                        self._cached_broker_funds_ts = now_ts
                        cached = funds_f
                except Exception:
                    pass
            broker_live = {
                "connected": True,
                "mode": "REAL",
                "broker_name": client.broker_name,
                "client_id": client.client_id,
                "user_name": client.user_name,
                "funds": cached or {},
            }

        avail_bal_out = round(self.available_balance, 2)
        init_cap_out = self.initial_capital
        alloc_margin_out = round(self.allocated_margin, 2)
        if broker_live and isinstance(broker_live.get("funds"), dict) and broker_live["funds"]:
            bf = broker_live["funds"]
            if bf.get("available_cash") is not None:
                avail_bal_out = round(float(bf.get("available_cash") or 0.0), 2)
                alloc_margin_out = round(float(bf.get("used_margin") or 0.0), 2)
                init_cap_out = round(float(bf.get("total_balance") or (avail_bal_out + alloc_margin_out)), 2)

        return {
            "user_name": self.user_name,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "trading_mode": "REAL" if broker_live else "PAPER",
            "broker_live": broker_live,
            "status": self.status,
            "created_at": self.created_at,
            "last_updated": _core.get_ist_str(),
            "config": self.config,
            "account": {
                "initial_capital": init_cap_out,
                "available_balance": avail_bal_out,
                "allocated_margin": alloc_margin_out,
                "virtual_initial_capital": self.initial_capital,
                "virtual_available_balance": round(self.available_balance, 2),
                "realized_pnl": self.realized_pnl,
                "unrealized_pnl": self.unrealized_pnl,
                "total_pnl": self.total_pnl,
                "gross_pnl": round(self.total_pnl + self.total_charges, 2),
                "gross_realized_pnl": round(sum(t.get("gross_pnl", 0.0) for t in self.closed_trades), 2),
                "gross_unrealized_pnl": round(round(self.total_pnl + self.total_charges, 2) - round(sum(t.get("gross_pnl", 0.0) for t in self.closed_trades), 2), 2),
                "total_charges": round(self.total_charges, 2),
                "total_slippage": round(self.total_slippage, 2),
                "account_equity": self.account_equity,
                "overall_return_pct": ret_pct,
                "peak_equity": self.peak_equity,
                "max_drawdown_inr": self.max_drawdown_inr,
                "max_drawdown_pct": self.max_drawdown_pct,
                "lifetime_max_drawdown_pct": self.lifetime_max_drawdown_pct,
                "todays_pnl": round(float(self.total_pnl or 0.0) - float(self.day_start_total_pnl or 0.0), 2),
                "is_circuit_breaker_triggered": getattr(self, "is_circuit_breaker_triggered", False),
            },
            "circuit_breaker": {
                "is_triggered": getattr(self, "is_circuit_breaker_triggered", False),
                "reason": getattr(self, "circuit_breaker_reason", ""),
                "triggered_at": getattr(self, "circuit_breaker_triggered_at", None),
                "max_daily_drawdown_pct": float(self.config.get("max_daily_drawdown_pct", _core.DEFAULT_MAX_DAILY_DD_PCT)),
            },
            "active_positions_count": len(self.positions),
            "active_positions": self.positions,
            "recent_closed_trades": self.closed_trades,
            "closed_trades": self.closed_trades,
            "total_closed_trades_count": len(self.closed_trades),
            "logs": self.logs[:30],
            "scanned_signals": self.scanned_signals,
        }

    @_core._session_locked
    def get_period_performance(self, period="all", execution_type=None):
        """
        Leaderboard stats for a time window ('today', 'week', 'month', 'all').
        Closed trades are bucketed by exit date (IST); open positions' unrealized P&L counts toward the current window.
        """
        period = str(period or "all").strip().lower()
        if period not in _core.LEADERBOARD_PERIODS or period == "all":
            return self.get_performance_analytics(execution_type=execution_type)

        today = _core.get_ist_now().date()
        if period == "today":
            start = today
        elif period == "week":
            start = today - timedelta(days=today.weekday())
        else:
            start = today.replace(day=1)

        et = str(execution_type or "").upper().strip()

        def _matches(item):
            if et in ("MANUAL", "MANUAL_ONLY"):
                return item.get("execution_type") == "MANUAL"
            if et:
                return item.get("execution_type") != "MANUAL"
            return True

        trades = []
        for t in self.closed_trades:
            if not _matches(t):
                continue
            exit_day = _core._parse_ist_date(t.get("exit_time") or t.get("closed_at"))
            if exit_day and start <= exit_day <= today:
                trades.append(t)
        unrealized = sum(float(p.get("unrealized_pnl", 0.0) or 0.0) for p in self.positions if _matches(p))

        wins = [t for t in trades if t.get("is_win")]
        losses = [t for t in trades if not t.get("is_win")]
        gross_profit = sum(float(t.get("gross_pnl", 0.0) or 0.0) for t in wins)
        gross_loss = abs(sum(float(t.get("gross_pnl", 0.0) or 0.0) for t in losses))
        total = len(trades)
        return {
            "total_trades": total,
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "win_rate": round(len(wins) / total * 100, 2) if total else 0.0,
            "net_pnl": round(sum(float(t.get("net_pnl", 0.0) or 0.0) for t in trades) + unrealized, 2),
            "profit_factor": (
                round(gross_profit / gross_loss, 2) if gross_loss > 0
                else (99.0 if gross_profit > 0 else (1.0 if total else 0.0))
            ),
        }

    @_core._session_locked
    def get_performance_analytics(self, execution_type=None):
        """Calculates win rate, profit factor, strategy and instrument breakdowns."""
        all_closed = self.closed_trades
        if execution_type:
            et_clean = str(execution_type).upper().strip()
            if et_clean in ("MANUAL", "MANUAL_ONLY"):
                target_trades = [t for t in all_closed if t.get("execution_type") == "MANUAL"]
                unrealized = sum(p.get("unrealized_pnl", 0.0) for p in self.positions if p.get("execution_type") == "MANUAL")
            else:
                target_trades = [t for t in all_closed if t.get("execution_type") != "MANUAL"]
                unrealized = sum(p.get("unrealized_pnl", 0.0) for p in self.positions if p.get("execution_type") != "MANUAL")
        else:
            target_trades = all_closed
            unrealized = self.unrealized_pnl

        total = len(target_trades)
        realized = sum(t.get("net_pnl", 0.0) for t in target_trades)
        net_total_pnl = round(realized + unrealized, 2)
        if total == 0:
            return {
                "total_trades": 0,
                "winning_trades": 0,
                "losing_trades": 0,
                "win_rate": 0.0,
                "net_pnl": net_total_pnl,
                "profit_factor": 0.0,
                "gross_profit": 0.0,
                "gross_loss": 0.0,
                "avg_win": 0.0,
                "avg_loss": 0.0,
                "max_drawdown_inr": self.max_drawdown_inr if not execution_type else 0.0,
                "max_drawdown_pct": self.max_drawdown_pct if not execution_type else 0.0,
                "avg_holding_duration_secs": 0,
                "strategy_performance": {},
                "instrument_performance": {},
            }

        wins = [t for t in target_trades if t.get("is_win")]
        losses = [t for t in target_trades if not t.get("is_win")]

        gross_profit = sum(t["gross_pnl"] for t in wins)
        gross_loss = abs(sum(t["gross_pnl"] for t in losses))

        win_rate = round((len(wins) / total) * 100, 2)
        profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_profit > 0 else 1.0)
        avg_win = round(gross_profit / len(wins), 2) if wins else 0.0
        avg_loss = round(gross_loss / len(losses), 2) if losses else 0.0
        avg_holding = int(sum(t.get("holding_seconds", 0) for t in target_trades) / total)

        # Strategy Breakdown
        strat_map = {}
        for t in target_trades:
            s = t.get("strategy", "Quantitative Momentum")
            if s not in strat_map:
                strat_map[s] = {"trades": 0, "wins": 0, "pnl": 0.0}
            strat_map[s]["trades"] += 1
            if t.get("is_win"):
                strat_map[s]["wins"] += 1
            strat_map[s]["pnl"] = round(strat_map[s]["pnl"] + t.get("net_pnl", 0.0), 2)

        for s in strat_map:
            strat_map[s]["win_rate"] = round((strat_map[s]["wins"] / strat_map[s]["trades"]) * 100, 1)

        # Instrument Breakdown
        inst_map = {}
        for t in target_trades:
            it = t.get("instrument_type", "EQUITY")
            if it not in inst_map:
                inst_map[it] = {"trades": 0, "wins": 0, "pnl": 0.0}
            inst_map[it]["trades"] += 1
            if t.get("is_win"):
                inst_map[it]["wins"] += 1
            inst_map[it]["pnl"] = round(inst_map[it]["pnl"] + t.get("net_pnl", 0.0), 2)

        for it in inst_map:
            inst_map[it]["win_rate"] = round((inst_map[it]["wins"] / inst_map[it]["trades"]) * 100, 1)

        return {
            "total_trades": total,
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "win_rate": win_rate,
            "net_pnl": net_total_pnl,
            "profit_factor": profit_factor,
            "gross_profit": round(gross_profit, 2),
            "gross_loss": round(gross_loss, 2),
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "max_drawdown_inr": self.max_drawdown_inr if not execution_type else 0.0,
            "max_drawdown_pct": self.max_drawdown_pct if not execution_type else 0.0,
            "avg_holding_duration_secs": avg_holding,
            "strategy_performance": strat_map,
            "instrument_performance": inst_map,
        }

    @_core._session_locked
    def save_to_db(self):
        """Persists session state, profile metrics, open stock positions, and completed trades to MongoDB Atlas & disk store."""
        self._recalculate_equity()
        analytics = self.get_performance_analytics()
        ret_pct = round((self.total_pnl / self.initial_capital) * 100, 2) if self.initial_capital > 0 else 0.0
        open_syms = [p.get("symbol") for p in self.positions]

        session_doc = {
            "user_name": self.user_name,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "status": self.status,
            "created_at": self.created_at,
            "last_updated": _core.get_ist_str(),
            "config": self.config,
            "account": {
                "initial_capital": self.initial_capital,
                "available_balance": self.available_balance,
                "allocated_margin": self.allocated_margin,
                "realized_pnl": self.realized_pnl,
                "unrealized_pnl": self.unrealized_pnl,
                "total_pnl": self.total_pnl,
                "total_charges": self.total_charges,
                "total_slippage": self.total_slippage,
                "account_equity": self.account_equity,
                "peak_equity": self.peak_equity,
                "max_drawdown_inr": self.max_drawdown_inr,
                "max_drawdown_pct": self.max_drawdown_pct,
                "overall_return_pct": ret_pct,
            },
            "risk_state": {
                "trading_day": self.trading_day,
                "day_start_total_pnl": self.day_start_total_pnl,
                "lifetime_max_drawdown_inr": self.lifetime_max_drawdown_inr,
                "lifetime_max_drawdown_pct": self.lifetime_max_drawdown_pct,
                "is_circuit_breaker_triggered": bool(self.is_circuit_breaker_triggered),
                "circuit_breaker_reason": self.circuit_breaker_reason,
                "circuit_breaker_triggered_at": self.circuit_breaker_triggered_at,
                "circuit_breaker_manually_reset": bool(self._circuit_breaker_manually_reset),
            },
            "positions": self.positions,
            # Full list here only until the per-trade stores confirm they hold every trade (trimmed below)
            "closed_trades": self.closed_trades,
            "history_reset_at": self._history_reset_at,
            "logs": self.logs[:50],
        }
        recent_trades = self.closed_trades[:_core.SESSION_DOC_RECENT_TRADES]  # list is newest-first

        profile_doc = {
            "user_name": self.user_name,
            "user_id": self.user_id,
            "instruments": self.config.get("instruments", ["EQUITY"]),
            "trading_style": self.config.get("trading_style", "HIGH_WINRATE"),
            "risk_profile": self.config.get("risk_profile", "MODERATE"),
            "holding_duration_mins": self.config.get("holding_duration_mins", 15),
            "initial_capital": self.initial_capital,
            "account_equity": self.account_equity,
            "available_balance": self.available_balance,
            "net_pnl": self.total_pnl,
            "return_pct": ret_pct,
            "win_rate": analytics.get("win_rate", 0.0),
            "total_trades": analytics.get("total_trades", 0),
            "winning_trades": analytics.get("winning_trades", 0),
            "losing_trades": analytics.get("losing_trades", 0),
            "profit_factor": analytics.get("profit_factor", 0.0),
            "max_drawdown_pct": self.max_drawdown_pct,
            "lifetime_max_drawdown_pct": self.lifetime_max_drawdown_pct,
            "open_positions_count": len(self.positions),
            "active_stocks": open_syms,
            "status": self.status,
            "last_active": _core.get_ist_str(),
            "updated_at_ts": time.time(),
        }

        local_saved = False
        mongo_saved = False

        # 1. SQLite: new trades as full rows + bounded session doc, in one transaction
        new_local_trades = [
            t for t in self.closed_trades
            if t.get("trade_id") and t["trade_id"] not in self._sqlite_synced_trade_ids
        ]
        all_local_have_ids = all(t.get("trade_id") for t in self.closed_trades)
        local_doc = dict(session_doc)
        if all_local_have_ids:
            local_doc["closed_trades"] = recent_trades
        try:
            _core._save_local_paper_record(self.user_name, local_doc, profile_doc, trades_to_store=new_local_trades)
            self._sqlite_synced_trade_ids.update(t["trade_id"] for t in new_local_trades)
            local_saved = True
        except (OSError, sqlite3.Error, TypeError, ValueError):
            _core.logger.exception("Could not persist paper trading data locally for %s", self.user_name)

        # 2. In-memory & disk JSON datastore: full history kept once under "trades"; session doc bounded.
        #    The disk write itself is coalesced (see request_datastore_flush).
        with _core._DATASTORE_LOCK:
            ds_doc = dict(session_doc)
            ds_doc["closed_trades"] = recent_trades
            _core.LOCAL_USER_DATASTORE["sessions"][self.user_name] = ds_doc
            _core.LOCAL_USER_DATASTORE["profiles"][self.user_name] = profile_doc
            _core.LOCAL_USER_DATASTORE["positions"][self.user_name] = list(self.positions)
            _core.LOCAL_USER_DATASTORE["trades"][self.user_name] = list(self.closed_trades)
        _core.request_datastore_flush()

        # 3. Persist to MongoDB Atlas if connected
        if self.db is not None:
            try:
                # Completed trades first (incremental: only trades not yet synced), so the session
                # document can be trimmed safely afterwards.
                for tr in self.closed_trades:
                    trade_id = tr.get("trade_id")
                    if not trade_id or trade_id in self._synced_closed_trade_ids:
                        continue
                    t_doc = dict(tr)
                    t_doc["user_name"] = self.user_name
                    self.db["paper_trades"].update_one(
                        {"trade_id": trade_id, "user_name": self.user_name},
                        {"$set": t_doc},
                        upsert=True
                    )
                    self._synced_closed_trade_ids.add(trade_id)

                mongo_doc = dict(session_doc)
                if all_local_have_ids and all(t["trade_id"] in self._synced_closed_trade_ids for t in self.closed_trades):
                    mongo_doc["closed_trades"] = recent_trades
                # Sessions collection
                self.db["paper_sessions"].update_one(
                    {"user_name": self.user_name},
                    {"$set": mongo_doc},
                    upsert=True
                )
                # Profiles collection (for Leaderboard & Profiles listing)
                self.db["paper_profiles"].update_one(
                    {"user_name": self.user_name},
                    {"$set": dict(profile_doc)},
                    upsert=True
                )
                # Active stock positions collection
                current_trade_ids = []
                for pos in self.positions:
                    p_doc = dict(pos)
                    p_doc["user_name"] = self.user_name
                    p_doc["status"] = "OPEN"
                    p_doc["last_synced"] = _core.get_ist_str()
                    trade_id = pos.get("trade_id")
                    if trade_id:
                        current_trade_ids.append(trade_id)
                        self.db["paper_positions"].update_one(
                            {"trade_id": trade_id},
                            {"$set": p_doc},
                            upsert=True
                        )
                # Mark exited positions as CLOSED in MongoDB
                if current_trade_ids:
                    self.db["paper_positions"].update_many(
                        {"user_name": self.user_name, "status": "OPEN", "trade_id": {"$nin": current_trade_ids}},
                        {"$set": {"status": "CLOSED", "closed_at_sync": _core.get_ist_str()}}
                    )
                else:
                    self.db["paper_positions"].update_many(
                        {"user_name": self.user_name, "status": "OPEN"},
                        {"$set": {"status": "CLOSED", "closed_at_sync": _core.get_ist_str()}}
                    )
                mongo_saved = True
                _core.PAPER_DB_STATUS.update(connected=True, last_write=_core.get_ist_str(), error=None)
            except Exception as e:
                _core.PAPER_DB_STATUS["error"] = type(e).__name__
                _core.logger.warning("Could not persist paper trading data to MongoDB for %s: %s", self.user_name, e)

        if not local_saved and not mongo_saved:
            _core.logger.warning("Paper trading profile [%s] persisted in-memory/disk datastore; local SQLite & Mongo were unavailable.", self.user_name)

        self._last_saved_at = time.time()
        self._last_saved_signature = self._persistence_signature()

    def _persistence_signature(self):
        """Fields whose change must be persisted immediately (vs. price-only mark-to-market updates)."""
        return (
            self.status,
            len(self.closed_trades),
            round(float(self.realized_pnl or 0.0), 2),
            bool(self.is_circuit_breaker_triggered),
            tuple(
                (p.get("trade_id"), p.get("stop_loss"), p.get("target_price"), p.get("quantity"),
                 p.get("trailing_state"), bool(p.get("quote_stale")))
                for p in self.positions
            ),
        )

    @_core._session_locked
    def save_if_changed(self, max_interval_secs=60.0):
        """
        Per-tick persistence. Saves at once when a trade opened/closed, SL/target/qty/status changed;
        otherwise (only prices moved) at most every `max_interval_secs`. The UI reads live in-memory
        state, so throttling price-only saves does not delay what users see.
        """
        if (
            self._persistence_signature() != self._last_saved_signature
            or time.time() - self._last_saved_at >= max_interval_secs
        ):
            self.save_to_db()
            return True
        return False

    def _purge_persisted_trade_history(self):
        """Deletes this profile's per-trade history from every store (used by reset())."""
        try:
            _core._purge_local_trade_history(self.user_name)
        except (OSError, sqlite3.Error):
            _core.logger.warning("Could not purge local trade history for %s", self.user_name)
        with _core._DATASTORE_LOCK:
            _core.LOCAL_USER_DATASTORE["trades"].pop(self.user_name, None)
        if self.db is not None:
            try:
                self.db["paper_trades"].delete_many({"user_name": self.user_name})
            except Exception as exc:
                _core.logger.warning("Could not purge MongoDB trade history for %s: %s", self.user_name, exc)

    def _load_full_trade_history(self, doc_trades, mongo_ok=True):
        """
        Rebuilds the complete closed-trade history (newest first) from the session document plus every
        per-trade store, de-duplicated by trade_id and excluding trades from before the last reset.
        """
        merged = {}
        no_id = []

        def _add(trade):
            if not isinstance(trade, dict):
                return
            tid = trade.get("trade_id")
            if not tid:
                no_id.append(trade)
            elif tid not in merged:
                merged[tid] = trade

        for t in doc_trades or []:
            _add(t)

        if self.db is not None and mongo_ok:
            try:
                mongo_ids = set()
                for t in self.db["paper_trades"].find({"user_name": self.user_name}, {"_id": 0}):
                    t.pop("user_name", None)
                    _add(t)
                    if t.get("trade_id"):
                        mongo_ids.add(t["trade_id"])
                self._synced_closed_trade_ids = mongo_ids
            except Exception as exc:
                _core.logger.warning("Could not load MongoDB trade history for %s: %s", self.user_name, exc)

        try:
            local_trades = _core._load_local_trade_history(self.user_name)
            for t in local_trades:
                _add(t)
            self._sqlite_synced_trade_ids = {t["trade_id"] for t in local_trades if t.get("trade_id")}
        except (OSError, sqlite3.Error):
            _core.logger.warning("Could not load SQLite trade history for %s", self.user_name)

        with _core._DATASTORE_LOCK:
            cached = list(_core.LOCAL_USER_DATASTORE["trades"].get(self.user_name) or [])
        for t in cached:
            _add(t)

        trades = list(merged.values()) + no_id
        reset_at = self._history_reset_at
        if reset_at:
            trades = [t for t in trades if str(t.get("exit_time") or "") >= reset_at]
        trades.sort(key=lambda t: str(t.get("exit_time") or t.get("closed_at") or ""), reverse=True)
        return trades

    @_core._session_locked
    def load_from_db(self):
        """Restores user session state, balances, and history from MongoDB or durable SQLite."""
        self._db_load_error = False
        mongo_failed = False
        local_failed = False

        mongo_doc = None
        if self.db is not None:
            try:
                mongo_doc = self.db["paper_sessions"].find_one({"user_name": self.user_name})
            except Exception as e:
                mongo_failed = True
                _core.logger.warning("Could not load paper trading data from MongoDB for %s: %s", self.user_name, e)

        local_record = None
        try:
            local_record = _core._load_local_paper_record(self.user_name)
        except (OSError, sqlite3.Error, TypeError, ValueError):
            local_failed = True
            _core.logger.exception("Could not load local paper trading data for %s", self.user_name)

        local_doc = local_record["session"] if local_record else None
        doc = mongo_doc
        if local_doc and (
            not mongo_doc
            or _core._document_updated_at(local_doc) > _core._document_updated_at(mongo_doc)
        ):
            doc = local_doc

        if not doc:
            with _core._DATASTORE_LOCK:
                cached_doc = _core.LOCAL_USER_DATASTORE["sessions"].get(self.user_name)
                doc = dict(cached_doc) if isinstance(cached_doc, dict) else None

        if not doc:
            self._db_load_error = bool(mongo_failed or local_failed)
            return False

        try:
            self.session_id = doc.get("session_id", self.session_id)
            self.user_id = doc.get("user_id", self.user_id)
            self.status = doc.get("status", self.status)
            self.created_at = doc.get("created_at", self.created_at)
            if "config" in doc and doc["config"]:
                self.config.update(doc["config"])
            acc = doc.get("account", {})
            self.initial_capital = float(acc.get("initial_capital", self.initial_capital))
            self.available_balance = float(acc.get("available_balance", self.available_balance))
            self.allocated_margin = float(acc.get("allocated_margin", self.allocated_margin))
            self.realized_pnl = float(acc.get("realized_pnl", self.realized_pnl))
            self.unrealized_pnl = float(acc.get("unrealized_pnl", self.unrealized_pnl))
            self.total_pnl = float(acc.get("total_pnl", self.total_pnl))
            self.total_charges = float(acc.get("total_charges", self.total_charges))
            self.total_slippage = float(acc.get("total_slippage", self.total_slippage))
            self.account_equity = float(acc.get("account_equity", self.account_equity))
            self.peak_equity = float(acc.get("peak_equity", self.peak_equity))
            self.max_drawdown_inr = float(acc.get("max_drawdown_inr", self.max_drawdown_inr))
            self.max_drawdown_pct = float(acc.get("max_drawdown_pct", self.max_drawdown_pct))
            risk = doc.get("risk_state") or {}
            # Documents saved before the daily risk window existed get "LEGACY" so the first check
            # rolls them into a fresh trading day (un-sticking profiles halted by lifetime drawdown).
            self.trading_day = risk.get("trading_day") or "LEGACY"
            self.day_start_total_pnl = float(risk.get("day_start_total_pnl", self.total_pnl) or 0.0)
            self.lifetime_max_drawdown_inr = max(float(risk.get("lifetime_max_drawdown_inr") or 0.0), self.max_drawdown_inr)
            self.lifetime_max_drawdown_pct = max(float(risk.get("lifetime_max_drawdown_pct") or 0.0), self.max_drawdown_pct)
            self.is_circuit_breaker_triggered = bool(risk.get("is_circuit_breaker_triggered", False))
            self.circuit_breaker_reason = risk.get("circuit_breaker_reason") or ""
            self.circuit_breaker_triggered_at = risk.get("circuit_breaker_triggered_at")
            self._circuit_breaker_manually_reset = bool(risk.get("circuit_breaker_manually_reset", False))
            # Profiles saved with the old 5% default move to the new one, and a lock that is now
            # within the limit is released. There is no UI to choose 5% deliberately.
            if float(self.config.get("max_daily_drawdown_pct") or 0.0) in (0.0, _core.LEGACY_MAX_DAILY_DD_PCT):
                self.config["max_daily_drawdown_pct"] = _core.DEFAULT_MAX_DAILY_DD_PCT
                if (self.is_circuit_breaker_triggered and "drawdown" in self.circuit_breaker_reason.lower()
                        and self.max_drawdown_pct < _core.DEFAULT_MAX_DAILY_DD_PCT
                        and not self._get_connected_real_broker()):
                    self.is_circuit_breaker_triggered = False
                    self.circuit_breaker_reason = ""
                    self.circuit_breaker_triggered_at = None
            self.positions = doc.get("positions", [])
            self._history_reset_at = doc.get("history_reset_at") or None
            # The session document only embeds recent trades; rebuild the full history from the per-trade stores
            self.closed_trades = self._load_full_trade_history(doc.get("closed_trades", []), mongo_ok=not mongo_failed)
            self.logs = doc.get("logs", [])
            self._restored_from_db = True
            return True
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            _core.logger.exception("Could not restore paper trading data for %s", self.user_name)
            return False
