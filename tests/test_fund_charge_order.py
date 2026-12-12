"""Where a transaction enters a Fund's history (production bug, Dec 2026).

A Fund's history is ordered by when things happened to the Fund: a
transaction counts at the end of its date (or when the app first saw it, if
earlier), but never before the moment it was put in that Fund, nor before the
Fund existed. So a charge the owner puts in a Fund after contributing to it
comes out of that contribution, however old the charge's date.

The tests move the app's clock by hand. The fake bank uses Plaid's sign:
amount="32.66" is money out.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row
from tests.test_daily import Clock
from tests.test_fund_contributions import balance, cards, contribute, new_fund
from tests.test_fund_notices import banners
from tests.test_fund_overspend import categorize, category_of
from tests.test_undo import toast

HX = {"HX-Request": "true"}


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 12, 9, 0))


@pytest.fixture
def client(db_path, fake_plaid, clock):
    fake_plaid.set_checking_balance("4000.00")
    with TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                               clock=clock)) as c:
        yield c


def christmas_with_500(client, fake_plaid, clock) -> int:
    """The production morning: an older charge synced at 9:00, then the Fund
    "Christmas" created at 17:28 and $500 contributed at 17:53."""
    fake_plaid.add("cvs", date="2026-12-10", amount="32.66", name="CVS PHARMACY")
    client.post("/sync")
    clock.now = datetime(2026, 12, 12, 17, 28)
    fund = new_fund(client, "Christmas", "1000")
    clock.now = datetime(2026, 12, 12, 17, 53)
    contribute(client, fund, "500")
    clock.now = datetime(2026, 12, 12, 18, 10)
    return fund


def test_an_older_charge_put_in_a_fund_after_a_contribution_comes_out_of_it(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)

    response = categorize(client, "cvs", "Christmas")

    assert response.status_code == 200  # no overspend popup
    assert category_of(client, "cvs") == "Christmas"
    assert balance(client, "Christmas") == "$467.34"
    assert cards(client)["available"] == "$3,532.66"  # Checking already has the charge taken off
    assert banners(client) == []


def test_also_apply_to_others_puts_them_in_the_fund_when_the_owner_does(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    fake_plaid.add("cvs-2", date="2026-12-11", amount="10", name="CVS PHARMACY")
    client.post("/sync")

    response = categorize(client, "cvs", "Christmas", scope="all")

    assert response.status_code == 200
    assert [category_of(client, p) for p in ("cvs", "cvs-2")] == ["Christmas"] * 2
    assert balance(client, "Christmas") == "$457.34"
    assert banners(client) == []


def undo(client, response):
    return client.post(toast(response)["undo"], headers=HX)


def test_undoing_a_move_out_of_the_fund_puts_the_charge_back_where_it_was(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "cvs", "Christmas")
    clock.now = datetime(2026, 12, 12, 18, 20)
    moved_out = categorize(client, "cvs", "Shopping")
    assert balance(client, "Christmas") == "$500.00"

    clock.now = datetime(2026, 12, 12, 18, 30)
    undo(client, moved_out)

    assert category_of(client, "cvs") == "Christmas"
    assert balance(client, "Christmas") == "$467.34"
    assert banners(client) == []


def test_undoing_putting_the_charge_in_the_fund_gives_the_fund_its_money_back(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    put_in = categorize(client, "cvs", "Christmas")

    undo(client, put_in)

    assert category_of(client, "cvs") == "Choose a category..."
    assert balance(client, "Christmas") == "$500.00"


def test_a_saved_categorization_puts_a_synced_charge_in_the_fund_when_it_arrives(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "cvs", "Christmas", scope="all")  # saves CVS PHARMACY -> Christmas

    clock.now = datetime(2026, 12, 12, 18, 30)
    fake_plaid.add("cvs-2", date="2026-12-11", amount="10", name="CVS PHARMACY")
    client.post("/sync")

    assert category_of(client, "cvs-2") == "Christmas"
    assert balance(client, "Christmas") == "$457.34"
    assert banners(client) == []


def test_a_pending_charge_keeps_its_place_in_the_fund_when_it_posts(client, fake_plaid, clock):
    fake_plaid.add("hold", date="2026-12-10", amount="32.66", name="TARGET", pending=True)
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "hold", "Christmas")

    clock.now = datetime(2026, 12, 12, 19, 0)
    fake_plaid.post("hold", "posted")
    client.post("/sync")

    assert category_of(client, "posted") == "Christmas"
    assert balance(client, "Christmas") == "$467.34"
    assert banners(client) == []


def test_undoing_also_apply_puts_charges_synced_since_back_in_the_fund_now(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "cvs", "Christmas", scope="all")  # saves CVS PHARMACY -> Christmas
    clock.now = datetime(2026, 12, 12, 18, 20)
    moved_out = categorize(client, "cvs", "Shopping", scope="all")  # ... now -> Shopping
    clock.now = datetime(2026, 12, 12, 18, 30)
    fake_plaid.add("cvs-2", date="2026-12-11", amount="10", name="CVS PHARMACY")
    client.post("/sync")
    assert category_of(client, "cvs-2") == "Shopping"

    clock.now = datetime(2026, 12, 12, 18, 40)
    undo(client, moved_out)

    assert [category_of(client, p) for p in ("cvs", "cvs-2")] == ["Christmas"] * 2
    assert balance(client, "Christmas") == "$457.34"
    assert banners(client) == []


def test_a_charge_put_in_a_fund_that_is_short_still_asks_and_overflows_only_the_difference(client, fake_plaid, clock):
    fake_plaid.add("cvs", date="2026-12-10", amount="32.66", name="CVS PHARMACY")
    client.post("/sync")
    clock.now = datetime(2026, 12, 12, 17, 28)
    fund = new_fund(client, "Christmas", "1000")
    clock.now = datetime(2026, 12, 12, 17, 53)
    contribute(client, fund, "20")
    clock.now = datetime(2026, 12, 12, 18, 10)

    response = categorize(client, "cvs", "Christmas")

    assert response.status_code == 409
    popup = row(response.text, "overspend")
    assert popup["title"] == "Christmas only has $20.00"
    assert popup["detail"] == ("This charge is $32.66. $20.00 comes out of Christmas, which drops to $0, "
                               "and the other $12.66 comes out of Available.")

    categorize(client, "cvs", "Christmas", ok=True)

    assert balance(client, "Christmas") == "$0.00"
    assert banners(client) == []  # the owner said OK


def test_moving_a_charge_into_another_fund_puts_it_there_when_it_moves(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "cvs", "Christmas")
    clock.now = datetime(2026, 12, 12, 18, 30)
    gifts = new_fund(client, "Birthdays", "300")
    clock.now = datetime(2026, 12, 12, 18, 45)
    contribute(client, gifts, "100")
    clock.now = datetime(2026, 12, 12, 19, 0)

    response = categorize(client, "cvs", "Birthdays")

    assert response.status_code == 200
    assert balance(client, "Christmas") == "$500.00"
    assert balance(client, "Birthdays") == "$67.34"
    assert banners(client) == []


def test_taking_a_charge_out_of_the_fund_gives_the_fund_its_money_back(client, fake_plaid, clock):
    christmas_with_500(client, fake_plaid, clock)
    categorize(client, "cvs", "Christmas")
    clock.now = datetime(2026, 12, 12, 18, 20)

    categorize(client, "cvs", "Shopping")

    assert balance(client, "Christmas") == "$500.00"
    assert cards(client)["available"] == "$3,500.00"
