"""Browser check: an older charge put in a Fund after a contribution comes out
of that contribution, with no overspend popup (production bug, Dec 2026)."""
from datetime import datetime

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_browser_fund_overspend import pick, tx_row
from tests.test_daily import Clock


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 12, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    """The live server's app, on a clock the test moves."""
    fake_plaid.set_checking_balance("4000.00")
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)


def test_an_older_charge_put_in_a_fund_after_a_contribution(live_server, page, screenshot, fake_plaid, clock):
    fake_plaid.add("cvs", date="2026-12-10", amount="32.66", name="CVS PHARMACY", merchant_name="CVS Pharmacy")
    page.request.post(live_server + "/sync")
    clock.now = datetime(2026, 12, 12, 17, 28)
    page.request.post(live_server + "/funds", form={"name": "Christmas", "target": "1000"})
    page.goto(live_server + "/funds")
    fund_id = page.locator('tr[data-row^="fund-"]').get_attribute("data-row").removeprefix("fund-")
    clock.now = datetime(2026, 12, 12, 17, 53)
    page.request.post(live_server + f"/funds/{fund_id}/contribute", form={"amount": "500"})
    clock.now = datetime(2026, 12, 12, 18, 10)

    page.goto(live_server + "/transactions")
    pick(page, "cvs", "Christmas")

    expect(tx_row(page, "cvs").locator(".cat-btn")).to_have_text("Christmas")
    expect(page.locator("#dialog")).not_to_be_visible()  # no overspend popup
    expect(page.locator("#notices")).not_to_contain_text("overspent")
    screenshot("charge-into-fund-no-popup")

    page.goto(live_server + "/funds")
    expect(page.locator(f'[data-row="fund-{fund_id}"] [data-field="balance"]')).to_have_text("$467.34")
    expect(page.locator("#notices")).not_to_contain_text("overspent")
