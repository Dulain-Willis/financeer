"""Short on the 1st (ticket #33).

When Available can't cover every Monthly fund contribution due on the 1st,
none happen and a banner waits until the owner decides: skip the month, or
set each Fund's amount (no more than Available in total, none past a target).
The app never retries on its own.
"""
import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.html import rows
from tests.test_fund_contributions import HX, cards, contribute, new_fund, toast
from tests.test_fund_notices import PAGES, banners
from tests.test_monthly_fund_contributions import balance, clock, daily_app, synced  # noqa: F401 (fixtures)


@pytest.fixture
def short_app(daily_app, fake_plaid):
    fake_plaid.set_checking_balance("200.00")
    return daily_app


def short_in_december(client, fake_plaid, clock):
    """Car ($100 a month), Christmas ($50) and Vacation ($150): $300 due on
    December 1st, with only $200 Available."""
    synced(fake_plaid, 1)
    cars = new_fund(client, "Car", "1000", monthly="100")
    christmas = new_fund(client, "Christmas", "500", monthly="50")
    vacation = new_fund(client, "Vacation", "2000", monthly="150")
    clock.now = datetime(2026, 12, 1, 0, 5)
    synced(fake_plaid, 2)
    return cars, christmas, vacation


def dialog(client, month: str = "2026-12") -> dict:
    """The Decide dialog's rows: the dialog itself ("short-dialog") and one per Fund ("split-<id>")."""
    response = client.get(f"/notices/short/{month}", headers=HX)
    assert response.status_code == 200
    return {r["id"]: r for r in rows(response.text)}


def decide(client, month: str, answer: str, amounts: dict[int, str] | None = None):
    """The dialog's Skip this month / Set these aside."""
    data = {"answer": answer} | {f"amount-{fund_id}": typed for fund_id, typed in (amounts or {}).items()}
    return client.post(f"/notices/short/{month}", data=data, headers=HX)


def reload_toast(response) -> dict:
    """A decision changes the page's numbers: the page reloads, then shows the toast."""
    return json.loads(response.headers["HX-Trigger"])["reloadWithToast"]


def test_short_on_the_1st_sets_nothing_aside_and_shows_the_banner(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        short_in_december(client, fake_plaid, clock)

        assert [balance(client, name) for name in ("Car", "Christmas", "Vacation")] == ["$0.00"] * 3
        assert cards(client)["available"] == "$200.00"
        for page in PAGES:
            [banner] = banners(client, page)
            assert banner["title"] == "December's monthly fund contributions didn't go through."
            assert banner["detail"] == "$300.00 was due but only $200.00 is Available, so nothing was set aside."
            assert banner["decide"] == "Decide"


def test_skip_removes_the_banner_and_sets_nothing_aside(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        short_in_december(client, fake_plaid, clock)

        response = decide(client, "2026-12", "skip")

        assert response.status_code == 200
        assert reload_toast(response)["message"] == "Skipped December's fund contributions."
        for page in PAGES:
            assert banners(client, page) == []
        assert [balance(client, name) for name in ("Car", "Christmas", "Vacation")] == ["$0.00"] * 3
        assert cards(client)["available"] == "$200.00"
        assert decide(client, "2026-12", "skip").status_code == 422  # already decided: nothing to skip


def test_decide_shows_each_fund_prefilled_with_its_monthly_amount(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        car, christmas, vacation = short_in_december(client, fake_plaid, clock)

        shown = dialog(client)

        assert shown["short-dialog"]["title"] == "December’s fund contributions"
        assert shown["short-dialog"]["intro"].startswith("Only $200.00 is Available.")
        assert [(shown[f"split-{f}"]["name"], shown[f"split-{f}"]["usual"], shown[f"split-{f}"]["amount"])
                for f in (car, christmas, vacation)] == [
            ("Car", "usually +$100.00", "100.00"),
            ("Christmas", "usually +$50.00", "50.00"),
            ("Vacation", "usually +$150.00", "150.00")]


def test_a_split_within_available_sets_those_amounts_aside(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        car, christmas, vacation = short_in_december(client, fake_plaid, clock)

        response = decide(client, "2026-12", "split", {car: "100", christmas: "", vacation: "100.00"})

        assert response.status_code == 200
        assert reload_toast(response)["message"] == "Set aside $200.00 in funds for December."
        assert [balance(client, name) for name in ("Car", "Christmas", "Vacation")] == [
            "$100.00", "$0.00", "$100.00"]
        assert cards(client)["available"] == "$0.00"
        assert banners(client) == []


def test_a_split_above_available_cant_be_saved(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        car, christmas, vacation = short_in_december(client, fake_plaid, clock)

        response = decide(client, "2026-12", "split", {car: "100", christmas: "50", vacation: "60"})

        assert response.status_code == 422
        shown = {r["id"]: r for r in rows(response.text)}
        assert shown["short-dialog"]["error"] == "That's $210.00, but only $200.00 is Available: lower some amounts."
        assert shown[f"split-{vacation}"]["amount"] == "60"  # what the owner typed stays
        assert [balance(client, name) for name in ("Car", "Christmas", "Vacation")] == ["$0.00"] * 3
        assert len(banners(client)) == 1


def test_no_fund_may_pass_its_target(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        car, christmas, vacation = short_in_december(client, fake_plaid, clock)
        contribute(client, christmas, "120")  # Christmas: $380 of room left to its $500 target
        fake_plaid.set_checking_balance("600.00")
        client.post("/sync")

        response = decide(client, "2026-12", "split", {christmas: "400"})

        assert response.status_code == 422
        assert {r["id"]: r for r in rows(response.text)}["short-dialog"]["error"] == (
            "Christmas has room for only $380.00 before its target.")
        assert balance(client, "Christmas") == "$120.00"


def test_money_arriving_later_does_not_trigger_a_retry(short_app, fake_plaid, clock):
    with TestClient(short_app) as client:
        short_in_december(client, fake_plaid, clock)

        fake_plaid.set_checking_balance("5000.00")  # a paycheck
        for checks, day in enumerate((2, 3, 15), start=3):
            clock.now = datetime(2026, 12, day, 0, 5)
            synced(fake_plaid, checks)

        assert [balance(client, name) for name in ("Car", "Christmas", "Vacation")] == ["$0.00"] * 3
        [banner] = banners(client)
        assert banner["detail"] == "$300.00 was due but only $200.00 is Available, so nothing was set aside."


def test_a_target_changed_after_the_1st_is_the_one_the_split_checks(short_app, fake_plaid, clock):
    """Targets come from the Fund's history (#29): a target lowered after the 1st caps the split."""
    with TestClient(short_app) as client:
        car, christmas, vacation = short_in_december(client, fake_plaid, clock)
        client.post(f"/funds/{christmas}/settings", data={"name": "Christmas", "target": "30", "monthly": "50"})

        response = decide(client, "2026-12", "split", {christmas: "40"})

        assert response.status_code == 422
        assert {r["id"]: r for r in rows(response.text)}["short-dialog"]["error"] == (
            "Christmas has room for only $30.00 before its target.")
        assert balance(client, "Christmas") == "$0.00"

        client.post(f"/funds/{christmas}/settings", data={"name": "Christmas", "target": "900", "monthly": "50"})
        response = decide(client, "2026-12", "split", {christmas: "200"})

        assert reload_toast(response)["message"] == "Set aside $200.00 in funds for December."
        assert balance(client, "Christmas") == "$200.00"
