"""Browser check: Available below $0 (ticket #31). The banner, "Leave it", the red
Available card with its "Cover from a fund" link, and the cover dialog."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t31")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def test_available_below_zero(live_server, page, screenshot, fake_plaid):
    # $1,000 in Car and $3,000 in Emergency, then rent posts: the bank says $3,500.
    fake_plaid.set_checking_balance("4000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "2000", "start": "1000"})
    page.request.post(live_server + "/funds", form={"name": "Emergency", "target": "5000", "start": "3000"})
    fake_plaid.set_checking_balance("3500.00")
    page.request.post(live_server + "/sync")

    page.goto(live_server + "/funds")
    banner = page.locator("#notices [data-row^=notice-negative]")
    expect(banner).to_have_count(1)
    expect(banner).to_contain_text("Available is -$500.00. You have spent $500.00 that was set aside in funds.")
    keep(screenshot("banner"))

    # Leave it: the banner goes, everywhere; the Budget card stays red with the link.
    banner.get_by_role("button", name="Leave it").click()
    expect(banner).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Left Available at -$500.00.")
    page.goto(live_server + "/")
    expect(banner).to_have_count(0)
    card = page.locator('[data-row="balance"] [data-field="available"]')
    expect(card).to_have_text("-$500.00")
    expect(card).to_have_css("color", "rgb(220, 53, 69)")
    keep(screenshot("budget-red-card"))

    # The card's link opens the cover dialog: Available afterwards updates as amounts are typed.
    page.get_by_role("link", name="Cover from a fund").click()
    dialog = page.locator("#notice-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator(".modal-title")).to_have_text("Cover -$500.00 from a fund")
    expect(dialog.get_by_label("Car")).to_be_focused()
    dialog.get_by_label("Car").fill("1200")
    expect(dialog.locator("#cover-after")).to_have_text("Available after: $700.00")
    keep(screenshot("cover-dialog"))
    dialog.get_by_role("button", name="Withdraw").click()
    expect(dialog.locator("[data-field=error]")).to_have_text("Car only has $1,000.00.")
    keep(screenshot("cover-refused"))
    dialog.get_by_label("Car").fill("200")
    dialog.get_by_label("Emergency").fill("300")
    expect(dialog.locator("#cover-after")).to_have_text("Available after: $0.00")
    dialog.get_by_role("button", name="Withdraw").click()

    # The page reloads with the new numbers, and says what happened.
    expect(page.locator("#toast")).to_contain_text("Withdrew $500.00 into Available.")
    expect(card).to_have_text("$0.00")
    expect(page.get_by_role("link", name="Cover from a fund")).to_have_count(0)
    keep(screenshot("covered"))

    # A new dip shows the banner again; Cover from a fund on it opens the same dialog.
    fake_plaid.set_checking_balance("3400.00")
    page.request.post(live_server + "/sync")
    page.goto(live_server + "/transactions")
    expect(banner).to_contain_text("Available is -$100.00.")
    banner.get_by_role("button", name="Cover from a fund").click()
    expect(dialog).to_be_visible()
    dialog.get_by_label("Emergency").fill("100")
    keep(screenshot("cover-from-banner"))
    dialog.get_by_role("button", name="Withdraw").click()
    expect(page.locator("#toast")).to_contain_text("Withdrew $100.00 into Available.")
    expect(banner).to_have_count(0)
