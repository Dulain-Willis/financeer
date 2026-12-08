"""Browser check: "How should this apply?" after a category change, the
"saved" marker, future transactions, and the Saved categorizations tab."""
from playwright.sync_api import expect

from tests.test_browser_categorize import settled, tx_row


def arrange_bank(fake_plaid):
    for n, day in enumerate(("01", "03", "05", "08", "10"), start=1):
        fake_plaid.add(f"cafe-{n}", date=f"2026-12-{day}", amount=f"{3 + n}.50", name=f"SQ *CORNER CAFE {n}0{n}",
                       merchant_name="Corner Cafe", payment_channel="in store")
    fake_plaid.add("ven-1", date="2026-12-04", amount="15", name="Venmo",
                   original_description="PAYMENT VENMO 1029384 SAM LEE PAYMENT")
    fake_plaid.add("ven-2", date="2026-12-06", amount="22", name="Venmo",
                   original_description="PAYMENT VENMO 5551234 ALEX KIM PAYMENT")
    fake_plaid.add("tx-rent", date="2026-12-02", amount="1450", name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO")


def pick(page, plaid_id, category):
    tx_row(page, plaid_id).locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name=category, exact=True).click()


def test_saved_categorizations(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.locator("tr.tx-row")).to_have_count(8)

    # No other transaction shares the key: the step offers future ones like it.
    pick(page, "tx-rent", "Rent")
    modal = page.locator("#scope-modal")
    expect(modal.locator("[data-field='also apply']")).to_have_text("Also apply to future ones like it")
    expect(modal.get_by_label("Just this one")).to_be_checked()
    page.wait_for_timeout(400)  # let the modal finish fading in
    screenshot("scope-step-future-only")
    modal.get_by_role("button", name="Apply").click()
    expect(tx_row(page, "tx-rent").locator(".cat-btn")).to_have_text("Rent")
    expect(modal).not_to_be_visible()
    settled(page, "#tx-list")

    # "Just this one" (the default) changes only that one.
    pick(page, "ven-1", "Gifts")
    expect(modal.get_by_role("heading")).to_have_text("How should this apply?")
    expect(modal.get_by_label("Just this one")).to_be_checked()
    modal.get_by_role("button", name="Apply").click()
    expect(tx_row(page, "ven-1").locator(".cat-btn")).to_have_text("Gifts")
    expect(tx_row(page, "ven-2").locator(".cat-btn")).to_have_text("Choose a category...")
    settled(page, "#tx-list")

    # Cancel changes nothing.
    pick(page, "cafe-5", "Dining out")
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Cancel").click()
    expect(modal).not_to_be_visible()
    expect(tx_row(page, "cafe-5").locator(".cat-btn")).to_have_text("Choose a category...")

    # "Also apply": the preview shows 3 of the 4 others, then all of them.
    pick(page, "cafe-5", "Dining out")
    expect(modal.locator("[data-field='also apply']")).to_have_text("Also apply to the 4 others like it")
    expect(modal.locator(".preview li:visible")).to_have_count(3)
    expect(modal.locator(".preview")).to_have_class("list-group preview dim")
    page.wait_for_timeout(400)  # let the modal finish fading in
    screenshot("scope-step")
    modal.get_by_text("Also apply to the 4 others like it").click()
    expect(modal.locator(".preview")).not_to_have_class("list-group preview dim")
    modal.get_by_role("button", name="Show all 4").click()
    expect(modal.locator(".preview li:visible")).to_have_count(4)
    screenshot("scope-step-show-all")
    modal.get_by_role("button", name="Apply").click()
    for n in range(1, 6):
        expect(tx_row(page, f"cafe-{n}").locator(".cat-btn")).to_have_text("Dining out")
        expect(tx_row(page, f"cafe-{n}").locator(".saved-note")).to_have_text("saved")
    expect(page.locator("#toast")).to_contain_text("Dining out applied to 5 transactions")
    expect(tx_row(page, "tx-rent").locator(".saved-note")).to_have_count(0)
    settled(page, "#tx-list")

    # An individually set one is left alone, and the step says so.
    pick(page, "ven-2", "Shopping")
    expect(modal.locator("[data-field='skipped']")).to_have_text(
        "1 with the same key you set individually will not be changed.")
    modal.get_by_role("button", name="Apply").click()
    expect(modal).not_to_be_visible()
    expect(tx_row(page, "ven-1").locator(".cat-btn")).to_have_text("Gifts")
    settled(page, "#tx-list")

    # A future transaction with the key is categorized on sync.
    fake_plaid.add("cafe-new", date="2026-12-14", amount="5.25", name="SQ *CORNER CAFE 999",
                   merchant_name="Corner Cafe")
    page.get_by_role("button", name="Refresh now").click()
    expect(tx_row(page, "cafe-new").locator(".cat-btn")).to_have_text("Dining out")
    expect(tx_row(page, "cafe-new").locator(".saved-note")).to_have_text("saved")
    screenshot("transactions-saved-marker")

    # The Saved categorizations tab, and Delete (two clicks) keeps the categories.
    page.get_by_role("link", name="Categories").click()
    page.get_by_role("link", name="Saved categorizations").click()
    saved_row = page.locator("tr[data-row^='saved-']")
    expect(saved_row).to_have_count(1)
    expect(saved_row.locator("td")).to_have_text(["Corner Cafe", "Corner Cafe", "Dining out", "6", "Delete"])
    page.wait_for_timeout(300)  # let the tab colours finish their transition
    screenshot("saved-tab")
    delete = saved_row.get_by_role("button", name="Delete")
    delete.click()
    expect(saved_row.get_by_role("button")).to_have_text("Really delete?")
    page.wait_for_timeout(300)
    screenshot("saved-tab-armed")
    saved_row.get_by_role("button").click()
    expect(page.get_by_text("No saved categorizations.")).to_be_visible()
    page.goto(live_server + "/transactions")
    expect(tx_row(page, "cafe-new").locator(".cat-btn")).to_have_text("Dining out")
    expect(tx_row(page, "cafe-new").locator(".saved-note")).to_have_count(0)
