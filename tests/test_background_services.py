"""Background threads must start in the serving process, not at import (lost on fork)."""
from unittest.mock import patch

import fingroww_market_server as srv


def test_services_start_once_per_process():
    with patch.object(srv, "_services_pid", None), patch.object(srv.threading, "Thread") as thread:
        srv.ensure_background_services()
        first = thread.call_count
        srv.ensure_background_services()
        assert first >= 2 and thread.call_count == first
        with patch.object(srv.os, "getpid", return_value=-1):  # a forked worker
            srv.ensure_background_services()
        assert thread.call_count == 2 * first


def test_any_request_starts_services():
    with patch.object(srv, "ensure_background_services") as ensure:
        srv.app.test_client().get("/api/health")
    ensure.assert_called()
