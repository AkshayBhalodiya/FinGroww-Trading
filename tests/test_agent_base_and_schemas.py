"""
TDD Suite for Phase 1: MongoDB Collections, Agent Pydantic Schemas, and BaseTradingAgent.
"""

import time
import pytest


def test_required_collections_registered():
    from backend.database import COLLECTION_NAMES, db_manager

    db_manager.init()
    required = {
        "users",
        "subscriptions",
        "agent_executions",
        "agent_outputs",
        "market_snapshots",
        "stock_scans",
        "trade_signals",
        "paper_orders",
        "paper_positions",
        "trading_journals",
        "risk_events",
        "agent_performance",
        "audit_logs",
    }
    missing = required - set(COLLECTION_NAMES)
    assert not missing, f"Missing required collections: {missing}"
    for name in required:
        col = db_manager.collection(name)
        assert col is not None


def test_agent_schemas_validation():
    from agents.schemas import AgentInput, AgentOutput, EvidenceItem, ScoreBreakdown

    ev = EvidenceItem(metric="EMA9>EMA21", value="2575 > 2560", source="15m_candles")
    sb = ScoreBreakdown(
        trend_1h=16,
        structure_15m=24,
        breakout_volume_fib=18,
        entry_5m=12,
        options_oi_pcr=8,
        total_score=78,
        missing_confirmations=[],
    )
    assert sb.total_score == 78

    inp = AgentInput(trace_id="tr-1", user_id="u-1", symbol="TCS", context={"timeframe": "15m"})
    out = AgentOutput(
        agent_id="technical_analyst",
        agent_name="Technical Analyst Agent",
        trace_id=inp.trace_id,
        symbol="TCS",
        status="OK",
        decision="BUY",
        confidence=78.0,
        evidence=[ev],
        score_breakdown=sb,
        data_freshness_sec=1.5,
        payload={"ema9": 2575.0},
    )
    assert out.status == "OK"
    assert out.confidence == 78.0
    assert len(out.evidence) == 1


def test_base_agent_tool_permission_and_stale_data_rejection():
    from agents.base_agent import BaseTradingAgent
    from agents.schemas import AgentInput, AgentOutput

    class DummyAgent(BaseTradingAgent):
        agent_id = "dummy_scout"
        agent_name = "Dummy Scout"
        allowed_tools = frozenset({"read_quote"})
        timeout_sec = 2.0

        def _execute(self, inp: AgentInput) -> AgentOutput:
            # Unauthorized tool must raise PermissionError
            with pytest.raises(PermissionError):
                self.use_tool("submit_order", lambda: None)

            # Valid tool works
            q = self.use_tool("read_quote", lambda: {"symbol": "TCS", "lastPrice": 2575.0, "fetched_at": time.time()})
            assert self.validate_quote(q, max_stale_sec=30.0) is True
            # Stale quote rejected
            stale_q = {"symbol": "TCS", "lastPrice": 2575.0, "fetched_at": time.time() - 120.0}
            assert self.validate_quote(stale_q, max_stale_sec=30.0) is False
            # Incomplete quote rejected
            assert self.validate_quote({"symbol": "TCS", "lastPrice": 0}, max_stale_sec=30.0) is False

            return self.build_output(
                inp=inp,
                status="OK",
                decision="HOLD",
                confidence=None,
                evidence=[],
                payload={"ok": True},
            )

    agent = DummyAgent()
    res = agent.run(AgentInput(trace_id="tr-perm-1", user_id="u-1", symbol="TCS"))
    assert res.status == "OK"
    assert res.payload["ok"] is True


def test_base_agent_timeout_handling():
    from agents.base_agent import BaseTradingAgent
    from agents.schemas import AgentInput, AgentOutput

    class SlowAgent(BaseTradingAgent):
        agent_id = "slow_agent"
        agent_name = "Slow Agent"
        allowed_tools = frozenset()
        timeout_sec = 0.15

        def _execute(self, inp: AgentInput) -> AgentOutput:
            time.sleep(0.5)
            return self.build_output(inp=inp, status="OK", decision="HOLD")

    agent = SlowAgent()
    res = agent.run(AgentInput(trace_id="tr-to-1", user_id="u-1", symbol="INFY"))
    assert res.status == "TIMEOUT"
    assert any("timed out" in w.lower() for w in res.warnings)
