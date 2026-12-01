"""
TwelveAgentOrchestrator: Coordinates all 12 specialized FinGroww agents
with EventBus emission, MongoDB/local snapshot & signal persistence,
and non-bypassable Risk Manager Final Veto & Kill Switch enforcement.
"""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from agents.analysis_agents import (
    BreakoutMomentumAgent,
    OptionsIntelligenceAgent,
    TechnicalAnalystAgent,
)
from agents.decision_execution_agents import (
    PaperExecutionAgent,
    PerformanceAnalystAgent,
    RiskManagerAgent,
    TradeDecisionAgent,
    UserIntelligenceAgent,
)
from agents.event_bus import EventBus
from agents.market_intelligence_agents import (
    MarketMasterAgent,
    NewsEventAgent,
    SectorIntelligenceAgent,
    StockScannerAgent,
)
from agents.schemas import AgentInput, AgentOutput


class TwelveAgentOrchestrator:
    """Master coordinator for the 12-agent autonomous research & paper trading pipeline."""

    _instance = None
    _lock = threading.Lock()

    @classmethod
    def get_instance(
        cls,
        quote_resolver: Optional[Callable] = None,
        chart_resolver: Optional[Callable] = None,
        option_quote_resolver: Optional[Callable] = None,
        market_status_resolver: Optional[Callable] = None,
    ) -> "TwelveAgentOrchestrator":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(
                    quote_resolver=quote_resolver,
                    chart_resolver=chart_resolver,
                    option_quote_resolver=option_quote_resolver,
                    market_status_resolver=market_status_resolver,
                )
            else:
                cls._instance.attach_resolvers(
                    quote_resolver=quote_resolver,
                    chart_resolver=chart_resolver,
                    option_quote_resolver=option_quote_resolver,
                    market_status_resolver=market_status_resolver,
                )
            return cls._instance

    def __init__(
        self,
        quote_resolver: Optional[Callable] = None,
        chart_resolver: Optional[Callable] = None,
        option_quote_resolver: Optional[Callable] = None,
        market_status_resolver: Optional[Callable] = None,
        bus: Optional[EventBus] = None,
    ):
        self.bus = bus or EventBus(max_audit_history=300)
        self.quote_resolver = quote_resolver
        self.chart_resolver = chart_resolver
        self.option_quote_resolver = option_quote_resolver
        self.market_status_resolver = market_status_resolver

        self.market_master = MarketMasterAgent(
            bus=self.bus, quote_resolver=quote_resolver, market_status_resolver=market_status_resolver
        )
        self.sector_intelligence = SectorIntelligenceAgent(bus=self.bus, quote_resolver=quote_resolver)
        self.news_event = NewsEventAgent(bus=self.bus)
        self.stock_scanner = StockScannerAgent(bus=self.bus, quote_resolver=quote_resolver)
        self.technical_analyst = TechnicalAnalystAgent(
            bus=self.bus, quote_resolver=quote_resolver, chart_resolver=chart_resolver
        )
        self.options_intelligence = OptionsIntelligenceAgent(
            bus=self.bus, option_quote_resolver=option_quote_resolver
        )
        self.breakout_momentum = BreakoutMomentumAgent(
            bus=self.bus, quote_resolver=quote_resolver, chart_resolver=chart_resolver
        )
        self.risk_manager = RiskManagerAgent(bus=self.bus)
        self.trade_decision = TradeDecisionAgent(bus=self.bus)
        self.paper_execution = PaperExecutionAgent(bus=self.bus)
        self.performance_analyst = PerformanceAnalystAgent(bus=self.bus)
        self.user_intelligence = UserIntelligenceAgent(bus=self.bus)

        self.all_agents = [
            self.market_master,
            self.sector_intelligence,
            self.news_event,
            self.stock_scanner,
            self.technical_analyst,
            self.options_intelligence,
            self.breakout_momentum,
            self.risk_manager,
            self.trade_decision,
            self.paper_execution,
            self.performance_analyst,
            self.user_intelligence,
        ]
        self.last_cycles: Dict[str, Dict[str, Any]] = {}

    def attach_resolvers(
        self,
        quote_resolver: Optional[Callable] = None,
        chart_resolver: Optional[Callable] = None,
        option_quote_resolver: Optional[Callable] = None,
        market_status_resolver: Optional[Callable] = None,
    ) -> None:
        if quote_resolver:
            self.quote_resolver = quote_resolver
            self.market_master.quote_resolver = quote_resolver
            self.sector_intelligence.quote_resolver = quote_resolver
            self.stock_scanner.quote_resolver = quote_resolver
            self.technical_analyst.quote_resolver = quote_resolver
            self.breakout_momentum.quote_resolver = quote_resolver
        if chart_resolver:
            self.chart_resolver = chart_resolver
            self.technical_analyst.chart_resolver = chart_resolver
            self.breakout_momentum.chart_resolver = chart_resolver
        if option_quote_resolver:
            self.option_quote_resolver = option_quote_resolver
            self.options_intelligence.option_quote_resolver = option_quote_resolver
        if market_status_resolver:
            self.market_status_resolver = market_status_resolver
            self.market_master.market_status_resolver = market_status_resolver

    def get_overview(self) -> List[Dict[str, Any]]:
        return [
            {
                "agent_id": a.agent_id,
                "agent_name": a.agent_name,
                "allowed_tools": sorted(a.allowed_tools),
                "timeout_sec": a.timeout_sec,
                "last_status": a.last_status,
                "last_duration_ms": a.last_duration_ms,
                "run_count": a.run_count,
                "error_count": a.error_count,
            }
            for a in self.all_agents
        ]

    def run_cycle(
        self,
        user_id: str = "default",
        symbol: Optional[str] = None,
        execute_paper: bool = False,
        capital: float = 100000.0,
        daily_pnl: float = 0.0,
        daily_loss_limit_inr: float = 5000.0,
        open_positions_count: int = 0,
    ) -> Dict[str, Any]:
        trace_id = f"tr_{uuid.uuid4().hex[:12]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        mm_out = self.market_master.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol="NIFTY 50"))
        ss_out = self.stock_scanner.run(AgentInput(trace_id=trace_id, user_id=user_id))

        target_sym = (symbol or "").upper().strip()
        if not target_sym:
            cands = ss_out.payload.get("candidates") or []
            target_sym = cands[0]["symbol"] if cands else "RELIANCE"

        si_out = self.sector_intelligence.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))
        ne_out = self.news_event.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))
        ui_out = self.user_intelligence.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))
        oi_out = self.options_intelligence.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))

        ta_out = self.technical_analyst.run(
            AgentInput(
                trace_id=trace_id,
                user_id=user_id,
                symbol=target_sym,
                context={"options_data": oi_out.payload if oi_out.status == "OK" else None},
            )
        )
        bm_out = self.breakout_momentum.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))

        sb = ta_out.score_breakdown
        min_thresh = int(ui_out.payload.get("min_score_threshold") or 60)
        td_out = self.trade_decision.run(
            AgentInput(
                trace_id=trace_id,
                user_id=user_id,
                symbol=target_sym,
                context={
                    "score_breakdown": sb.model_dump() if sb else None,
                    "direction": ta_out.decision,
                    "live_price": ta_out.payload.get("live_price"),
                    "data_freshness_sec": ta_out.data_freshness_sec,
                    "min_score_threshold": min_thresh,
                },
            )
        )

        live_price = float(ta_out.payload.get("live_price") or 0.0)
        atr = float(bm_out.payload.get("atr") or max(live_price * 0.01, 1.0))
        is_buy = td_out.decision == "BUY"
        stop_loss = round(live_price - 1.5 * atr if is_buy else live_price + 1.5 * atr, 2) if live_price > 0 else 0.0
        target_price = round(live_price + 3.0 * atr if is_buy else live_price - 3.0 * atr, 2) if live_price > 0 else 0.0

        rm_out = self.risk_manager.run(
            AgentInput(
                trace_id=trace_id,
                user_id=user_id,
                symbol=target_sym,
                context={
                    "decision": td_out.decision,
                    "entry_price": live_price,
                    "stop_loss": stop_loss,
                    "capital": capital,
                    "daily_pnl": daily_pnl,
                    "daily_loss_limit_inr": daily_loss_limit_inr,
                    "open_positions_count": open_positions_count,
                    "data_freshness_sec": ta_out.data_freshness_sec,
                },
            )
        )
        risk_approved = bool(rm_out.risk_decision and rm_out.risk_decision.approved)

        if execute_paper and td_out.decision in ("BUY", "SELL"):
            pe_out = self.paper_execution.run(
                AgentInput(
                    trace_id=trace_id,
                    user_id=user_id,
                    symbol=target_sym,
                    context={
                        "risk_approved": risk_approved,
                        "veto_reason": rm_out.risk_decision.veto_reason if rm_out.risk_decision else "Risk check failed",
                        "side": td_out.decision,
                        "qty": rm_out.risk_decision.recommended_qty if rm_out.risk_decision else 0,
                        "entry_price": live_price,
                        "stop_loss": stop_loss,
                        "target_price": target_price,
                    },
                )
            )
        else:
            pe_out = AgentOutput(
                agent_id=self.paper_execution.agent_id,
                agent_name=self.paper_execution.agent_name,
                trace_id=trace_id,
                symbol=target_sym,
                status="VETOED" if not risk_approved else "OK",
                decision="VETOED" if not risk_approved else "HOLD",
            )

        pa_out = self.performance_analyst.run(AgentInput(trace_id=trace_id, user_id=user_id, symbol=target_sym))

        outputs = [
            mm_out, si_out, ne_out, ss_out, ta_out, oi_out,
            bm_out, rm_out, td_out, pe_out, pa_out, ui_out,
        ]
        summary = {
            "ok": True,
            "trace_id": trace_id,
            "symbol": target_sym,
            "timestamp_utc": now_iso,
            "consensus": {
                "decision": td_out.decision,
                "confidence": td_out.confidence,
                "score_breakdown": sb.model_dump() if sb else None,
                "entry_price": live_price,
                "stop_loss": stop_loss,
                "target_price": target_price,
            },
            "risk": rm_out.risk_decision.model_dump() if rm_out.risk_decision else {"approved": False},
            "execution": pe_out.model_dump(),
            "agents": [o.model_dump() for o in outputs],
        }
        self.last_cycles[target_sym] = summary
        self._persist_cycle(summary, mm_out, ss_out)
        return summary

    def _persist_cycle(self, summary: Dict[str, Any], mm_out: AgentOutput, ss_out: AgentOutput) -> None:
        try:
            from backend.database import db_manager
            if not getattr(db_manager, "_initialized", False):
                db_manager.init()
            now_iso = summary["timestamp_utc"]
            db_manager.collection("market_snapshots").insert_one({
                "snapshot_id": f"snap_{uuid.uuid4().hex[:10]}",
                "market_open": mm_out.payload.get("market_open"),
                "nifty_ltp": mm_out.payload.get("nifty_ltp"),
                "banknifty_ltp": mm_out.payload.get("banknifty_ltp"),
                "regime": mm_out.payload.get("regime"),
                "captured_at": now_iso,
            })
            db_manager.collection("stock_scans").insert_one({
                "scan_id": f"scan_{uuid.uuid4().hex[:10]}",
                "user_id": "system",
                "matched_symbols": [c["symbol"] for c in (ss_out.payload.get("candidates") or [])],
                "scanned_at": now_iso,
            })
            db_manager.collection("trade_signals").insert_one({
                "signal_id": f"sig_{uuid.uuid4().hex[:10]}",
                "trace_id": summary["trace_id"],
                "symbol": summary["symbol"],
                "side": summary["consensus"]["decision"],
                "entry_price": summary["consensus"]["entry_price"],
                "stop_loss": summary["consensus"]["stop_loss"],
                "target_price": summary["consensus"]["target_price"],
                "total_score": (summary["consensus"].get("score_breakdown") or {}).get("total_score", 0),
                "risk_veto": not summary["risk"].get("approved", False),
                "created_at": now_iso,
            })
        except Exception:
            pass
