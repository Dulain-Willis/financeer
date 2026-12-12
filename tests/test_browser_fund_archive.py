"""Browser check: archive a Fund from its Settings, restore it, delete one (ticket #35)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t35")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def fund_row(page, name):
    return page.locator("#funds-list tbody tr").filter(has=page.get_by_text(name, exact=True))


def open_settings(page, name):
    fund_row(page, name).get_by_role("button", name=f"More for {name}").click()
    fund_row(page, name).get_by_role("button", name="Settings").click()
    dialog = page.locator("#fund-dialog")
    expect(dialog.get_by_role("heading")).to_have_text(f"{name} settings")
    expect(dialog.get_by_label("Name")).to_be_focused()
    return dialog


def test_archive_restore_and_delete_a_fund(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("2000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Christmas", "target": "800", "monthly": "50", "start": "300"})
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "200"})
    page.request.post(live_server + "/funds", form={"name": "Vacation", "target": "2000", "start": "100"})
    page.goto(live_server + "/funds")
    summary = page.locator("[data-field=summary]")

    # Archive sits at the bottom of the Fund's Settings and says where the money goes.
    dialog = open_settings(page, "Christmas")
    expect(dialog.locator("[data-field=archive-note]")).to_have_text(
        "Done with this fund? Its $300.00 goes back to Available.")
    keep(screenshot("settings"))
    dialog.get_by_role("button", name="Archive").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Archived Christmas. $300.00 went back to Available.")
    expect(fund_row(page, "Christmas")).to_have_count(0)
    expect(summary).to_have_text("$300.00 set aside in 2 funds · $1,700.00 Available")

    # It is listed, folded, under Archived funds, at $0.
    archived = page.locator("details[data-row=archived-funds]")
    expect(archived.locator("summary")).to_have_text("Archived funds (1)")
    archived.locator("summary").click()
    christmas = archived.locator("[data-row^=archived-fund-]").filter(has_text="Christmas")
    expect(christmas.locator("[data-field=balance]")).to_have_text("$0.00")
    expect(christmas.locator("[data-field=archived]")).to_have_text("Dec 2026")
    page.locator("#toast .toast-close").click()
    keep(screenshot("archived"))

    # Restore brings it back at $0 with its settings.
    christmas.get_by_role("button", name="Restore").click()
    expect(page.locator("#toast")).to_contain_text("Restored Christmas at $0.00. Contribute to put money back in.")
    row = fund_row(page, "Christmas")
    expect(row.locator("[data-field=balance]")).to_have_text("$0.00")
    expect(row.locator("[data-field=target]")).to_have_text("$800.00")
    expect(row.locator("[data-field=monthly]")).to_have_text("+$50.00 on the 1st")
    expect(page.locator("details[data-row=archived-funds]")).to_have_count(0)
    keep(screenshot("restored"))
    page.locator("#toast .toast-close").click()

    # A Fund with no transactions can be deleted from its Settings (two clicks); its money goes back.
    dialog = open_settings(page, "Vacation")
    delete = dialog.get_by_role("button", name="Delete")
    delete.click()
    expect(delete).to_have_text("Really delete?")
    keep(screenshot("delete-armed"))
    delete.click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Deleted Vacation. $100.00 went back to Available.")
    expect(fund_row(page, "Vacation")).to_have_count(0)
    expect(summary).to_have_text("$200.00 set aside in 2 funds · $1,800.00 Available")
    page.locator("#toast .toast-close").click()

    # An archived one too, from the Archived section.
    open_settings(page, "Car").get_by_role("button", name="Archive").click()
    expect(page.locator("#fund-dialog")).to_be_hidden()
    page.locator("#toast .toast-close").click()
    archived = page.locator("details[data-row=archived-funds]")
    archived.locator("summary").click()
    car = archived.locator("[data-row^=archived-fund-]").filter(has_text="Car")
    keep(screenshot("archived-deletable"))
    car.get_by_role("button", name="Delete").click()
    car.get_by_role("button", name="Really delete?").click()
    expect(page.locator("#toast")).to_contain_text("Deleted Car.")
    expect(page.locator("details[data-row=archived-funds]")).to_have_count(0)
    keep(screenshot("final"))
