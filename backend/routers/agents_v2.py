"""
FinGroww SaaS Platform — FastAPI v2 12-Agent & Risk Control Router (/api/v2/agents/*, /api/v2/risk/*).
"""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Query
from pydantic import BaseModel

from agents.decision_execution_agents import RiskManagerAgent
from agents.orchestrator_12 import TwelveAgentOrchestrator
from backend.database import db_manager

router = APIRouter(prefix="/api/v2", tags=["12-Agent Swarm & Risk v2"])


class RunCycleRequest(BaseModel):
    user_id: str = "default"
    symbol: Optional[str] = None
    execute_paper: bool = False
    capital: float = 100000.0
    daily_pnl: float = 0.0
    daily_loss_limit_inr: float = 5000.0
    open_positions_count: int = 0


class KillSwitchRequest(BaseModel):
    active: bool
    scope: str = "GLOBAL"
    user_id: Optional[str] = None
    reason: Optional[str] = "Manual operator toggle"
    updated_by: str = "admin"


def _get_orchestrator() -> TwelveAgentOrchestrator:
    try:
        import fingroww_market_server as srv
        return TwelveAgentOrchestrator.get_instance(
            quote_resolver=getattr(srv, "resolve_paper_quote", None),
            chart_resolver=getattr(srv, "paper_chart_resolver", None),
            option_quote_resolver=getattr(srv, "resolve_option_quote", None),
            market_status_resolver=getattr(srv, "get_nse_market_status", None),
        )
    except Exception:
        return TwelveAgentOrchestrator.get_instance()


@router.get("/agents/overview")
def agents_overview():
    orch = _get_orchestrator()
    return {"ok": True, "count": len(orch.all_agents), "agents": orch.get_overview()}


@router.post("/agents/run-cycle")
def agents_run_cycle(body: RunCycleRequest):
    orch = _get_orchestrator()
    return orch.run_cycle(
        user_id=body.user_id,
        symbol=body.symbol,
        execute_paper=body.execute_paper,
        capital=body.capital,
        daily_pnl=body.daily_pnl,
        daily_loss_limit_inr=body.daily_loss_limit_inr,
        open_positions_count=body.open_positions_count,
    )


@router.get("/agents/consensus/{symbol}")
def agents_consensus(symbol: str, user_id: str = "default"):
    orch = _get_orchestrator()
    sym = symbol.upper().strip()
    cached = orch.last_cycles.get(sym)
    if cached:
        return cached
    return orch.run_cycle(user_id=user_id, symbol=sym, execute_paper=False)


@router.get("/agents/executions")
def agents_executions(limit: int = 40):
    if not getattr(db_manager, "_initialized", False):
        db_manager.init()
    safe_limit = max(1, min(200, int(limit)))
    rows = list(db_manager.collection("agent_executions").find({}, {"_id": 0}).limit(safe_limit))
    return {"ok": True, "count": len(rows), "executions": rows}


@router.get("/agents/performance")
def agents_performance():
    orch = _get_orchestrator()
    return {"ok": True, "agents": orch.get_overview()}


@router.get("/risk/status")
def risk_status(user_id: Optional[str] = None):
    ks = RiskManagerAgent.get_kill_switch(user_id=user_id)
    return {"ok": True, "kill_switch": ks.model_dump()}


@router.post("/risk/kill-switch")
def risk_kill_switch(body: KillSwitchRequest):
    state = RiskManagerAgent.set_kill_switch(
        active=body.active,
        scope=body.scope,
        user_id=body.user_id,
        reason=body.reason,
        updated_by=body.updated_by,
    )
    return {"ok": True, "kill_switch": state.model_dump()}


@router.get("/risk/events")
def risk_events(limit: int = 50):
    if not getattr(db_manager, "_initialized", False):
        db_manager.init()
    safe_limit = max(1, min(200, int(limit)))
    rows = list(db_manager.collection("risk_events").find({}, {"_id": 0}).limit(safe_limit))
    return {"ok": True, "count": len(rows), "events": rows}
