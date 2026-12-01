"""
Regression test: _is_fresh_nse_quote accepts 'NSE' and 'NSE Official Live',
and rejects synthetic fallback sources.
"""

import time


def test_is_fresh_nse_quote_accepts_live_option_source():
    from fingroww_paper_engine import _is_fresh_nse_quote

    now = time.time()
    assert _is_fresh_nse_quote({
        "source": "NSE Official Live",
        "lastPrice": 266.75,
        "fetched_at": now,
    }) is True
    assert _is_fresh_nse_quote({
        "source": "NSE",
        "lastPrice": 2575.0,
        "fetched_at": now,
    }) is True
    assert _is_fresh_nse_quote({
        "source": "FinGroww Option Intelligence",
        "lastPrice": 250.0,
        "fetched_at": now,
    }) is False
