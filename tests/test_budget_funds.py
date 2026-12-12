"""The Funds section on the Budget page (ticket #36).

Below the budget table, a read-only section shows what each Fund did in the
chosen month: start of month, Added (contributions and monthly contributions
minus withdrawals), Spent (net of refunds), and the end of the month ("Now"
for the current month), with progress toward its target. The tests move the
app's clock by hand so Fund activity lands in different months.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.actions import category_id, set_category
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row, rows
from tests.test_daily import Clock
from tests.test_fund_contributions import contribute, new_fund, withdraw
from tests.conftest import both_funds_layouts, use_funds_layout  # noqa: F401  (every test runs in both Funds layouts)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 10, 20, 9, 0))


@pytest.fixture
def client(db_path, fake_plaid, clock, funds_layout):
    """Synced history from October, Checking at $2,000, the clock on Oct 20."""
    fake_plaid.set_checking_balance("2000.00")
    fake_plaid.add("rent", date="2026-10-15", amount="1200", name="RENT")
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)
    use_funds_layout(app, funds_layout)
    with TestClient(app) as c:
        c.post("/sync")
        yield c


def funds_section(client, month: str) -> list[dict]:
    return [r for r in rows(client.get(f"/?month={month}").text) if r["id"].startswith("month-fund-")]


def section_row(client, month: str, name: str) -> dict:
    found = next(r for r in funds_section(client, month) if r["name"] == name)
    # The cards leave out a zero Added or Spent; the table shows a dash.
    return {"added": "\u2014", "spent": "\u2014", **found}


def overspend_ok(client, plaid_id: str, name: str):
    return client.post(f"/transactions/{plaid_id}/category", headers={"HX-Request": "true"},
                       data={"category_id": category_id(client, name), "overspend": "ok"})


def test_the_section_shows_start_added_spent_and_end_for_the_month(client, fake_plaid, clock):
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 11, 5, 10, 0)
    contribute(client, car, "150")
    withdraw(client, car, "50")
    fake_plaid.add("tires", date="2026-11-12", amount="300", name="TIRE SHOP")
    fake_plaid.add("refund", date="2026-11-20", amount="-40", name="TIRE SHOP REFUND")
    client.post("/sync")
    set_category(client, "tires", "Car")
    set_category(client, "refund", "Car")
    clock.now = datetime(2026, 12, 15, 9, 30)

    november = section_row(client, "2026-11", "Car")

    assert (november["start"], november["added"], november["spent"], november["end"]) == (
        "$400.00", "+$100.00", "−$260.00", "$240.00")
    assert november["target"] == "of $1,000.00"


def end_label(client, month: str) -> str:
    """The end column's header in the table; each card's label under its end amount."""
    page = client.get(f"/?month={month}").text
    section = row(page, "budget-funds")
    return section.get("end-label") or funds_section(client, month)[0]["end-label"]


def test_the_current_month_says_now_and_past_months_say_end_of_month(client, fake_plaid, clock):
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 12, 15, 9, 30)
    contribute(client, car, "200")

    assert end_label(client, "2026-12") == "Now"
    assert end_label(client, "2026-11") == "End of month"
    assert section_row(client, "2026-12", "Car")["end"] == "$600.00"
    assert section_row(client, "2026-11", "Car")["end"] == "$400.00"
    assert section_row(client, "2026-11", "Car")["added"] == "—"
    assert row(client.get("/").text, "budget-funds")["manage"] == "Manage funds"


def test_a_fund_overspent_that_month_is_marked_with_the_amount_from_available(client, fake_plaid, clock):
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 11, 5, 10, 0)
    contribute(client, car, "100")
    fake_plaid.add("repair", date="2026-11-10", amount="800", name="JOES AUTO REPAIR")
    client.post("/sync")
    overspend_ok(client, "repair", "Car")
    clock.now = datetime(2026, 12, 15, 9, 30)

    november = section_row(client, "2026-11", "Car")
    december = section_row(client, "2026-12", "Car")

    assert (november["start"], november["added"], november["spent"], november["end"]) == (
        "$400.00", "+$100.00", "−$800.00", "$0.00")
    assert november["badge"] == "overspent"
    assert november["overspent"] == "$300.00 more than the fund had came out of Available"
    assert "badge" not in december and "overspent" not in december


def test_past_months_show_fund_activity_but_no_checking_or_available(client, fake_plaid, clock):
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 12, 15, 9, 30)

    past = client.get("/?month=2026-11").text

    assert "balance" not in [r["id"] for r in rows(past)]
    assert not {"checking", "available", "in-funds"} & {f for r in rows(past) for f in r}
    assert section_row(client, "2026-11", "Car")["end"] == "$400.00"
    assert "balance" in [r["id"] for r in rows(client.get("/").text)]


def test_only_funds_that_existed_by_the_months_end_are_shown(client, fake_plaid, clock):
    new_fund(client, "Car", "1000")
    clock.now = datetime(2026, 12, 15, 9, 30)
    new_fund(client, "Trip", "500")

    assert [r["name"] for r in funds_section(client, "2026-11")] == ["Car"]
    assert [r["name"] for r in funds_section(client, "2026-12")] == ["Car", "Trip"]


def test_with_no_funds_there_is_no_funds_section(client):
    assert "budget-funds" not in [r["id"] for r in rows(client.get("/").text)]


# ---- archived Funds (#35 with #36) ----------------------------------------------------

def test_an_archived_fund_shows_in_the_month_it_was_archived(client, clock):
    from tests.test_fund_archive import archive
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 11, 5, 10, 0)
    archive(client, car)
    clock.now = datetime(2026, 12, 15, 9, 30)

    november = section_row(client, "2026-11", "Car")

    assert (november["start"], november["added"], november["spent"], november["end"]) == (
        "$400.00", "−$400.00", "—", "$0.00")
    assert "(archived)" in client.get("/?month=2026-11").text


def test_an_archived_fund_is_hidden_in_later_months_without_activity(client, clock):
    from tests.test_fund_archive import archive
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 11, 5, 10, 0)
    archive(client, car)
    clock.now = datetime(2026, 12, 15, 9, 30)

    assert funds_section(client, "2026-12") == []


def test_a_late_charge_in_an_archived_fund_is_not_fund_spending(client, fake_plaid, clock):
    """It came out of Available, not the Fund: the Fund had no activity that month."""
    from tests.test_fund_archive import archive
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    fake_plaid.add("late", date="2026-12-10", amount="90", name="TIRE SHOP")  # counts after the archive
    client.post("/sync")
    set_category(client, "late", "Car")
    clock.now = datetime(2026, 11, 5, 10, 0)
    archive(client, car)
    clock.now = datetime(2026, 12, 15, 9, 30)

    assert funds_section(client, "2026-12") == []


def test_a_month_before_the_archive_shows_the_fund_as_it_was(client, clock):
    """In November Car still held its money (with no activity), so it shows there, not marked archived."""
    from tests.test_fund_archive import archive
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 12, 15, 9, 30)
    archive(client, car)

    november = section_row(client, "2026-11", "Car")

    assert (november["start"], november["added"], november["spent"], november["end"]) == (
        "$400.00", "—", "—", "$400.00")
    assert "(archived)" not in client.get("/?month=2026-11").text


def test_a_lowered_target_counts_what_went_back_to_available_in_added(client, fake_plaid, clock):
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "400")
    clock.now = datetime(2026, 11, 5, 10, 0)
    contribute(client, car, "100")
    client.post(f"/funds/{car}/settings", data={"name": "Car", "target": "300", "monthly": ""})
    clock.now = datetime(2026, 12, 15, 9, 30)

    november = section_row(client, "2026-11", "Car")

    # $500 - $200 back to Available = $300: Start + Added - Spent = End.
    assert (november["start"], november["added"], november["spent"], november["end"]) == (
        "$400.00", "−$100.00", "—", "$300.00")
