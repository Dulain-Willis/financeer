"""Browser check: short on the 1st, banner -> Decide -> split dialog (ticket #33)."""
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_daily import CHECK_EVERY, Clock

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t33")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 20, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    """The live server's app, with the daily jobs on the clock the test moves."""
    fake_plaid.set_checking_balance("200.00")
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=clock, daily_jobs_every=CHECK_EVERY)


def test_short_on_the_1st_decide_and_split(live_server, page, screenshot, clock):
    for name, target, monthly in [("Car", "1000", "100"), ("Christmas", "500", "50"), ("Vacation", "2000", "150")]:
        page.request.post(live_server + "/funds", form={"name": name, "target": target, "monthly": monthly})
    clock.now = datetime(2026, 12, 1, 0, 5)  # the 1st: $300 due, $200 Available

    page.goto(live_server + "/funds")
    banner = page.locator("#notices [data-row^=notice-short]")
    for _ in range(50):  # the daily jobs run within moments
        if banner.count():
            break
        page.wait_for_timeout(100)
        page.reload()
    expect(banner).to_contain_text("December's monthly fund contributions didn't go through.")
    expect(banner).to_contain_text("$300.00 was due but only $200.00 is Available, so nothing was set aside.")
    expect(page.locator('[data-row^="fund-"] [data-field=balance]')).to_have_text(["$0.00"] * 3)
    keep(screenshot("banner"))

    # It stays until decided.
    page.goto(live_server + "/")
    expect(banner).to_have_count(1)

    banner.get_by_role("button", name="Decide").click()
    dialog = page.locator("#notice-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label("Car")).to_be_focused()  # fully open (the fade-in is over)
    expect(dialog).to_contain_text("December’s fund contributions")
    expect(dialog).to_contain_text("Only $200.00 is Available.")
    expect(dialog.get_by_label("Car")).to_have_value("100.00")
    expect(dialog.get_by_label("Vacation")).to_have_value("150.00")
    total = dialog.locator("[data-split-total]")
    expect(total).to_have_text("Total $300.00 of $200.00 Available: lower some amounts")
    save = dialog.get_by_role("button", name="Set these aside")
    expect(save).to_be_disabled()  # a split above Available can't be saved
    keep(screenshot("dialog-over"))

    dialog.get_by_label("Christmas").fill("")
    dialog.get_by_label("Vacation").fill("100")
    expect(total).to_have_text("Total $200.00 of $200.00 Available")
    expect(save).to_be_enabled()
    keep(screenshot("dialog-fits"))

    save.click()
    expect(page.locator("#toast")).to_contain_text("Set aside $200.00 in funds for December.")
    expect(banner).to_have_count(0)
    # The page reloaded: the Budget cards show the money set aside.
    expect(page.locator('[data-field="available"]')).to_have_text("$0.00")
    keep(screenshot("decided"))
    page.goto(live_server + "/funds")
    expect(page.locator('[data-row^="fund-"] [data-field=balance]')).to_have_text(["$100.00", "$0.00", "$100.00"])
    expect(banner).to_have_count(0)


def test_short_on_the_1st_skip(live_server, page, clock):
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "monthly": "300"})
    clock.now = datetime(2026, 12, 1, 0, 5)

    page.goto(live_server + "/funds")
    banner = page.locator("#notices [data-row^=notice-short]")
    for _ in range(50):
        if banner.count():
            break
        page.wait_for_timeout(100)
        page.reload()
    banner.get_by_role("button", name="Decide").click()
    page.locator("#notice-dialog").get_by_role("button", name="Skip this month").click()
    expect(page.locator("#toast")).to_contain_text("Skipped December's fund contributions.")
    expect(banner).to_have_count(0)
    expect(page.locator('[data-row^="fund-"] [data-field=balance]')).to_have_text(["$0.00"])
