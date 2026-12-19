"""Runs the Node unit tests for js/options-analytics.js (RSI reference value, state replay, backtest sanity)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_options_analytics_js():
    proc = subprocess.run(["node", str(ROOT / "options_analytics.test.js")], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ALL OK" in proc.stdout
