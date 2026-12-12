"""Browser check: Monthly fund contributions on the 1st, Full and paused (ticket #32)."""
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_daily import CHECK_EVERY, Clock, wait_until

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t32")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 20, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    """The live server runs this app, with its daily jobs on."""
    fake_plaid.set_checking_balance("2000.00")
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=clock, daily_jobs_every=CHECK_EVERY)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def new_fund(page, name, target, monthly, start=""):
    page.get_by_role("button", name="New fund").click()
    expect(page.get_by_label("Name")).to_be_focused()
    page.get_by_label("Name").fill(name)
    page.get_by_label("Target", exact=True).fill(target)
    page.get_by_label("Monthly contribution").fill(monthly)
    page.get_by_label("Start with").fill(start)
    page.get_by_role("button", name="Create fund").click()
    expect(page.locator("#new-fund")).to_be_hidden()
    page.locator("#toast .toast-close").click()


def test_monthly_contributions_arrive_on_the_1st(live_server, page, screenshot, fake_plaid, clock):
    wait_until(lambda: len(fake_plaid.sync_calls) == 1)
    page.goto(live_server + "/funds")
    new_fund(page, "Car", "300", "200", start="150")
    new_fund(page, "Vacation", "1,500", "100")
    new_fund(page, "Emergency", "5,000", "")
    expect(fund_row(page, "Vacation")).to_contain_text("+$100.00 on the 1st")
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    keep(screenshot("before-the-1st"))

    clock.now = datetime(2026, 12, 1, 6, 0)  # the 1st: nobody clicks anything
    wait_until(lambda: len(fake_plaid.sync_calls) == 2)
    page.reload()

    car, vacation, emergency = fund_row(page, "Car"), fund_row(page, "Vacation"), fund_row(page, "Emergency")
    expect(car.locator("[data-field=balance]")).to_have_text("$300.00")  # only $150 fit under its target
    expect(car.locator("[data-field=full]")).to_have_text("Full")
    expect(car.locator("[data-field=monthly]")).to_have_text("+$200.00 on the 1st · paused, target reached")
    expect(vacation.locator("[data-field=balance]")).to_have_text("$100.00")
    expect(vacation.locator("[data-field=full]")).to_have_count(0)
    expect(emergency.locator("[data-field=monthly]")).to_have_text("No monthly contribution")
    expect(page.locator("[data-row=funds-summary]")).to_have_text(
        "$400.00 set aside in 3 funds · $1,600.00 Available")
    keep(screenshot("after-the-1st"))
