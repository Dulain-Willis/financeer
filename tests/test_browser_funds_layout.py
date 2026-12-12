"""Browser check: the Funds layout setting switches the Funds page and the Budget
Funds section to cards, and the cards do what the table does (ticket #37)."""
import shutil
from datetime import datetime
from pathlib import Path

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_daily import Clock

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t37")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 2, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)


def some_funds(page, live_server, fake_plaid, clock):
    """Four Funds, one of them Full, one overspent in November; the clock ends on Dec 15."""
    post = page.request.post
    fake_plaid.set_checking_balance("8000.00")
    fake_plaid.add("rent", date="2026-11-01", amount="1200", name="RENT")
    post(live_server + "/sync")
    for name, target, start, monthly in [("Car", "1000", "400", "100"), ("Emergency", "5000", "5000", "200"),
                                         ("Christmas", "800", "350", "50"), ("Vacation", "1500", "", "")]:
        post(live_server + "/funds", form={"name": name, "target": target, "start": start, "monthly": monthly})
    fake_plaid.add("repair", date="2026-11-10", amount="800", name="JOES AUTO REPAIR")
    post(live_server + "/sync")
    page.goto(live_server + "/transactions?month=2026-11")
    categories = {c["name"]: c["id"] for s in page.evaluate(
        "JSON.parse(document.getElementById('picker-data').textContent).sections") for c in s["categories"]}
    post(live_server + "/transactions/repair/category", form={"category_id": str(categories["Car"]), "overspend": "ok"})
    clock.now = datetime(2026, 12, 15, 9, 30)


def test_the_owner_switches_funds_to_cards_and_back(live_server, page, screenshot, fake_plaid, clock):
    some_funds(page, live_server, fake_plaid, clock)

    # Table is the default, on Settings and on the Funds page.
    page.goto(live_server + "/settings")
    expect(page.get_by_label("Table")).to_be_checked()
    page.goto(live_server + "/funds")
    expect(page.locator("table tr[data-row^='fund-']")).to_have_count(4)

    # The owner picks Cards on Settings; it saves at once.
    page.goto(live_server + "/settings")
    page.get_by_text("Cards", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Funds now show as cards.")
    expect(page.get_by_label("Cards")).to_be_checked()
    page.mouse.move(0, 0)
    page.wait_for_timeout(300)  # let the button colours finish their transition
    keep(screenshot("settings"))

    # The Funds page shows cards, and the cards work like the table rows.
    page.goto(live_server + "/funds")
    cards = page.locator(".fund-card")
    expect(cards).to_have_count(4)
    expect(page.locator("table tr[data-row^='fund-']")).to_have_count(0)
    christmas = page.locator(".fund-card", has_text="Christmas")
    expect(christmas.locator("[data-field='balance']")).to_have_text("$350.00")
    expect(page.locator(".fund-card", has_text="Emergency").locator("[data-field='full']")).to_have_text("Full")
    expect(page.locator(".fund-card", has_text="Vacation").get_by_role("button", name="Withdraw")).to_be_disabled()
    keep(screenshot("funds-cards"))

    christmas.get_by_role("button", name="Contribute").click()
    dialog = page.locator("#fund-dialog")
    amount = dialog.get_by_label("Amount")
    expect(amount).to_be_focused()
    amount.fill("100")
    amount.press("Enter")
    expect(page.locator("#toast")).to_contain_text("Christmas")
    christmas = page.locator(".fund-card", has_text="Christmas")
    expect(christmas.locator("[data-field='balance']")).to_have_text("$450.00")
    expect(page.locator(".fund-card")).to_have_count(4)  # the list came back as cards

    christmas.get_by_role("button", name="More for Christmas").click()
    christmas.get_by_role("button", name="History").click()
    expect(dialog.locator("[data-row='fund-history']")).to_be_visible()
    page.wait_for_timeout(400)  # the modal's fade-in
    keep(screenshot("funds-cards-history"))
    dialog.get_by_role("button", name="Close").first.click()
    expect(dialog).to_be_hidden()

    # The Budget page's Funds section shows cards too, this month and last.
    page.goto(live_server + "/")
    section = page.locator("[data-row='budget-funds']")
    expect(section.locator(".card[data-row^='month-fund-']")).to_have_count(4)
    expect(section.locator("table")).to_have_count(0)
    christmas = section.locator(".card", has_text="Christmas")
    expect(christmas.locator("[data-field='added']")).to_have_text("+$100.00")
    expect(christmas.locator("[data-field='end']")).to_have_text("$450.00")
    expect(christmas.locator("[data-field='end-label']")).to_have_text("Now")
    section.scroll_into_view_if_needed()
    keep(screenshot("budget-cards"))

    page.get_by_label("Month").select_option(label="November 2026")
    car = section.locator(".card", has_text="Car")
    expect(car.locator("[data-field='badge']")).to_have_text("overspent")
    expect(car.locator("[data-field='spent']")).to_have_text("−$800.00")
    expect(car.locator("[data-field='end-label']")).to_have_text("End of month")
    section.scroll_into_view_if_needed()
    keep(screenshot("budget-cards-past"))

    # Back to Table: both places follow.
    page.goto(live_server + "/settings")
    expect(page.get_by_label("Cards")).to_be_checked()
    page.get_by_text("Table", exact=True).click()
    expect(page.locator("#toast")).to_contain_text("Funds now show as a table.")
    page.goto(live_server + "/funds")
    expect(page.locator("table tr[data-row^='fund-']")).to_have_count(4)
    page.goto(live_server + "/")
    expect(page.locator("[data-row='budget-funds'] table tr[data-row^='month-fund-']")).to_have_count(4)
