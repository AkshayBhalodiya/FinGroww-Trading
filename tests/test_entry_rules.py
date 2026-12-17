"""Volume filter uses completed candles only."""
import fingroww_paper_engine as pe


def _bars(volumes, start=1_000_000):
    return [{"t": (start + i * 900) * 1000, "v": v} for i, v in enumerate(volumes)]


def test_ratio_uses_last_completed_candle():
    bars = _bars([100] * 20 + [200, 1])  # final bar is still forming
    now = bars[-1]["t"] / 1000 + 60
    assert pe._completed_volume_ratio(bars, now=now) == 2.0


def test_ratio_includes_final_candle_once_closed():
    bars = _bars([100] * 20 + [150])
    assert pe._completed_volume_ratio(bars, now=bars[-1]["t"] / 1000 + 900) == 1.5


def test_no_volume_feed_is_not_filtered():
    bars = _bars([0] * 22)
    assert pe._completed_volume_ratio(bars, now=bars[-1]["t"] / 1000 + 900) is None


def test_daily_drawdown_locks_at_15_percent_not_5():
    session = pe.PaperTradingSession("DrawdownLimitProbe")
    session.roll_trading_day_if_needed()
    session.peak_equity, session.account_equity = 100000.0, 90000.0
    assert session.can_open_new_trade(is_manual=True)[0]
    session.account_equity = 84000.0
    allowed, reason = session.can_open_new_trade(is_manual=True)
    assert not allowed and "15.0%" in reason
