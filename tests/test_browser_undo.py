"""Browser check: Undo in the toast after a change, "Change undone" fading out,
and the Recent changes list (Undo after leaving and returning to the page)."""
from playwright.sync_api import expect

from tests.test_browser_categorize import just_this_one, settled, tx_row
from tests.test_browser_saved_categorizations import arrange_bank, pick


def test_undo(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.locator("tr.tx-row")).to_have_count(8)
    recent = page.locator("#recent")
    expect(recent).to_contain_text("No changes yet. Change a category and it shows up here with an Undo button.")

    # A bulk change, undone from the toast.
    pick(page, "cafe-5", "Dining out")
    modal = page.locator("#scope-modal")
    modal.get_by_text("Also apply to the 4 others like it").click()
    modal.get_by_role("button", name="Apply").click()
    toast = page.locator("#toast")
    expect(toast).to_contain_text("Dining out applied to 5 transactions")
    expect(toast.get_by_role("button", name="Undo")).to_be_visible()
    expect(tx_row(page, "cafe-1").locator(".cat-btn")).to_have_text("Dining out")
    settled(page, "#tx-list")
    screenshot("toast-with-undo")

    toast.get_by_role("button", name="Undo").click()
    expect(toast.locator(".toast-message")).to_have_text("Change undone")
    expect(toast.get_by_role("button", name="Undo")).to_be_hidden()
    for n in range(1, 6):
        expect(tx_row(page, f"cafe-{n}").locator(".cat-btn")).to_have_text("Choose a category...")
    screenshot("change-undone")
    expect(toast).to_have_class("toast-lite fade-out")
    expect(toast).to_be_hidden()
    first = recent.locator("li").first
    expect(first).to_contain_text("Set Dining out on 5 transactions like Corner Cafe")
    expect(first.locator("[data-field=status]")).to_have_text("Undone")
    expect(first.get_by_role("button", name="Undo")).to_be_disabled()
    settled(page, "#tx-list")

    # A single change, then leave the page and come back: undo it from Recent changes.
    pick(page, "tx-rent", "Rent")
    just_this_one(page)
    expect(tx_row(page, "tx-rent").locator(".cat-btn")).to_have_text("Rent")
    page.goto(live_server + "/settings")
    page.goto(live_server + "/transactions")
    page.get_by_role("link", name="Recent changes").click()
    entry = recent.locator("li").first
    expect(entry).to_contain_text("Set Rent on JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO (Dec 2)")
    expect(entry.locator(".badge")).to_have_text("Single")
    screenshot("recent-changes")
    entry.get_by_role("button", name="Undo").click()
    expect(tx_row(page, "tx-rent").locator(".cat-btn")).to_have_text("Choose a category...")
    expect(toast).to_contain_text("Change undone")
    entry = recent.locator("li").first
    expect(entry.locator("[data-field=status]")).to_have_text("Undone")
    expect(entry.get_by_role("button", name="Undo")).to_be_disabled()
    expect(entry).to_have_class("list-group-item d-flex align-items-center gap-2 text-muted")
    page.wait_for_timeout(2000)
    screenshot("recent-changes-undone")
