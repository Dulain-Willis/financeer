"""Browser check: creating Funds and the Funds page (ticket #22)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t22")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def test_creating_funds(live_server, page, screenshot):
    page.goto(live_server)
    nav = page.locator("nav .nav-link")
    expect(nav).to_have_text(["Budget", "Transactions", "Funds", "Categories", ""])
    page.get_by_role("link", name="Funds").click()
    expect(page.get_by_role("heading", name="Funds", exact=True)).to_be_visible()
    expect(page.get_by_text("No funds yet")).to_be_visible()
    keep(screenshot("empty"))

    dialog = page.locator("#new-fund")
    page.get_by_role("button", name="New fund").click()
    expect(dialog).to_be_visible()
    expect(page.get_by_label("Name")).to_be_focused()
    page.get_by_role("button", name="Create fund").click()
    expect(dialog.get_by_role("alert")).to_have_text("Enter a name for the fund.")
    page.get_by_label("Name").fill("Car")
    page.get_by_role("button", name="Create fund").click()
    expect(dialog.get_by_role("alert")).to_have_text("Enter a target, like 1000.")
    expect(dialog).to_be_visible()
    keep(screenshot("refused"))

    page.get_by_label("Target", exact=True).fill("1,000")
    page.get_by_label("Monthly contribution").fill("100")
    page.get_by_role("button", name="Create fund").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Created Car.")
    expect(fund_row(page, "Car")).to_contain_text("$0.00")
    expect(fund_row(page, "Car")).to_contain_text("$1,000.00")
    expect(fund_row(page, "Car")).to_contain_text("+$100.00 on the 1st")

    # The dialog opens empty for the next one.
    page.get_by_role("button", name="New fund").click()
    expect(page.get_by_label("Name")).to_have_value("")
    expect(page.get_by_label("Name")).to_be_focused()
    expect(dialog.get_by_role("alert")).to_have_text("")
    page.get_by_label("Name").fill("Emergency")
    page.get_by_label("Target", exact=True).fill("5000")
    page.get_by_label("Name").press("Enter")
    expect(fund_row(page, "Emergency")).to_contain_text("No monthly contribution")
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    page.locator("#toast .toast-close").click()
    keep(screenshot("list"))

    page.reload()
    expect(page.locator("#funds-list tbody tr")).to_have_count(2)
