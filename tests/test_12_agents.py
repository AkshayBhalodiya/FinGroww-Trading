"""
TDD Suite for Phase 3: All 12 Specialized Agents + Risk Manager Final Veto & Kill Switch.
"""

import time


def _candles(n=45, start=2500.0, step=3.0):
    now = int(time.time() * 1000)
    rows = []
    p = start
    for i in range(n):
        rows.append({
            "o": round(p, 2),
            "h": round(p + abs(step) + 1.0, 2),
            "l": round(p - 0.5, 2),
            "c": round(p + step, 2),
            "v": 15000.0 if i == n - 1 else 10000.0,
            "t": now - (n - i) * 60000,
        })
        p += step
    return rows


def test_market_sector_news_scanner_agents():
    from agents.market_intelligence_agents import (
        MarketMasterAgent,
        NewsEventAgent,
        SectorIntelligenceAgent,
        StockScannerAgent,
    )
    from agents.schemas import AgentInput

    now = time.time()
    quotes = {
        "NIFTY 50": {"symbol": "NIFTY 50", "lastPrice": 25850.0, "pChange": 0.65, "fetched_at": now},
        "BANK NIFTY": {"symbol": "BANK NIFTY", "lastPrice": 64200.0, "pChange": 0.85, "fetched_at": now},
        "TCS": {"symbol": "TCS", "lastPrice": 2580.0, "pChange": 1.1, "fetched_at": now},
        "RELIANCE": {"symbol": "RELIANCE", "lastPrice": 1375.0, "pChange": 0.9, "fetched_at": now},
    }
    q_res = lambda s: quotes.get(s)
    m_res = lambda: {"is_trading_hours": True, "market_status": "OPEN"}

    mm = MarketMasterAgent(quote_resolver=q_res, market_status_resolver=m_res)
    mm_out = mm.run(AgentInput(trace_id="t1", symbol="NIFTY 50"))
    assert mm_out.status == "OK"
    assert mm_out.payload["regime"] in ("BULLISH", "BEARISH", "SIDEWAYS")

    si = SectorIntelligenceAgent(quote_resolver=q_res)
    si_out = si.run(AgentInput(trace_id="t1", symbol="TCS"))
    assert si_out.status == "OK"

    ne = NewsEventAgent()
    ne_out = ne.run(AgentInput(trace_id="t1", symbol="TCS"))
    # No news feed is connected, so the agent must say so rather than vote on invented headlines.
    assert ne_out.status == "DEGRADED" and ne_out.decision == "HOLD"

    ss = StockScannerAgent(quote_resolver=q_res, universe=["TCS", "RELIANCE"])
    ss_out = ss.run(AgentInput(trace_id="t1"))
    assert ss_out.status == "OK"
    assert len(ss_out.payload["candidates"]) >= 1


def test_technical_options_breakout_agents():
    from agents.analysis_agents import (
        BreakoutMomentumAgent,
        OptionsIntelligenceAgent,
        TechnicalAnalystAgent,
    )
    from agents.schemas import AgentInput

    now = time.time()
    c1h = _candles(40, 2400.0, 4.0)
    c15m = _candles(45, 2500.0, 2.5)
    c5m = _candles(30, 2590.0, 1.0)
    live_q = {"symbol": "TCS", "lastPrice": c5m[-1]["c"] + 1.0, "pChange": 1.2, "fetched_at": now}
    opt_q = {"symbol": "TCS 2600 CE", "lastPrice": 45.0, "oi": 150000, "pcr": 1.25, "iv": 18.5, "fetched_at": now}

    chart_res = lambda sym, tf, rng="5d": c1h if tf == "1h" else (c5m if tf == "5m" else c15m)
    q_res = lambda sym: live_q
    o_res = lambda sym, strike=None, opt_type="CE": opt_q

    ta = TechnicalAnalystAgent(quote_resolver=q_res, chart_resolver=chart_res)
    ta_out = ta.run(AgentInput(trace_id="t2", symbol="TCS"))
    assert ta_out.status == "OK"
    assert ta_out.score_breakdown is not None
    assert ta_out.score_breakdown.total_score > 0

    oi = OptionsIntelligenceAgent(option_quote_resolver=o_res)
    oi_out = oi.run(AgentInput(trace_id="t2", symbol="TCS", context={"strike": 2600, "option_type": "CE"}))
    assert oi_out.status == "OK"
    assert oi_out.payload["pcr"] == 1.25

    bm = BreakoutMomentumAgent(quote_resolver=q_res, chart_resolver=chart_res)
    bm_out = bm.run(AgentInput(trace_id="t2", symbol="TCS"))
    assert bm_out.status == "OK"


def test_risk_veto_kill_switch_and_decision_execution_agents():
    from agents.decision_execution_agents import (
        PaperExecutionAgent,
        PerformanceAnalystAgent,
        RiskManagerAgent,
        TradeDecisionAgent,
        UserIntelligenceAgent,
    )
    from agents.schemas import AgentInput

    # 1. User Intelligence
    ui = UserIntelligenceAgent()
    ui_out = ui.run(AgentInput(trace_id="t3", user_id="trader_1", symbol="TCS"))
    assert ui_out.status == "OK"

    # 2. Trade Decision
    td = TradeDecisionAgent()
    td_out = td.run(
        AgentInput(
            trace_id="t3",
            user_id="trader_1",
            symbol="TCS",
            context={
                "live_price": 2580.0,
                "score_breakdown": {
                    "trend_1h": 18,
                    "structure_15m": 25,
                    "breakout_volume_fib": 20,
                    "entry_5m": 12,
                    "options_oi_pcr": 8,
                    "total_score": 83,
                    "missing_confirmations": [],
                },
                "direction": "BUY",
                "data_freshness_sec": 2.0,
            },
        )
    )
    assert td_out.decision == "BUY"
    assert td_out.confidence == 83.0

    # 3. Risk Manager Approval & Veto on Kill Switch / Daily Loss
    rm = RiskManagerAgent()
    ok_risk = rm.run(
        AgentInput(
            trace_id="t3",
            user_id="trader_1",
            symbol="TCS",
            context={
                "decision": "BUY",
                "entry_price": 2580.0,
                "stop_loss": 2550.0,
                "capital": 100000.0,
                "daily_pnl": 0.0,
                "daily_loss_limit_inr": 5000.0,
                "open_positions_count": 0,
                "max_open_positions": 5,
                "data_freshness_sec": 2.0,
            },
        )
    )
    assert ok_risk.risk_decision is not None
    assert ok_risk.risk_decision.approved is True
    assert ok_risk.risk_decision.recommended_qty > 0

    # Activate kill switch -> must VETO
    rm.set_kill_switch(active=True, scope="GLOBAL", reason="Emergency test halt", updated_by="admin")
    veto_risk = rm.run(
        AgentInput(
            trace_id="t3",
            user_id="trader_1",
            symbol="TCS",
            context={"decision": "BUY", "entry_price": 2580.0, "stop_loss": 2550.0, "data_freshness_sec": 2.0},
        )
    )
    assert veto_risk.risk_decision.approved is False
    assert veto_risk.decision == "VETOED"
    rm.set_kill_switch(active=False, scope="GLOBAL", reason="Resume", updated_by="admin")

    # 4. Paper Execution Agent refuses vetoed trades
    pe = PaperExecutionAgent()
    refused = pe.run(
        AgentInput(
            trace_id="t3",
            user_id="trader_1",
            symbol="TCS",
            context={"risk_approved": False, "veto_reason": "Kill switch active"},
        )
    )
    assert refused.decision == "VETOED"

    # 5. Performance Analyst
    pa = PerformanceAnalystAgent()
    pa_out = pa.run(AgentInput(trace_id="t3", user_id="trader_1"))
    assert pa_out.status == "OK"
