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
