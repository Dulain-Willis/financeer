"""Browser check: Refresh now syncs, rows expand, pending is greyed, failures show."""
from playwright.sync_api import expect


def arrange_bank(fake_plaid):
    fake_plaid.add("tx-sep", date="2026-09-20", amount="5", name="OLD")
    fake_plaid.add("tx-pay", date="2026-12-01", amount="-2850", name="PAYROLL ACME CO PPD7731 ACH CREDIT")
    fake_plaid.add("tx-cafe", date="2026-12-05", authorized_date="2026-12-03", amount="12.84",
                   name="CORNER CAFE", merchant_name="Corner Cafe",
                   original_description="SQ *CORNER CAFE 0412 SPRINGFIELD",
                   category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_COFFEE",
                   payment_channel="in store")
    fake_plaid.add("tx-rent", date="2026-12-02", amount="1450",
                   name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO", category="TRANSFER_OUT",
                   payment_channel=None)
    fake_plaid.add("tx-grocer", date="2026-12-14", amount="23.10", name="GROCER 0042",
                   merchant_name="Grocer", pending=True, payment_channel="in store")
    fake_plaid.add("tx-nov", date="2026-11-12", amount="64.20", name="HARDWARE STORE 77",
                   merchant_name="Hardware Store", payment_channel="in store")


def test_refresh_now_lists_transactions(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    expect(page.get_by_text("No transactions yet")).to_be_visible()
    screenshot("empty")

    page.get_by_role("button", name="Refresh now").click()
    rows = page.locator("tr.tx-row")
    expect(rows).to_have_count(4)
    expect(rows.nth(0)).to_contain_text("Grocer")
    expect(rows.nth(0)).to_contain_text("pending")
    expect(rows.nth(0)).to_have_class("tx-row tx-pending")
    expect(page.get_by_text("Last synced Dec 15, 9:30 AM")).to_be_visible()

    month = page.get_by_label("Month")
    assert month.locator("option").all_inner_texts() == ["December 2026", "November 2026", "October 2026"]

    cafe = page.locator('tr.tx-row[data-row="tx-cafe"]')
    details = page.locator('tr.detail[data-row="tx-cafe"]')
    expect(details).to_be_hidden()
    cafe.get_by_role("button", name="Show details").click()
    expect(details).to_be_visible()
    expect(details).to_contain_text("SQ *CORNER CAFE 0412 SPRINGFIELD")
    expect(details).to_contain_text("Food and drink > Coffee")
    expect(details).to_contain_text("Authorized date: Dec 3")
    rent = page.locator('tr.tx-row[data-row="tx-rent"]')
    rent.get_by_role("button", name="Show details").click()
    expect(page.locator('tr.detail[data-row="tx-rent"]')).not_to_contain_text("Payment channel")
    screenshot("december-expanded")

    month.select_option("2026-11")
    expect(page.locator("tr.tx-row")).to_have_count(1)
    expect(page.locator("tr.tx-row")).to_contain_text("Hardware Store")
    screenshot("november")


def test_failed_refresh_shows_a_message(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.locator("tr.tx-row")).to_have_count(4)

    fake_plaid.fail_next_sync("ITEM_LOGIN_REQUIRED")
    page.get_by_role("button", name="Refresh now").click()
    sync_error = page.get_by_role("alert").filter(has_text="The last sync failed.")
    expect(sync_error).to_contain_text("Your bank login has expired")
    expect(page.locator("#reconnect-banner")).to_contain_text("Reconnect your bank")
    expect(page.locator("tr.tx-row")).to_have_count(4)
    screenshot("failed")
