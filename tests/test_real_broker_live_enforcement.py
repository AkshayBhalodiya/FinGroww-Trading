"""
Regression tests for Real Live Broker Trading enforcement:
1. get_state() reflects real broker funds in REAL mode.
2. execute_trade() & execute_manual_trade() enforce real broker available_cash (not virtual 1L).
3. Entry places protective SL-M order on real broker, and exit cancels SL-M + places exit order.
"""

import time
from unittest.mock import MagicMock, patch


def test_real_broker_balance_and_slm_lifecycle():
    from fingroww_paper_engine import PaperTradingSession

    mock_client = MagicMock()
    mock_client.is_connected = True
    mock_client.broker_name = "UPSTOX"
    mock_client.client_id = "54B3JD"
    mock_client.user_name = "real_tester"
    mock_client.get_funds.return_value = (
        True,
        {"available_cash": 100.0, "used_margin": 0.0, "total_balance": 100.0},
        "",
    )
    mock_client.place_order.side_effect = [
        (True, {"order_id": "ORD_ENTRY_1"}, ""),
        (True, {"order_id": "ORD_SL_1"}, ""),
        (True, {"order_id": "ORD_EXIT_1"}, ""),
    ]
    mock_client.cancel_order.return_value = (True, "Cancelled")

    sess = PaperTradingSession(user_name="real_tester")
    sess.reset(100000.0)
    sess.start()

    from brokers import broker_manager

    with patch.object(broker_manager, "get_trading_mode", return_value="REAL"), \
         patch.object(broker_manager, "get_client", return_value=mock_client):
        # 1. get_state() must show real ₹100.00, NOT virtual ₹1,00,000.00
        st = sess.get_state()
        assert st["trading_mode"] == "REAL"
        assert st["account"]["available_balance"] == 100.0
        assert st["account"]["initial_capital"] == 100.0

        # 2. Trade exceeding ₹100 real balance must be rejected even though virtual is ₹1L
        expensive_setup = {
            "symbol": "TCS",
            "name": "TCS",
            "instrument_type": "EQUITY",
            "side": "BUY",
            "entry_price": 2580.0,
            "stop_loss": 2500.0,
            "target_price": 2740.0,
            "risk_distance": 80.0,
            "reward_risk": 2.0,
            "status": "VALIDATED",
        }
        pos_fail, err_fail = sess.execute_trade(
            expensive_setup,
            quote_resolver=lambda s: {"source": "NSE", "symbol": s, "lastPrice": 2580.0, "fetched_at": time.time()},
            market_is_open=True,
        )
        assert pos_fail is None
        assert "real broker balance" in err_fail.lower()

        # 3. Affordable ₹50 stock -> places Market Entry + protective SL-M order on broker
        cheap_setup = {
            "symbol": "IDEA",
            "name": "Vodafone Idea",
            "instrument_type": "EQUITY",
            "side": "BUY",
            "entry_price": 10.0,
            "stop_loss": 9.0,
            "target_price": 12.0,
            "risk_distance": 1.0,
            "reward_risk": 2.0,
            "status": "VALIDATED",
        }
        pos_ok, msg_ok = sess.execute_trade(
            cheap_setup,
            quote_resolver=lambda s: {"source": "NSE", "symbol": s, "lastPrice": 10.0, "fetched_at": time.time()},
            market_is_open=True,
        )
        assert pos_ok is not None, msg_ok
        assert pos_ok["execution_mode"] == "REAL_BROKER"
        assert pos_ok["broker_order_id"] == "ORD_ENTRY_1"
        assert pos_ok["broker_sl_order_id"] == "ORD_SL_1"

        # 4. Closing position cancels SL-M and places exit order
        closed_ok, _ = sess.manual_close_position(pos_ok["trade_id"], force=True)
        assert closed_ok is True
        mock_client.cancel_order.assert_called_once_with("ORD_SL_1")
        assert mock_client.place_order.call_count == 3
