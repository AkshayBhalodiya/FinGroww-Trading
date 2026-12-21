"""
Agents 8-12: Risk Manager (Final Veto), Trade Decision, Paper Execution,
Performance Analyst, and User Intelligence Agents.
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from agents.base_agent import BaseTradingAgent
from agents.schemas import (
    AgentInput,
    AgentOutput,
    EvidenceItem,
    KillSwitchState,
    RiskDecision,
    ScoreBreakdown,
)


class RiskManagerAgent(BaseTradingAgent):
    """Agent 8: FINAL VETO AUTHORITY — Kill Switch, daily loss limit, position sizing, stale-data rejection."""

    agent_id = "risk_manager"
    agent_name = "Risk Manager Agent"
    allowed_tools = frozenset({"read_account", "log_risk_event", "toggle_kill_switch"})
    timeout_sec = 3.0

    _kill_lock = threading.Lock()
    _global_kill_switch = KillSwitchState(scope="GLOBAL", active=False)
    _user_kill_switches: Dict[str, KillSwitchState] = {}

    @classmethod
    def set_kill_switch(
        cls,
        active: bool,
        scope: str = "GLOBAL",
        user_id: Optional[str] = None,
        reason: Optional[str] = None,
        updated_by: str = "system",
    ) -> KillSwitchState:
        with cls._kill_lock:
            state = KillSwitchState(
                scope="USER" if scope == "USER" else "GLOBAL",
                user_id=user_id,
                active=bool(active),
                reason=reason,
                updated_by=updated_by,
            )
            if state.scope == "GLOBAL":
                cls._global_kill_switch = state
            elif user_id:
                cls._user_kill_switches[user_id] = state
            return state

    @classmethod
    def get_kill_switch(cls, user_id: Optional[str] = None) -> KillSwitchState:
        with cls._kill_lock:
            if cls._global_kill_switch.active:
                return cls._global_kill_switch
            if user_id and user_id in cls._user_kill_switches:
                return cls._user_kill_switches[user_id]
            return cls._global_kill_switch

    def _log_risk_event(self, user_id: str, trace_id: str, event_type: str, reason: str, metrics: Dict[str, Any]) -> None:
        try:
            from backend.database import db_manager
            if not getattr(db_manager, "_initialized", False):
                db_manager.init()
            db_manager.collection("risk_events").insert_one({
                "event_id": f"rsk_{uuid.uuid4().hex[:12]}",
                "user_id": user_id,
                "trace_id": trace_id,
                "event_type": event_type,
                "reason": reason,
                "metrics": metrics,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except Exception:
            pass

    def _execute(self, inp: AgentInput) -> AgentOutput:
        ctx = inp.context or {}
        ks = self.get_kill_switch(inp.user_id)
        if ks.active:
            reason = f"Kill switch active ({ks.scope}): {ks.reason or 'Halted'}"
            self.use_tool("log_risk_event", self._log_risk_event, inp.user_id, inp.trace_id, "KILL_SWITCH", reason, {})
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                risk_decision=RiskDecision(approved=False, veto_reason=reason, kill_switch_active=True),
                evidence=[EvidenceItem(metric="Kill Switch", value=True, source="risk_manager")],
            )

        freshness = ctx.get("data_freshness_sec")
        if freshness is not None and float(freshness) > 120.0:
            reason = f"Stale market data rejected ({freshness}s > 120s)"
            self.use_tool("log_risk_event", self._log_risk_event, inp.user_id, inp.trace_id, "STALE_DATA", reason, {"freshness": freshness})
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                risk_decision=RiskDecision(approved=False, veto_reason=reason),
                evidence=[EvidenceItem(metric="Data Freshness", value=freshness, source="risk_manager")],
            )

        daily_pnl = float(ctx.get("daily_pnl") or 0.0)
        daily_loss_limit = float(ctx.get("daily_loss_limit_inr") or 5000.0)
        if daily_pnl <= -abs(daily_loss_limit):
            reason = f"Daily loss limit breached (PnL {daily_pnl} <= -{daily_loss_limit})"
            self.use_tool("log_risk_event", self._log_risk_event, inp.user_id, inp.trace_id, "DAILY_LOSS_LIMIT", reason, {"daily_pnl": daily_pnl})
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                risk_decision=RiskDecision(approved=False, veto_reason=reason, daily_loss_used_inr=abs(daily_pnl)),
                evidence=[EvidenceItem(metric="Daily PnL", value=daily_pnl, source="risk_manager")],
            )

        open_count = int(ctx.get("open_positions_count") or 0)
        max_open = int(ctx.get("max_open_positions") or 5)
        if open_count >= max_open:
            reason = f"Max open positions reached ({open_count}/{max_open})"
            self.use_tool("log_risk_event", self._log_risk_event, inp.user_id, inp.trace_id, "VETO", reason, {"open_count": open_count})
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                risk_decision=RiskDecision(approved=False, veto_reason=reason),
            )

        entry = float(ctx.get("entry_price") or 0.0)
        sl = float(ctx.get("stop_loss") or 0.0)
        capital = float(ctx.get("capital") or 100000.0)
        risk_pct = float(ctx.get("risk_per_trade_pct") or 1.0)
        max_risk_inr = round(capital * (risk_pct / 100.0), 2)
        risk_per_share = abs(entry - sl)

        if entry <= 0 or risk_per_share <= 0:
            reason = "No trade this run: the agents could not work out an entry price and stop-loss, usually because market data was unavailable. Try again in a minute."
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                risk_decision=RiskDecision(approved=False, veto_reason=reason),
            )

        qty = max(1, int(min(max_risk_inr / risk_per_share, (capital * 0.25) / entry)))
        rd = RiskDecision(
            approved=True,
            recommended_qty=qty,
            max_risk_inr=max_risk_inr,
            daily_loss_used_inr=abs(min(0.0, daily_pnl)),
            kill_switch_active=False,
        )
        decision = ctx.get("decision") or "BUY"
        return self.build_output(
            inp=inp,
            status="OK",
            decision=decision if decision in ("BUY", "SELL") else "HOLD",
            confidence=95.0,
            risk_decision=rd,
            evidence=[
                EvidenceItem(metric="Recommended Qty", value=qty, source="risk_manager"),
                EvidenceItem(metric="Max Risk INR", value=max_risk_inr, source="risk_manager"),
            ],
        )


class TradeDecisionAgent(BaseTradingAgent):
    """Agent 9: Aggregates signals from Agents 1-7 & 12 into a 100-pt consensus decision."""

    agent_id = "trade_decision"
    agent_name = "Trade Decision Agent"
    allowed_tools = frozenset({"aggregate_consensus"})
    timeout_sec = 4.0

    def _execute(self, inp: AgentInput) -> AgentOutput:
        ctx = inp.context or {}
        sb_raw = ctx.get("score_breakdown")
        if not sb_raw:
            return self.build_output(
                inp=inp,
                status="DEGRADED",
                decision="NO_TRADE",
                confidence=None,
                warnings=["Missing 100-point score_breakdown; refusing to fabricate consensus."],
            )
        sb = sb_raw if isinstance(sb_raw, ScoreBreakdown) else ScoreBreakdown(**sb_raw)
        direction = ctx.get("direction") or "NO_TRADE"
        min_threshold = int(ctx.get("min_score_threshold") or 60)

        if direction not in ("BUY", "SELL") or sb.total_score < min_threshold:
            return self.build_output(
                inp=inp,
                status="OK",
                decision="NO_TRADE",
                confidence=float(sb.total_score),
                score_breakdown=sb,
                evidence=[EvidenceItem(metric="Consensus Score", value=sb.total_score, source="trade_decision")],
            )

        return self.build_output(
            inp=inp,
            status="OK",
            decision=direction,
            confidence=float(sb.total_score),
            score_breakdown=sb,
            data_freshness_sec=ctx.get("data_freshness_sec"),
            evidence=[
                EvidenceItem(metric="Consensus Score", value=sb.total_score, source="trade_decision"),
                EvidenceItem(metric="Consensus Action", value=direction, source="trade_decision"),
            ],
            payload={"live_price": ctx.get("live_price")},
        )


class PaperExecutionAgent(BaseTradingAgent):
    """Agent 10: Paper-trading-only order executor. Refuses any trade without Risk Manager approval."""

    agent_id = "paper_execution"
    agent_name = "Paper Execution Agent"
    allowed_tools = frozenset({"paper_order_submit"})
    timeout_sec = 5.0

    def __init__(self, bus: Any = None, db: Any = None, order_executor: Optional[Callable[[Dict[str, Any]], Any]] = None):
        super().__init__(bus=bus, db=db)
        self.order_executor = order_executor

    def _execute(self, inp: AgentInput) -> AgentOutput:
        ctx = inp.context or {}
        if not ctx.get("risk_approved", False):
            return self.build_output(
                inp=inp,
                status="VETOED",
                decision="VETOED",
                confidence=100.0,
                warnings=[ctx.get("veto_reason") or "Execution blocked: Risk Manager approval required."],
            )

        order_payload = {
            "user_id": inp.user_id,
            "trace_id": inp.trace_id,
            "symbol": inp.symbol,
            "side": ctx.get("side", "BUY"),
            "qty": int(ctx.get("qty") or 1),
            "entry_price": float(ctx.get("entry_price") or 0.0),
            "stop_loss": float(ctx.get("stop_loss") or 0.0),
            "target_price": float(ctx.get("target_price") or 0.0),
            "mode": "PAPER",
        }
        exec_result = {"status": "SIMULATED_PAPER_FILLED", "order": order_payload}
        if self.order_executor:
            exec_result = self.use_tool("paper_order_submit", self.order_executor, order_payload)

        return self.build_output(
            inp=inp,
            status="OK",
            decision=order_payload["side"] if order_payload["side"] in ("BUY", "SELL") else "HOLD",
            confidence=95.0,
            evidence=[EvidenceItem(metric="Paper Order", value="PAPER_FILLED", source="paper_execution")],
            payload={"execution": exec_result},
        )


class PerformanceAnalystAgent(BaseTradingAgent):
    """Agent 11: Evaluates trade outcomes, win-rate, and per-agent performance metrics."""

    agent_id = "performance_analyst"
    agent_name = "Performance Analyst Agent"
    allowed_tools = frozenset({"read_trades"})
    timeout_sec = 6.0

    def _execute(self, inp: AgentInput) -> AgentOutput:
        trades: List[Dict[str, Any]] = []
        try:
            from backend.database import db_manager
            if not getattr(db_manager, "_initialized", False):
                db_manager.init()
            trades = self.use_tool(
                "read_trades",
                lambda: list(db_manager.collection("paper_trades").find({"user_id": inp.user_id}).limit(200)),
            )
        except Exception:
            trades = []

        total = len(trades)
        wins = sum(1 for t in trades if float(t.get("net_pnl") or t.get("pnl") or 0.0) > 0)
        win_rate = round((wins / total) * 100.0, 2) if total > 0 else 0.0
        net_pnl = round(sum(float(t.get("net_pnl") or t.get("pnl") or 0.0) for t in trades), 2)

        return self.build_output(
            inp=inp,
            status="OK",
            decision="HOLD",
            confidence=80.0 if total > 0 else 50.0,
            evidence=[
                EvidenceItem(metric="Total Trades", value=total, source="paper_trades"),
                EvidenceItem(metric="Win Rate %", value=win_rate, source="performance_analyst"),
            ],
            payload={"total_trades": total, "wins": wins, "win_rate": win_rate, "net_pnl": net_pnl},
        )


class UserIntelligenceAgent(BaseTradingAgent):
    """Agent 12: Adapts trade filters to user profile, risk tolerance, and preferences."""

    agent_id = "user_intelligence"
    agent_name = "User Intelligence Agent"
    allowed_tools = frozenset({"read_preferences"})
    timeout_sec = 4.0

    def _execute(self, inp: AgentInput) -> AgentOutput:
        pref: Dict[str, Any] = {}
        try:
            from backend.database import db_manager
            if not getattr(db_manager, "_initialized", False):
                db_manager.init()
            pref = self.use_tool(
                "read_preferences",
                lambda: db_manager.collection("preferences").find_one({"user_id": inp.user_id}) or {},
            )
        except Exception:
            pref = {}

        risk_profile = str(pref.get("risk_profile") or "BALANCED").upper()
        min_score = 78 if risk_profile == "CONSERVATIVE" else (55 if risk_profile == "AGGRESSIVE" else 65)
        return self.build_output(
            inp=inp,
            status="OK",
            decision="HOLD",
            confidence=85.0,
            evidence=[EvidenceItem(metric="User Risk Profile", value=risk_profile, source="preferences")],
            payload={"risk_profile": risk_profile, "min_score_threshold": min_score},
        )
