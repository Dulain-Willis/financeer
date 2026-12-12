"""Fund history (ticket #34): each Fund's menu has History, a read-only list of
its last six months, newest first, with a line under each overspend saying how
much came out of Available.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row, rows
from tests.test_daily import CHECK_EVERY, Clock, wait_until
from tests.test_fund_contributions import checking, contribute, new_fund, withdraw
from tests.test_fund_overspend import categorize
from tests.conftest import both_funds_layouts, use_funds_layout  # noqa: F401  (every test runs in both Funds layouts)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 9, 20, 9, 0))


@pytest.fixture
def client(db_path, fake_plaid, clock, funds_layout):
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)
    use_funds_layout(app, funds_layout)
    with TestClient(app) as c:
        yield c


def history(client, fund: int) -> list[dict]:
    """The History dialog's lines, top to bottom, without their row ids."""
    response = client.get(f"/funds/{fund}/history")
    assert response.status_code == 200
    return [{k: v for k, v in r.items() if k != "id"} for r in rows(response.text) if r["id"].startswith("line-")]


def test_history_lists_contributions_withdrawals_and_transactions_newest_first(client, fake_plaid, clock):
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "1000", start="200")
    clock.now = datetime(2026, 10, 12, 18, 0)
    contribute(client, car, "300")
    clock.now = datetime(2026, 11, 3, 8, 0)
    withdraw(client, car, "50")
    fake_plaid.add("oil", date="2026-11-18", amount="40", name="JIFFY LUBE #123", merchant_name="Jiffy Lube")
    fake_plaid.add("refund", date="2026-11-20", amount="-15", name="JIFFY LUBE REFUND", merchant_name="Jiffy Lube")
    clock.now = datetime(2026, 11, 21, 8, 0)
    client.post("/sync")
    categorize(client, "oil", "Car")
    categorize(client, "refund", "Car")

    # Each counts in the Fund from when it was put there (Nov 21), not from its bank date.
    assert history(client, car) == [
        {"date": "Nov 21", "what": "Jiffy Lube", "amount": "+$15.00"},
        {"date": "Nov 21", "what": "Jiffy Lube", "amount": "-$40.00"},
        {"date": "Nov 3", "what": "Withdrawal", "amount": "-$50.00"},
        {"date": "Oct 12", "what": "Contribution", "amount": "+$300.00"},
        {"date": "Sep 20", "what": "Starting amount", "amount": "+$200.00"},
    ]


def test_an_overspend_says_how_much_came_out_of_available(client, fake_plaid, clock):
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "1000", start="500")
    fake_plaid.add("repair", date="2026-09-25", amount="800", name="FIRESTONE AUTO CARE #88",
                   merchant_name="Firestone Auto Care")
    clock.now = datetime(2026, 9, 26, 8, 0)
    client.post("/sync")
    categorize(client, "repair", "Car", ok=True)

    assert history(client, car) == [
        {"date": "Sep 26", "what": "Firestone Auto Care", "amount": "-$800.00"},  # put in Car on the 26th
        {"date": "", "what": "↳ Car only had $500.00, so $300.00 came out of Available"},
        {"date": "Sep 20", "what": "Starting amount", "amount": "+$500.00"},
    ]


def test_it_is_read_only(client, fake_plaid):
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "1000", start="500")

    dialog = client.get(f"/funds/{car}/history").text

    assert "<form" not in dialog and "hx-post" not in dialog and "<input" not in dialog
    assert [b.split(">", 1)[1].split("<")[0].strip() for b in dialog.split("<button")[1:]] == ["", "Close"]
    assert row(dialog, "fund-history")["hint"] == (
        "Shows the last 6 months. Read-only: to change your mind, Withdraw or Contribute.")


def test_it_shows_only_the_last_six_months(client, fake_plaid, clock):
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "1000", start="100")  # Sep 20, 2026
    clock.now = datetime(2027, 2, 27, 9, 0)
    contribute(client, car, "20")
    clock.now = datetime(2027, 3, 2, 9, 0)  # six months back from March is October 1st
    contribute(client, car, "30")

    assert [line["date"] for line in history(client, car)] == ["Mar 2", "Feb 27"]


def test_target_changes_and_pending_charges_are_listed(client, fake_plaid, clock):
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "1000", start="600")
    clock.now = datetime(2026, 10, 5, 9, 0)
    client.post(f"/funds/{car}/settings", data={"name": "Car", "target": "500", "monthly": ""})
    fake_plaid.add("tire", date="2026-10-06", amount="25", name="DISCOUNT TIRE", pending=True)
    clock.now = datetime(2026, 10, 7, 9, 0)
    client.post("/sync")
    categorize(client, "tire", "Car")

    lines = history(client, car)

    assert lines[:2] == [
        {"date": "Oct 7", "what": "DISCOUNT TIRE", "pending": "pending", "amount": "-$25.00"},  # put in Car Oct 7
        {"date": "Oct 5", "what": "Target changed to $500.00: $100.00 went back to Available", "amount": "-$100.00"},
    ]


def test_an_unknown_fund_has_no_history(client):
    assert client.get("/funds/999/history").status_code == 404


def test_monthly_contributions_are_listed(db_path, fake_plaid, clock):
    fake_plaid.set_checking_balance("1000.00")
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock,
                     daily_jobs_every=CHECK_EVERY)
    with TestClient(app) as client:
        wait_until(lambda: fake_plaid.sync_calls)
        car = new_fund(client, "Car", "1000", monthly="200")

        clock.now = datetime(2026, 10, 1, 0, 5)
        wait_until(lambda: len(history(client, car)) == 1)

        assert history(client, car) == [{"date": "Oct 1", "what": "Monthly contribution", "amount": "+$200.00"}]
