"""
TDD Suite for Phase 4: 12-Agent Orchestrator & FastAPI v2 + Flask Parity APIs.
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


def test_12_agent_orchestrator_cycle_and_kill_switch():
    from agents.orchestrator_12 import TwelveAgentOrchestrator

    now = time.time()
    c1h = _candles(40, 2400.0, 4.0)
    c15m = _candles(45, 2500.0, 2.5)
    c5m = _candles(30, 2590.0, 1.0)
    quotes = {
        "NIFTY 50": {"symbol": "NIFTY 50", "lastPrice": 25850.0, "pChange": 0.7, "fetched_at": now},
        "BANK NIFTY": {"symbol": "BANK NIFTY", "lastPrice": 64200.0, "pChange": 0.8, "fetched_at": now},
        "TCS": {"symbol": "TCS", "lastPrice": c5m[-1]["c"] + 1.0, "pChange": 1.1, "fetched_at": now},
        "RELIANCE": {"symbol": "RELIANCE", "lastPrice": 1375.0, "pChange": 0.9, "fetched_at": now},
    }
    orch = TwelveAgentOrchestrator(
        quote_resolver=lambda s: quotes.get(s),
        chart_resolver=lambda sym, tf, rng="5d": c1h if tf == "1h" else (c5m if tf == "5m" else c15m),
        option_quote_resolver=lambda sym, strike=None, opt_type="CE": {
            "symbol": f"{sym} CE",
            "lastPrice": 42.0,
            "pcr": 1.25,
            "oi": 200000,
            "iv": 16.0,
            "fetched_at": now,
        },
        market_status_resolver=lambda: {"is_trading_hours": True, "market_status": "OPEN"},
    )

    res = orch.run_cycle(user_id="e2e_user", symbol="TCS", execute_paper=True)
    assert res["ok"] is True
    assert len(res["agents"]) == 12
    assert res["consensus"]["decision"] in ("BUY", "SELL", "NO_TRADE")
    assert res["risk"]["approved"] is True

    # Enable Kill Switch -> Risk must veto
    orch.risk_manager.set_kill_switch(active=True, scope="GLOBAL", reason="E2E kill test", updated_by="tester")
    vetoed = orch.run_cycle(user_id="e2e_user", symbol="TCS", execute_paper=True)
    assert vetoed["risk"]["approved"] is False
    assert vetoed["execution"]["decision"] == "VETOED"
    orch.risk_manager.set_kill_switch(active=False, scope="GLOBAL", reason="Resume", updated_by="tester")


def test_fastapi_v2_agents_and_risk_endpoints():
    from backend.app import app as fastapi_app
    from backend.routers.agents_v2 import (
        agents_executions,
        agents_overview,
        agents_performance,
        risk_status,
    )

    paths = set(fastapi_app.openapi().get("paths", {}).keys())
    for expected in (
        "/api/v2/agents/overview",
        "/api/v2/agents/run-cycle",
        "/api/v2/agents/consensus/{symbol}",
        "/api/v2/agents/executions",
        "/api/v2/agents/performance",
        "/api/v2/risk/status",
        "/api/v2/risk/kill-switch",
        "/api/v2/risk/events",
    ):
        assert expected in paths, f"Missing OpenAPI route: {expected}"

    over = agents_overview()
    assert over["ok"] is True
    assert len(over["agents"]) == 12

    r_status = risk_status()
    assert r_status["ok"] is True

    r_exec = agents_executions()
    assert r_exec["ok"] is True

    r_perf = agents_performance()
    assert r_perf["ok"] is True
