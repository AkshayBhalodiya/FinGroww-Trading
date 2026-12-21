import fingroww_paper_engine  # noqa: F401  (loads the engine package in the right order)
from fingroww_skills_engine import IndianBrokerExecutor
from paper_engine.session import _tick05


def test_tick_rounds_to_five_paise_without_float_noise():
    assert _tick05(69.92) == 69.9
    assert _tick05(76.72000000000116) == 76.7
    assert _tick05(100.03) == 100.05
    assert str(_tick05(23367.73)) == "23367.75"


def test_broker_ticket_prices_are_clean_and_index_is_flagged():
    t = IndianBrokerExecutor.generate_ticket({"symbol": "NIFTY 50", "quantity": 65, "limit_price": 25569.8123,
                                              "stop_loss_trigger": 25490.0, "target_trigger": 25700.31})
    angel = t["broker_formats"]["angel_smartapi"]
    assert angel["price"] == "25569.80" and angel["tradingsymbol"] == "NIFTY50" and angel["symboltoken"] == ""
    assert "cash market" in t["broker_formats"]["zerodha_kite"]["_note"]
    stock = IndianBrokerExecutor.generate_ticket({"symbol": "ITC", "quantity": 10, "limit_price": 420.0,
                                                  "stop_loss_trigger": 410.0, "target_trigger": 440.0})
    assert stock["broker_formats"]["angel_smartapi"]["tradingsymbol"] == "ITC-EQ"


def test_option_chain_flags_prices_that_break_strike_order():
    from routes.market_routes import _flag_impossible_prices
    chain = [{"strikePrice": 22900, "CE": {"ltp": 2695}}, {"strikePrice": 22950, "CE": {"ltp": 2794}},
             {"strikePrice": 23000, "CE": {"ltp": 2571.2}}, {"strikePrice": 23050, "CE": {"ltp": 2694.33}}]
    flags = [r["CE"].get("ltpSuspect", False) for r in _flag_impossible_prices(chain)]
    assert flags == [False, True, False, True]


def test_scanner_uses_live_quotes_only_and_never_invents_a_price():
    from fingroww_skills_engine import IndianMarketScanner as S
    quotes = {
        "SBIN": {"lastPrice": 1088.0, "pChange": 2.1, "dayHigh": 1089.0, "dayLow": 1060.0, "source": "NSE"},
        "ITC": {"lastPrice": 420.0, "pChange": 0.1, "dayHigh": 430.0, "dayLow": 415.0},        # nothing stands out
        "TCS": {"lastPrice": 4000.0, "synthetic": True, "pChange": 5.0},                          # stored reference price
    }
    res = S.scan(custom_quotes=quotes)
    syms = [r["symbol"] for r in res["results"]]
    assert syms == ["SBIN"] and res["results"][0]["price"] == 1088.0 and res["results"][0]["setup"] == "day_high"
    assert "TCS" in res["symbols_without_live_quote"] and "NIFTY 50" in res["symbols_without_live_quote"]


def test_unconnected_feeds_say_so_instead_of_inventing_data():
    from fingroww_skills_engine import IndianEarningsAnalyst, IndianInstitutionalTracker, IndianMarketNews
    assert IndianMarketNews.get_news("RELIANCE")["items"] == []
    assert IndianEarningsAnalyst.get_fundamentals("RELIANCE")["metrics"] is None
    inst = IndianInstitutionalTracker.get_institutional_flow()
    assert inst["available"] is False and inst["bulk_block_deals"] == []
