"""Browser check: Fund contributions, Fund withdrawals, the starting amount and Undo (ticket #23)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t23")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def test_contributing_withdrawing_and_undo(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("2000.00")
    page.request.post(live_server + "/sync")
    page.goto(live_server + "/funds")

    # A new fund with a starting amount; one above Available is refused first.
    new_fund = page.locator("#new-fund")
    page.get_by_role("button", name="New fund").click()
    expect(page.get_by_label("Name")).to_be_focused()
    page.get_by_label("Name").fill("Car")
    page.get_by_label("Target", exact=True).fill("1,000")
    page.get_by_label("Start with").fill("2500")
    page.get_by_role("button", name="Create fund").click()
    expect(new_fund.get_by_role("alert")).to_have_text("Only $2,000.00 is available.")
    keep(screenshot("start-refused"))
    page.get_by_label("Start with").fill("300")
    page.get_by_role("button", name="Create fund").click()
    expect(new_fund).to_be_hidden()
    expect(fund_row(page, "Car")).to_contain_text("$300.00")
    expect(page.locator("[data-row=funds-summary]")).to_have_text(
        "$300.00 set aside in 1 fund · $1,700.00 Available")

    page.get_by_role("button", name="New fund").click()
    expect(page.get_by_label("Name")).to_be_focused()
    page.get_by_label("Name").fill("Christmas")
    page.get_by_label("Target", exact=True).fill("600")
    page.get_by_label("Monthly contribution").fill("50")
    page.get_by_role("button", name="Create fund").click()
    expect(new_fund).to_be_hidden()
    page.locator("#toast .toast-close").click()
    keep(screenshot("list"))

    # Contribute: too much is refused, then a fitting amount goes in.
    dialog = page.locator("#fund-dialog")
    fund_row(page, "Christmas").get_by_role("button", name="Contribute").click()
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("heading")).to_have_text("Contribute to Christmas")
    expect(dialog).to_contain_text("$1,700.00 Available · Christmas has $0.00 of $600.00")
    expect(page.get_by_label("Amount")).to_be_focused()
    page.get_by_label("Amount").fill("1800")
    dialog.get_by_role("button", name="Contribute").click()
    expect(dialog.get_by_role("alert")).to_have_text("Only $1,700.00 is available.")
    keep(screenshot("contribute-refused"))
    page.get_by_label("Amount").fill("200")
    page.get_by_label("Amount").press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Contributed $200.00 to Christmas.")
    expect(fund_row(page, "Christmas")).to_contain_text("$200.00")
    expect(page.locator("[data-row=funds-summary]")).to_have_text(
        "$500.00 set aside in 2 funds · $1,500.00 Available")
    keep(screenshot("contributed"))

    # Undo puts it back.
    page.locator("#toast .toast-undo").click()
    expect(page.locator("#toast")).to_contain_text("Contribution undone")
    expect(fund_row(page, "Christmas")).to_contain_text("$0.00")
    expect(page.locator("[data-row=funds-summary]")).to_have_text(
        "$300.00 set aside in 2 funds · $1,700.00 Available")
    expect(fund_row(page, "Christmas").get_by_role("button", name="Withdraw")).to_be_disabled()

    # Withdraw starts with the whole balance; more than the balance is refused.
    fund_row(page, "Car").get_by_role("button", name="Withdraw").click()
    expect(dialog.get_by_role("heading")).to_have_text("Withdraw from Car")
    expect(page.get_by_label("Amount")).to_have_value("300.00")
    page.get_by_label("Amount").fill("300.01")
    dialog.get_by_role("button", name="Withdraw").click()
    expect(dialog.get_by_role("alert")).to_have_text("Car only has $300.00.")
    page.get_by_label("Amount").fill("120")
    dialog.get_by_role("button", name="Withdraw").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Withdrew $120.00 from Car into Available.")
    expect(fund_row(page, "Car")).to_contain_text("$180.00")
    page.locator("#toast .toast-close").click()
    keep(screenshot("withdrew"))

    # The Budget page's cards agree.
    page.get_by_role("link", name="Budget").click()
    cards = page.locator("[data-row=balance]")
    expect(cards.locator("[data-field=checking]")).to_have_text("$2,000.00")
    expect(cards.locator("[data-field=in-funds]")).to_have_text("$180.00")
    expect(cards.locator("[data-field=available]")).to_have_text("$1,820.00")
    keep(screenshot("budget-cards"))
