"""Browser check: categorizing transactions into a Fund from the dropdown (ticket #26)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t26")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def tx_row(page, plaid_id):
    return page.locator(f'tr.tx-row[data-row="{plaid_id}"]')


def just_this_one(page):
    modal = page.locator("#scope-modal")
    expect(modal.get_by_label("Just this one")).to_be_checked()
    modal.get_by_role("button", name="Apply").click()
    expect(modal).not_to_be_visible()


def test_spending_from_a_fund(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("2000.00")
    fake_plaid.add("food", date="2026-12-04", amount="100", name="MARKET", merchant_name="Market")
    fake_plaid.add("repair", date="2026-12-10", amount="250", name="JOES AUTO REPAIR", merchant_name="Joe's Auto")
    fake_plaid.add("hold", date="2026-12-14", amount="80", name="TIRE SHOP", merchant_name="Tire Shop", pending=True)
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "600"})
    page.request.post(live_server + "/funds", form={"name": "Christmas", "target": "500"})

    page.goto(live_server + "/transactions")
    tx_row(page, "repair").locator(".cat-btn").click()
    popover = page.locator(".cat-pop")
    expect(popover.locator(".lbl")).to_have_text(["Income", "Needs", "Wants", "No group", "Funds"])
    popover.locator(".list").evaluate("list => list.scrollTop = list.scrollHeight")
    keep(screenshot("picker-funds-section"))
    popover.get_by_role("option", name="Car").click()
    just_this_one(page)
    expect(tx_row(page, "repair").locator(".cat-btn")).to_have_text("Car")

    # A pending charge counts in the Fund straight away.
    tx_row(page, "hold").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_placeholder("Search... (Enter picks the first)").fill("car")
    page.locator(".cat-pop").get_by_placeholder("Search... (Enter picks the first)").press("Enter")
    just_this_one(page)
    expect(tx_row(page, "hold").locator(".cat-btn")).to_have_text("Car")

    tx_row(page, "food").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name="Groceries").click()
    just_this_one(page)
    expect(tx_row(page, "food").locator(".cat-btn")).to_have_text("Groceries")
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    page.locator("#toast .toast-close").click()
    keep(screenshot("transactions"))

    page.get_by_role("link", name="Funds").click()
    car = page.locator("#funds-list tbody tr").filter(has=page.get_by_text("Car", exact=True))
    expect(car).to_contain_text("$270.00")
    keep(screenshot("funds"))

    page.get_by_role("link", name="Budget").click()
    expect(page.locator("[data-field=money-out]")).to_have_text("$350.00")  # the pending one waits
    expect(page.locator("[data-field=from-funds]")).to_have_text("includes $250.00 spent from funds")
    expect(page.locator("[data-field=available]")).to_have_text("$1,730.00")
    keep(screenshot("budget"))
