"""Browser check: the overspend popup before categorizing more than a Fund holds (ticket #27)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t27")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def tx_row(page, plaid_id):
    return page.locator(f'tr.tx-row[data-row="{plaid_id}"]')


def shown(page, popup):
    """Wait until the popup has finished fading in, for a screenshot."""
    popup.locator(".modal-dialog").wait_for(state="visible")
    page.wait_for_timeout(400)


def pick(page, plaid_id, category, scope="Just this one"):
    tx_row(page, plaid_id).locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name=category).click()
    modal = page.locator("#scope-modal")
    modal.get_by_label(scope).check()
    modal.get_by_role("button", name="Apply").click()
    expect(modal).not_to_be_visible()


def test_overspending_a_fund(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("4000.00")
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE",
                   merchant_name="Firestone Auto Care")
    for plaid_id, day in [("oil-1", "2026-12-02"), ("oil-2", "2026-12-06")]:
        fake_plaid.add(plaid_id, date=day, amount="150", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "500"})
    page.request.post(live_server + "/funds", form={"name": "Travel", "target": "2000", "start": "200"})

    page.goto(live_server + "/transactions")
    pick(page, "repair", "Car")
    popup = page.locator("#fund-question-modal")
    expect(popup.locator(".modal-title")).to_have_text("Car only has $500.00")
    expect(popup).to_contain_text("$500.00 comes out of Car, which drops to $0, and the other $300.00 "
                                  "comes out of Available.")
    expect(popup).to_contain_text("Available goes from $3,300.00 to $3,800.00.")
    shown(page, popup)
    keep(screenshot("overspend-popup"))

    # Cancel changes nothing.
    popup.get_by_role("button", name="Cancel").click()
    expect(popup).not_to_be_visible()
    expect(tx_row(page, "repair").locator(".cat-btn")).to_have_text("Choose a category...")

    # OK categorizes it: Car stops at $0.
    pick(page, "repair", "Car")
    popup.get_by_role("button", name="OK, categorize as Car").click()
    expect(popup).not_to_be_visible()
    expect(tx_row(page, "repair").locator(".cat-btn")).to_have_text("Car")
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    page.locator("#toast .toast-close").click()
    keep(screenshot("overspend-done"))

    # "Also apply to the 1 other like it" asks too.
    pick(page, "oil-1", "Travel", scope="Also apply to the 1 other like it")
    expect(popup.locator(".modal-title")).to_have_text("Travel only has $200.00")
    expect(popup).to_contain_text("These 2 charges come to $300.00.")
    shown(page, popup)
    keep(screenshot("overspend-popup-bulk"))
    popup.get_by_role("button", name="OK, categorize as Travel").click()
    expect(tx_row(page, "oil-2").locator(".cat-btn")).to_have_text("Travel")

    page.goto(live_server + "/funds")
    expect(page.locator('[data-row^="fund-"] [data-field="balance"]')).to_have_text(["$0.00", "$0.00"])
    keep(screenshot("funds-after"))
