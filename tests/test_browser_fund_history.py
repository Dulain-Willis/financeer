"""Browser check: a Fund's History, from its menu (ticket #34)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t34")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def test_reading_a_funds_history(live_server, page, screenshot, fake_plaid):
    fake_plaid.set_checking_balance("4000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "monthly": "100", "start": "500"})
    fake_plaid.add("repair", date="2026-12-15", amount="800", name="FIRESTONE AUTO CARE #88",
                   merchant_name="Firestone Auto Care")
    fake_plaid.add("tire", date="2026-12-15", amount="25", name="DISCOUNT TIRE", pending=True)
    page.request.post(live_server + "/sync")
    car_id = page.request.get(live_server + "/funds").text().split('data-row="fund-')[1].split('"')[0]
    for plaid_id in ("repair", "tire"):
        page.request.post(live_server + f"/transactions/{plaid_id}/category",
                          form={"category_id": car_id, "scope": "one", "overspend": "ok"})

    page.goto(live_server + "/funds")
    car = page.locator("#funds-list tbody tr").filter(has=page.get_by_text("Car", exact=True))
    car.get_by_role("button", name="More for Car").click()
    history = car.get_by_role("button", name="History")
    expect(history).to_be_visible()
    keep(screenshot("menu"))
    history.click()

    dialog = page.locator("#fund-dialog")
    expect(dialog.get_by_role("heading")).to_have_text("Car history")
    lines = dialog.locator(".fund-history li")
    # Newest first (all today, so in the order they counted).
    expect(lines).to_have_count(5)
    expect(lines.nth(0)).to_contain_text("DISCOUNT TIRE")
    expect(lines.nth(0)).to_contain_text("pending")
    expect(lines.nth(1)).to_have_text("↳ Car only had $0.00, so $25.00 came out of Available")
    expect(lines.nth(2)).to_contain_text("Firestone Auto Care")
    expect(lines.nth(3)).to_have_text("↳ Car only had $500.00, so $300.00 came out of Available")
    expect(lines.nth(4)).to_contain_text("Starting amount")
    # Read-only: nothing to type in or delete, only Close.
    expect(dialog.locator("input, form")).to_have_count(0)
    expect(dialog.get_by_role("button")).to_have_text(["", "Close"])
    expect(dialog).to_have_css("opacity", "1")  # faded in
    expect(page.locator(".modal-backdrop")).to_have_css("opacity", "0.5")
    keep(screenshot("history"))

    dialog.locator(".modal-footer").get_by_role("button", name="Close").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
