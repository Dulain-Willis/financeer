"""Browser check: the daily sync fills the Transactions page without a click,
and a failed daily sync shows its message there."""
import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN, NOW
from tests.test_daily import CHECK_EVERY, Clock, backups, wait_until


@pytest.fixture
def clock():
    return Clock(NOW)


@pytest.fixture
def app(db_path, fake_plaid, clock):
    """The live server runs this app, with its daily jobs on."""
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=clock, daily_jobs_every=CHECK_EVERY)


def test_daily_sync_and_its_failure_show_on_the_transactions_page(
        live_server, page, screenshot, fake_plaid, clock, db_path):
    # The first daily sync ran as the server started, while the bank was empty.
    wait_until(lambda: len(fake_plaid.sync_calls) == 1)
    page.goto(live_server + "/transactions")
    expect(page.get_by_text("Last synced Dec 15, 9:30 AM")).to_be_visible()
    expect(page.locator("tr.tx-row")).to_have_count(0)

    fake_plaid.add("tx-pay", date="2026-12-01", amount="-2850", name="PAYROLL ACME CO PPD7731 ACH CREDIT")
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.84", name="CORNER CAFE",
                   merchant_name="Corner Cafe")
    clock.advance(days=1)  # the next morning, nobody clicks anything
    wait_until(lambda: len(fake_plaid.sync_calls) == 2)
    wait_until(lambda: len(backups(db_path.parent / "backups")) == 2)

    page.reload()
    expect(page.locator("tr.tx-row")).to_have_count(2)
    expect(page.get_by_text("Last synced Dec 16, 9:30 AM")).to_be_visible()
    screenshot("synced-by-schedule")

    fake_plaid.add("tx-gum", date="2026-12-15", amount="1", name="GUM")
    fake_plaid.fail_next_sync("INSTITUTION_DOWN")
    clock.advance(days=1)
    wait_until(lambda: len(fake_plaid.sync_calls) == 3)

    page.reload()
    expect(page.get_by_text("The last sync failed.")).to_be_visible()
    expect(page.get_by_text("The bank is not responding right now.")).to_be_visible()
    expect(page.locator("tr.tx-row")).to_have_count(2)  # existing data intact
    screenshot("daily-sync-failed")
