"""
TDD Integration Test: Wiring 100-Point MTF Scoring & Risk Manager Kill Switch
into PaperTradingEngine & PaperTradingSession.
"""

import time


def test_kill_switch_vetoes_auto_trade_in_paper_session():
    from agents.decision_execution_agents import RiskManagerAgent
    from fingroww_paper_engine import PaperTradingSession

    sess = PaperTradingSession(user_name="ks_auto_tester")
    sess.reset(100000.0)
    sess.start()

    setup = {
        "symbol": "TCS",
        "name": "TCS",
        "instrument_type": "EQUITY",
        "side": "BUY",
        "entry_price": 2580.0,
        "stop_loss": 2540.0,
        "target_price": 2660.0,
        "risk_distance": 40.0,
        "reward_risk": 2.0,
        "status": "VALIDATED",
    }

    RiskManagerAgent.set_kill_switch(active=True, scope="GLOBAL", reason="Integration test halt", updated_by="tester")
    try:
        pos, err = sess.execute_trade(
            setup,
            quote_resolver=lambda s: {"source": "NSE", "symbol": s, "lastPrice": 2580.0, "fetched_at": time.time()},
            market_is_open=True,
            is_manual=False,
        )
        assert pos is None
        assert "kill switch" in err.lower()
    finally:
        RiskManagerAgent.set_kill_switch(active=False, scope="GLOBAL", reason="Resume", updated_by="tester")
