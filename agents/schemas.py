"""
Pydantic v2 Input/Output & Governance Schemas for FinGroww 12-Agent System.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


AgentStatus = Literal["OK", "DEGRADED", "TIMEOUT", "ERROR", "VETOED"]
TradeDecisionType = Literal["BUY", "SELL", "HOLD", "NO_TRADE", "VETOED"]


class EvidenceItem(BaseModel):
    """Auditable piece of supporting market or risk evidence."""
    metric: str
    value: Any
    source: str
    timestamp_ist: Optional[str] = None


class ScoreBreakdown(BaseModel):
    """Transparent 100-point Multi-Timeframe Confluence Score Breakdown."""
    trend_1h: int = Field(default=0, ge=0, le=20)
    structure_15m: int = Field(default=0, ge=0, le=30)
    breakout_volume_fib: int = Field(default=0, ge=0, le=25)
    entry_5m: int = Field(default=0, ge=0, le=15)
    options_oi_pcr: int = Field(default=0, ge=0, le=10)
    total_score: int = Field(default=0, ge=0, le=100)
    missing_confirmations: List[str] = Field(default_factory=list)


class RiskDecision(BaseModel):
    """Final Risk Manager Veto & Sizing Decision."""
    approved: bool
    veto_reason: Optional[str] = None
    recommended_qty: int = Field(default=0, ge=0)
    max_risk_inr: float = Field(default=0.0, ge=0.0)
    daily_loss_used_inr: float = Field(default=0.0)
    kill_switch_active: bool = False


class KillSwitchState(BaseModel):
    """Global or user-scoped kill switch status."""
    scope: Literal["GLOBAL", "USER"] = "GLOBAL"
    user_id: Optional[str] = None
    active: bool = False
    reason: Optional[str] = None
    updated_by: Optional[str] = None
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class AgentInput(BaseModel):
    """Standardized input envelope passed to every trading agent."""
    trace_id: str
    user_id: str = "default"
    symbol: Optional[str] = None
    timeframe: str = "15m"
    context: Dict[str, Any] = Field(default_factory=dict)


class AgentOutput(BaseModel):
    """Standardized output envelope returned by every trading agent."""
    agent_id: str
    agent_name: str
    trace_id: str
    symbol: Optional[str] = None
    status: AgentStatus = "OK"
    decision: TradeDecisionType = "HOLD"
    confidence: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    evidence: List[EvidenceItem] = Field(default_factory=list)
    score_breakdown: Optional[ScoreBreakdown] = None
    risk_decision: Optional[RiskDecision] = None
    data_freshness_sec: Optional[float] = None
    duration_ms: float = 0.0
    warnings: List[str] = Field(default_factory=list)
    payload: Dict[str, Any] = Field(default_factory=dict)
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
