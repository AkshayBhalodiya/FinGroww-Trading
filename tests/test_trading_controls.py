import fingroww_paper_engine  # noqa: F401  (loads the engine package in the right order)
from datetime import date

import pytest

from backend.database import db_manager
from backend.services import trading_control_service as tcs

SUPER = {"user_id": "USR-SUP-TC", "role": "super_admin", "email": "s@example.com"}
ADMIN = {"user_id": "USR-ADM-TC", "role": "admin", "email": "a@example.com"}


@pytest.fixture(autouse=True)
def _clean():
    for name in ("ai_global_limits", "admin_approvals", "market_holidays", "leaderboard_hidden"):
        db_manager.collection(name).delete_many({})
    tcs.get_ai_limits(fresh=True)
    tcs._holiday_cache["at"] = 0.0
    yield
    for name in ("ai_global_limits", "admin_approvals", "market_holidays", "leaderboard_hidden"):
        db_manager.collection(name).delete_many({})
    tcs.get_ai_limits(fresh=True)
    tcs._holiday_cache["at"] = 0.0


def test_admin_limit_change_waits_for_super_admin():
    res = tcs.update_ai_limits(ADMIN, {"min_score": 80})
    assert res["applied"] is False and tcs.get_ai_limits(fresh=True)["min_score"] == 75
    apr = res["approval"]["approval_id"]
    with pytest.raises(tcs.ControlError) as e:
        tcs.review_approval(ADMIN, apr, True)
    assert e.value.status_code == 403
    tcs.review_approval(SUPER, apr, True)
    assert tcs.get_ai_limits(fresh=True)["min_score"] == 80
    with pytest.raises(tcs.ControlError):
        tcs.review_approval(SUPER, apr, True)  # already reviewed


def test_super_admin_applies_at_once_and_values_are_range_checked():
    assert tcs.update_ai_limits(SUPER, {"max_positions": 3})["applied"] is True
    assert tcs.get_ai_limits(fresh=True)["max_positions"] == 3
    with pytest.raises(tcs.ControlError):
        tcs.update_ai_limits(SUPER, {"min_score": 10})
    with pytest.raises(tcs.ControlError):
        tcs.update_ai_limits(SUPER, {"max_exposure_pct": 500})


def test_kill_switch_blocks_automatic_entries_only():
    import fingroww_paper_engine as pe
    sess = pe.PaperTradingSession("KillSwitchProbe")
    sess.roll_trading_day_if_needed()
    with pytest.raises(tcs.ControlError):
        tcs.set_kill_switch(ADMIN, True, "")  # a reason is required
    tcs.set_kill_switch(ADMIN, True, "bad market data")
    allowed, reason = sess.can_open_new_trade(is_manual=False)
    assert not allowed and "KILL_SWITCH_ACTIVE" in reason
    assert "KILL_SWITCH" not in (sess.can_open_new_trade(is_manual=True)[1] or "")
    tcs.set_kill_switch(ADMIN, False, "")
    assert "KILL_SWITCH" not in (sess.can_open_new_trade(is_manual=False)[1] or "")


def test_holiday_marks_market_closed():
    tcs.add_holiday(SUPER, "2031-01-26", "Republic Day")
    assert tcs.is_market_holiday(date(2031, 1, 26)) and not tcs.is_market_holiday(date(2031, 1, 27))
    with pytest.raises(tcs.ControlError):
        tcs.add_holiday(SUPER, "2031-01-26")
    with pytest.raises(tcs.ControlError):
        tcs.add_holiday(SUPER, "not-a-date")
    tcs.delete_holiday(SUPER, "2031-01-26")
    assert not tcs.is_market_holiday(date(2031, 1, 26))


def test_hidden_profile_leaves_the_leaderboard():
    from fingroww_market_server import paper_manager
    name = "HideMeTrader"
    paper_manager.get_session(name)
    assert any(r["user_name"] == name for r in paper_manager.get_leaderboard())
    tcs.hide_from_leaderboard(SUPER, name, "bug trades")
    assert not any(r["user_name"] == name for r in paper_manager.get_leaderboard())
    with pytest.raises(tcs.ControlError):
        tcs.hide_from_leaderboard(SUPER, name, "")
    tcs.unhide_from_leaderboard(SUPER, name)
    assert any(r["user_name"] == name for r in paper_manager.get_leaderboard())
