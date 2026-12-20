from backend.services import journal_service as js
from backend.schemas import JournalEntryCreateRequest


def test_schema_accepts_plan_fields_and_rejects_bad_values():
    m = JournalEntryCreateRequest(symbol="tcs", thesis="pullback", planned_stop=3400, planned_risk_inr=1000, exit_reason="stop")
    assert m.exit_reason == "stop" and m.planned_risk_inr == 1000
    for bad in ({"planned_stop": -1}, {"exit_reason": "whatever"}, {"thesis": "x" * 601}):
        try:
            JournalEntryCreateRequest(symbol="tcs", **bad)
            assert False, bad
        except Exception:
            pass


def test_r_multiple_and_overrun_feedback():
    e = {"net_pnl": -2000, "planned_risk_inr": 1000, "thesis": "why", "mood": "calm", "rules_followed": True}
    fb = js._generate_entry_feedback(e)
    assert e["r_multiple"] == -2.0
    assert "planned risk" in fb


def test_missing_thesis_is_nudged_and_clean_trade_is_not():
    assert "No thesis" in js._generate_entry_feedback({"net_pnl": 500, "mood": "calm"})
    fb = js._generate_entry_feedback({"net_pnl": 500, "thesis": "ok", "mood": "calm", "planned_risk_inr": 1000})
    assert "No thesis" not in fb and "Clean" in fb


def test_create_entry_stores_plan_fields():
    res = js.create_journal_entry("u-test-thesis", {"symbol": "tcs", "net_pnl": 300, "thesis": " breakout ", "planned_stop": 3400.0, "planned_risk_inr": 1500.0, "exit_reason": "target"})
    e = res["entry"]
    try:
        assert e["thesis"] == "breakout" and e["planned_stop"] == 3400.0 and e["exit_reason"] == "target" and e["r_multiple"] == 0.2
    finally:
        js.delete_journal_entry("u-test-thesis", e["journal_id"])
