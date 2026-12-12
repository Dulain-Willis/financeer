"""Browser check: the Funds section on the Budget page, month by month (ticket #36)."""
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_daily import Clock

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t36")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 10, 20, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)


def fund_id(page, live_server, name):
    page.goto(live_server + "/funds")
    return page.locator("tr[data-row^='fund-']", has_text=name).get_attribute("data-row").removeprefix("fund-")


def test_the_budget_pages_funds_section(live_server, page, screenshot, fake_plaid, clock):
    post = page.request.post
    fake_plaid.set_checking_balance("8000.00")
    fake_plaid.add("rent", date="2026-10-15", amount="1200", name="RENT")
    post(live_server + "/sync")
    for name, target, start, monthly in [("Car", "1000", "400", "100"), ("Emergency", "5000", "4800", "200"),
                                         ("Christmas", "800", "350", "50"), ("Vacation", "1500", "", "")]:
        post(live_server + "/funds", form={"name": name, "target": target, "start": start, "monthly": monthly})
    ids = {name: fund_id(page, live_server, name) for name in ["Car", "Emergency", "Christmas"]}

    # November: contributions, then an $800 repair that overspends Car by $300.
    clock.now = datetime(2026, 11, 2, 9, 0)
    for name, amount in [("Car", "100"), ("Emergency", "200"), ("Christmas", "50")]:
        post(f"{live_server}/funds/{ids[name]}/contribute", form={"amount": amount})
    fake_plaid.add("repair", date="2026-11-10", amount="800", name="JOES AUTO REPAIR")
    fake_plaid.add("food", date="2026-11-11", amount="90", name="MARKET")
    post(live_server + "/sync")
    page.goto(live_server + "/transactions?month=2026-11")
    categories = {c["name"]: c["id"] for s in page.evaluate(
        "JSON.parse(document.getElementById('picker-data').textContent).sections") for c in s["categories"]}
    post(live_server + "/transactions/repair/category", form={"category_id": str(categories["Car"]), "overspend": "ok"})

    # December: more in Car and Christmas, and a gift bought from Christmas.
    clock.now = datetime(2026, 12, 15, 9, 30)
    post(f"{live_server}/funds/{ids['Car']}/contribute", form={"amount": "600"})
    post(f"{live_server}/funds/{ids['Christmas']}/contribute", form={"amount": "250"})
    fake_plaid.add("gift", date="2026-12-12", amount="200", name="TOY STORE")
    post(live_server + "/sync")
    post(live_server + "/transactions/gift/category", form={"category_id": str(categories["Christmas"])})

    page.goto(live_server + "/")
    section = page.locator("[data-row='budget-funds']")
    expect(section.get_by_role("heading", name="Funds")).to_be_visible()
    expect(section.locator("th[data-field='end-label']")).to_have_text("Now")
    car = section.locator("tr", has_text="Car")
    expect(car.locator("[data-field='start']")).to_have_text("$0.00")
    expect(car.locator("[data-field='added']")).to_have_text("+$600.00")
    expect(car.locator("[data-field='end']")).to_have_text("$600.00")
    christmas = section.locator("tr", has_text="Christmas")
    expect(christmas.locator("[data-field='spent']")).to_have_text("−$200.00")
    expect(christmas.locator("[data-field='end']")).to_have_text("$450.00")
    expect(page.locator("[data-row='balance']")).to_be_visible()
    section.scroll_into_view_if_needed()
    keep(screenshot("current-month"))

    # The owner looks back at November.
    page.get_by_label("Month").select_option(label="November 2026")
    expect(page).to_have_url(live_server + "/?month=2026-11")
    expect(section.locator("th[data-field='end-label']")).to_have_text("End of month")
    car = section.locator("tr", has_text="Car")
    expect(car.locator("[data-field='badge']")).to_have_text("overspent")
    expect(car.locator("[data-field='overspent']")).to_have_text(
        "$300.00 more than the fund had came out of Available")
    expect(car.locator("[data-field='spent']")).to_have_text("−$800.00")
    expect(car.locator("[data-field='end']")).to_have_text("$0.00")
    expect(section.locator("tr", has_text="Emergency").locator("[data-field='full']")).to_have_text("Full")
    expect(page.locator("[data-row='balance']")).to_have_count(0)
    keep(screenshot("past-month"))

    section.get_by_role("link", name="Manage funds").click()
    expect(page).to_have_url(live_server + "/funds")
    expect(page.get_by_role("heading", name="Funds", exact=True)).to_be_visible()
