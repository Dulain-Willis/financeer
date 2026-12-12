"""Browser check: a Fund contribution past the Fund target asks first (ticket #24)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t24")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def contribute(page, name, amount):
    dialog = page.locator("#fund-dialog")
    fund_row(page, name).get_by_role("button", name="Contribute").click()
    expect(dialog.get_by_role("heading")).to_have_text(f"Contribute to {name}")
    expect(page.get_by_label("Amount")).to_be_focused()
    page.get_by_label("Amount").fill(amount)
    dialog.get_by_role("button", name="Contribute").click()


def test_contributing_past_the_target_asks_first(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("5000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "900"})
    page.goto(live_server + "/funds")
    dialog = page.locator("#fund-dialog")

    # Past the target: the question, not a contribution. Cancel changes nothing.
    contribute(page, "Car", "150")
    expect(dialog.get_by_role("heading")).to_have_text("That would go past Car’s target")
    expect(dialog).to_contain_text("Car has $900.00 and its target is $1,000.00. "
                                   "Adding $150.00 would make it $1,050.00.")
    expect(page.locator("#fund-dialog.show")).to_be_visible()
    keep(screenshot("question"))
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    expect(fund_row(page, "Car")).to_contain_text("$900.00")
    expect(fund_row(page, "Car").locator("[data-field=target]")).to_have_text("$1,000.00")

    # Add only up to the target.
    contribute(page, "Car", "150")
    dialog.get_by_role("button", name="Add only $100.00 (up to target)").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Contributed $100.00 to Car.")
    expect(fund_row(page, "Car").locator("[data-field=balance]")).to_have_text("$1,000.00")
    expect(fund_row(page, "Car")).to_contain_text("Full")
    page.locator("#toast .toast-close").click()

    # Full: only raising the target is offered, and it takes the whole amount.
    contribute(page, "Car", "250")
    expect(dialog.get_by_role("heading")).to_have_text("That would go past Car’s target")
    expect(dialog.get_by_role("button", name="Add only", exact=False)).to_have_count(0)
    keep(screenshot("question-full"))
    dialog.get_by_role("button", name="Raise target to $1,250.00").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Contributed $250.00 to Car. Its target is now $1,250.00.")
    expect(fund_row(page, "Car").locator("[data-field=balance]")).to_have_text("$1,250.00")
    expect(fund_row(page, "Car").locator("[data-field=target]")).to_have_text("$1,250.00")
    expect(page.locator("[data-row=funds-summary]")).to_have_text(
        "$1,250.00 set aside in 1 fund · $3,750.00 Available")
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    keep(screenshot("raised"))
