from datetime import date
import pytest

from backend.database import db_manager
from backend.services import site_config_service as sc

ACTOR = {"user_id": "USR-SC1", "role": "admin"}


@pytest.fixture(autouse=True)
def _clean():
    db_manager.collection("site_config").delete_many({"key": sc.DOC_KEY})
    yield
    db_manager.collection("site_config").delete_many({"key": sc.DOC_KEY})


def test_defaults_show_the_launch_offer_with_zero_prices():
    p = sc.public_config()
    assert p["offer_active"] and all(v == 0 for v in p["prices"].values())


def test_turning_offer_off_shows_real_prices_and_ending_date_expires_it():
    sc.update_config(ACTOR, {"launch_offer": {"enabled": False}})
    p = sc.public_config()
    assert not p["offer_active"] and p["prices"]["pro_monthly"] == 1499
    sc.update_config(ACTOR, {"launch_offer": {"enabled": True, "ends_on": "2026-01-31"}})
    assert not sc.public_config(date(2026, 3, 1))["offer_active"]      # past its end date
    assert sc.public_config(date(2026, 1, 31))["offer_active"]         # last day still counts


def test_price_validation_and_audit():
    sc.update_config(ACTOR, {"prices": {"pro_monthly": 999}, "launch_offer": {"enabled": False}})
    assert sc.public_config()["prices"]["pro_monthly"] == 999
    for bad in ({"prices": {"pro_monthly": -5}}, {"prices": {"pro_monthly": "abc"}}, {"prices": {"nope": 1}}, {}, {"launch_offer": {"ends_on": "31/03/2027"}}):
        with pytest.raises(sc.SiteConfigError):
            sc.update_config(ACTOR, bad)
    from backend.services import admin_service
    assert admin_service.list_audit_logs(action_filter="ADMIN_SITE_CONFIG_UPDATE")


def test_banner_rules_and_safe_links():
    with pytest.raises(sc.SiteConfigError):
        sc.update_config(ACTOR, {"banner": {"enabled": True, "text": ""}})
    with pytest.raises(sc.SiteConfigError):
        sc.update_config(ACTOR, {"banner": {"enabled": True, "text": "Hi", "link": "javascript:alert(1)"}})
    sc.update_config(ACTOR, {"banner": {"enabled": True, "text": "Market holiday on Monday", "link": "/pricing.html"}})
    b = sc.public_config()["banner"]
    assert b["enabled"] and b["link"] == "/pricing.html"
    sc.update_config(ACTOR, {"banner": {"enabled": False}})
    assert sc.public_config()["banner"] == {"enabled": False}
