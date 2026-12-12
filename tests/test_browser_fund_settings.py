"""Browser check: a Fund's Settings, from its menu (ticket #25)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t25")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def open_settings(page, name):
    fund_row(page, name).get_by_role("button", name=f"More for {name}").click()
    keep_menu = fund_row(page, name).get_by_role("button", name="Settings")
    expect(keep_menu).to_be_visible()
    return keep_menu


def test_changing_a_funds_settings(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("2000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "monthly": "100", "start": "600"})
    page.request.post(live_server + "/funds", form={"name": "Christmas", "target": "500"})
    page.goto(live_server + "/funds")
    dialog = page.locator("#fund-dialog")

    # Settings sits in each Fund's menu.
    menu_item = open_settings(page, "Car")
    keep(screenshot("menu"))
    menu_item.click()
    expect(dialog.get_by_role("heading")).to_have_text("Car settings")
    expect(dialog.get_by_label("Name")).to_be_focused()
    expect(dialog.get_by_label("Target")).to_have_value("1000.00")
    expect(dialog.get_by_label("Monthly contribution (optional)")).to_have_value("100.00")
    keep(screenshot("settings"))

    # Lowering the target below the balance warns before saving.
    dialog.get_by_label("Target").fill("450")
    expect(dialog.locator("[data-field=hint]")).to_have_text("Lower than the balance: $150.00 goes back to Available.")
    keep(screenshot("lowering"))

    # Saving renames, clears the monthly amount and sends the $150 back to Available.
    dialog.get_by_label("Name").fill("Car repairs")
    dialog.get_by_label("Monthly contribution (optional)").fill("")
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Saved Car repairs. $150.00 went back to Available.")
    car = fund_row(page, "Car repairs")
    expect(car.locator("[data-field=balance]")).to_have_text("$450.00")
    expect(car.locator("[data-field=target]")).to_have_text("$450.00")
    expect(car.locator("[data-field=monthly]")).to_have_text("No monthly contribution")
    expect(car).to_contain_text("Full")
    expect(page.locator("[data-field=summary]")).to_have_text("$450.00 set aside in 2 funds · $1,550.00 Available")
    keep(screenshot("saved"))
    page.locator("#toast .toast-close").click()

    # A refused change keeps the dialog open and says why.
    open_settings(page, "Christmas").click()
    expect(dialog.get_by_role("heading")).to_have_text("Christmas settings")
    expect(dialog.get_by_label("Name")).to_be_focused()
    dialog.get_by_label("Name").fill("car repairs")
    dialog.get_by_role("button", name="Save").click()
    expect(dialog.locator("[data-field=error]")).to_contain_text("already exists")
    expect(page.locator("#fund-dialog.show")).to_be_visible()
    keep(screenshot("refused"))
