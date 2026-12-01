"""
Regression test for concurrent multi-tab / parallel-fetch refresh token rotation.
Ensures a second refresh within the 15s grace window does NOT revoke the session.
"""

import uuid


def test_concurrent_refresh_grace_window():
    from backend.database import db_manager
    from backend.services import auth_service

    db_manager.init()
    email = f"race_{uuid.uuid4().hex[:8]}@example.com"
    pw = "StrongPass!123"
    reg = auth_service.register_user(email=email, password=pw, full_name="Race Tester")
    rt1 = reg["refresh_token"]

    # First refresh succeeds and rotates token
    r1 = auth_service.refresh_tokens(rt1)
    assert r1["ok"] is True
    assert r1["refresh_token"] != rt1

    # Second concurrent request using rt1 within 15s grace window must NOT revoke session
    r2 = auth_service.refresh_tokens(rt1)
    assert r2["ok"] is True
    assert r2["access_token"]
