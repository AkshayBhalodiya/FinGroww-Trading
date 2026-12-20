import math
import fingroww_paper_engine  # noqa: F401  (import order avoids a circular import)
from paper_engine import engine as eng


def _t(i, pnl, regime="Uptrend"):
    return {"date": f"2024-01-{(i % 28) + 1:02d}", "net_pnl": pnl, "is_win": pnl > 0, "regime": regime}


def test_too_few_trades_is_reported_not_faked():
    r = eng.walk_forward_report([_t(i, 10) for i in range(5)])
    assert r["available"] is False and "20" in r["reason"]


def test_edge_that_decays_is_called_out():
    trades = [_t(i, 100) for i in range(30)] + [_t(i, -80) for i in range(20)]
    r = eng.walk_forward_report(trades)
    assert r["available"] and r["folds"] == 5
    assert r["in_sample"]["trades"] == 30 and r["out_of_sample"]["trades"] == 20
    assert "did not hold" in r["verdict"]
    assert r["profitable_windows"] == 3


def test_stable_edge_held_up():
    trades = [_t(i, 100 if i % 4 else -60) for i in range(50)]
    r = eng.walk_forward_report(trades)
    assert "held up" in r["verdict"]


def test_regime_report_groups_by_tag():
    rows = eng.regime_report([_t(1, 5, "Uptrend"), _t(2, -5, "Downtrend"), _t(3, 5, "Uptrend")])
    assert [x["regime"] for x in rows] == ["Uptrend", "Downtrend"]
    assert rows[0]["trades"] == 2 and rows[0]["win_rate"] == 100.0


def test_backtest_result_carries_walk_forward_and_benchmark():
    rows = []
    p = 1000.0
    for i in range(400):
        p *= 1 + 0.01 * math.sin(i / 7) + 0.0004
        rows.append({"t": 1600000000000 + i * 86400000, "o": p * 0.999, "h": p * 1.012, "l": p * 0.988, "c": p, "v": 1})
    res = eng.PaperTradingEngine.run_backtest(symbol="TEST", candles=rows, years=2)
    assert "walk_forward" in res and "regime_breakdown" in res
    assert res["buy_hold_return_pct"] == round((rows[-1]["c"] / rows[0]["c"] - 1) * 100, 2)
    assert all(t["regime"] in ("Uptrend", "Sideways", "Downtrend") for t in res["trades_sample"])


def test_year_regime_label_comes_from_data():
    assert eng._dominant_regime([_t(1, 1, "Uptrend"), _t(2, 1, "Uptrend"), _t(3, 1, "Sideways")]) == "Mostly uptrend entries (67%)"
    assert eng._dominant_regime([]) == "n/a"
