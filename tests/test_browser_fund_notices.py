"""Browser check: a Funds banner under the navbar stays on every page until answered (ticket #28)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t28")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def tx_row(page, plaid_id):
    return page.locator(f'tr.tx-row[data-row="{plaid_id}"]')


def pick(page, plaid_id, category):
    tx_row(page, plaid_id).locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name=category).click()
    modal = page.locator("#scope-modal")  # oil-1 is like it, so the scope step asks
    modal.get_by_label("Just this one").check()
    modal.get_by_role("button", name="Apply").click()
    expect(modal).not_to_be_visible()
    expect(tx_row(page, plaid_id).locator(".cat-btn")).to_have_text(category)


def test_overspent_without_you_banner(live_server, page, screenshot, fake_plaid):
    # Car holds $100. A saved categorization (Jiffy Lube -> Car) puts a second
    # charge into it during sync: $30 more than it had comes out of Available.
    fake_plaid.set_checking_balance("4000.00")
    fake_plaid.add("oil-1", date="2026-12-02", amount="60", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "100"})
    car = page.request.get(live_server + "/funds").text().split('data-row="fund-')[1].split('"')[0]
    page.request.post(live_server + "/transactions/oil-1/category", form={"category_id": car, "scope": "all"})
    fake_plaid.add("oil-2", date="2026-12-13", amount="70", name="JIFFY LUBE 5678", merchant_name="Jiffy Lube")
    page.request.post(live_server + "/sync")

    page.goto(live_server + "/transactions")
    banner = page.locator("#notices [data-row^=notice-]")
    expect(banner).to_have_count(1)
    expect(banner).to_contain_text("Car was overspent by $30.00.")
    expect(banner).to_contain_text("so $30.00 came out of Available.")
    # Right under the navbar, full width, like the Reconnect banner.
    nav_box, banner_box = page.locator("nav.navbar").bounding_box(), banner.bounding_box()
    assert abs(banner_box["y"] - (nav_box["y"] + nav_box["height"])) < 1
    assert banner_box["width"] == nav_box["width"]
    keep(screenshot("banner-transactions"))

    # Moving the charge out of Car ends the overspend: the banner goes without a reload...
    pick(page, "oil-2", "Shopping")
    expect(banner).to_have_count(0)
    # ...and Undo puts it back, banner too.
    page.locator("#toast .toast-undo").click()
    expect(banner).to_have_count(1)
    expect(banner).to_contain_text("Car was overspent by $30.00.")

    # It stays on every page until answered.
    for path in ["/funds", "/categories", "/settings", "/"]:
        page.goto(live_server + path)
        expect(banner).to_have_count(1)
    keep(screenshot("banner-budget"))

    banner.get_by_role("button", name="OK, got it").click()
    expect(banner).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Noted: $30.00 came out of Available for Car.")
    keep(screenshot("acknowledged"))
    page.reload()
    expect(banner).to_have_count(0)
