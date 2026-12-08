"""Browser check: setting a display name from the expanded row."""
from playwright.sync_api import expect

from tests.test_browser_categorize import settled, tx_row


def arrange_bank(fake_plaid):
    for n, (day, ref) in enumerate((("02", "88123"), ("08", "91234"), ("12", "70456")), start=1):
        fake_plaid.add(f"zel-{n}", date=f"2026-12-{day}", amount="1450",
                       name=f"JANE DOE PAYMENT ID {ref} ZELLE PAYMENT TO", payment_channel="online")
    fake_plaid.add("cafe-1", date="2026-12-05", amount="4.50", name="SQ *CORNER CAFE 0042",
                   merchant_name="Corner Cafe", payment_channel="in store")


def detail(page, plaid_id):
    return page.locator(f'tr.detail[data-row="{plaid_id}"]')


def test_display_names(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.locator("tr.tx-row")).to_have_count(4)

    tx_row(page, "zel-1").get_by_role("button", name="Show details").click()
    row = detail(page, "zel-1")
    field = row.get_by_label("Display name")
    expect(field).to_be_visible()
    expect(field).to_have_attribute("placeholder", "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO")
    expect(row.locator("[data-field='display name help']")).to_have_text(
        "Shown on all 3 transactions with this matching key")
    page.wait_for_timeout(400)  # let the row finish expanding
    screenshot("before")

    # Enter saves it: no step, every transaction with the key changes at once.
    field.fill("Willis Plumbing")
    field.press("Enter")
    for plaid_id in ("zel-1", "zel-2", "zel-3"):
        expect(tx_row(page, plaid_id).locator("[data-field='name']")).to_have_text("Willis Plumbing")
    expect(tx_row(page, "cafe-1").locator("[data-field='name']")).to_have_text("Corner Cafe")
    expect(page.locator("#scope-modal")).not_to_be_visible()
    settled(page, "#tx-list")

    # The row stays open and the original description and matching key stay visible.
    row = detail(page, "zel-1")
    expect(row.locator("[data-field='Original bank description']")).to_have_text(
        "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO")
    expect(row.locator("[data-field='Matching key']")).to_be_visible()
    expect(row.get_by_label("Display name")).to_have_value("Willis Plumbing")
    screenshot("after")

    # Clearing it with the Save button brings back the bank's names.
    row.get_by_label("Display name").fill("")
    row.get_by_role("button", name="Save").click()
    expect(tx_row(page, "zel-2").locator("[data-field='name']")).to_have_text(
        "JANE DOE PAYMENT ID 91234 ZELLE PAYMENT TO")
