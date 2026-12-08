"""Browser check: categorize from the dropdown, add a category there, notes,
Plaid's suggestion, the "Needs a category" filter and the Categories tab."""
import re

from playwright.sync_api import expect


def arrange_bank(fake_plaid):
    fake_plaid.add("tx-pay", date="2026-12-01", amount="-2850", name="PAYROLL ACME CO PPD7731 ACH CREDIT",
                   category="INCOME", category_detail="INCOME_WAGES")
    fake_plaid.add("tx-rent", date="2026-12-02", amount="1450", name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO",
                   category="TRANSFER_OUT")
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.84", name="CORNER CAFE", merchant_name="Corner Cafe",
                   category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_COFFEE", payment_channel="in store")
    fake_plaid.add("tx-grocer", date="2026-12-08", amount="52.10", name="GROCER 0042", merchant_name="Grocer",
                   category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_GROCERIES", payment_channel="in store")
    fake_plaid.add("tx-kiosk", date="2026-12-14", amount="9.00", name="KIOSK 12", merchant_name="Kiosk",
                   pending=True)


def tx_row(page, plaid_id):
    return page.locator(f'tr.tx-row[data-row="{plaid_id}"]')


def settled(page, selector):
    """Wait until htmx has finished with content it swapped in (it wires up new elements last)."""
    expect(page.locator(selector)).not_to_have_class(re.compile("htmx-(swapping|settling)"))


def just_this_one(page):
    """Answer "How should this apply?" with the default, "Just this one"."""
    modal = page.locator("#scope-modal")
    expect(modal.get_by_label("Just this one")).to_be_checked()
    modal.get_by_role("button", name="Apply").click()
    expect(modal).not_to_be_visible()


def needs_badge(page):
    return page.get_by_role("link", name="Needs a category").locator(".badge")


def test_categorize_transactions(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.locator("tr.tx-row")).to_have_count(5)
    expect(needs_badge(page)).to_have_text("4")  # the pending one doesn't count
    screenshot("start")

    # Pick from the dropdown, searching and pressing Enter.
    tx_row(page, "tx-rent").locator(".cat-btn").click()
    popover = page.locator(".cat-pop")
    expect(popover.locator(".lbl")).to_have_text(["Income", "Needs", "Wants", "No group"])
    expect(popover.locator(".item").first).to_have_text("+ Add category")
    screenshot("dropdown-open")
    popover.get_by_placeholder("Search... (Enter picks the first)").fill("ren")
    expect(popover.locator(".item.first")).to_have_text("Rent")
    popover.get_by_placeholder("Search... (Enter picks the first)").press("Enter")
    just_this_one(page)
    expect(tx_row(page, "tx-rent").locator(".cat-btn")).to_have_text("Rent")
    expect(page.locator("#toast")).to_contain_text("Rent set on JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO")
    expect(needs_badge(page)).to_have_text("3")

    # A pending transaction can be categorized too; click outside closes the dropdown.
    tx_row(page, "tx-kiosk").locator(".cat-btn").click()
    page.locator("h1").click()
    expect(page.locator(".cat-pop")).to_have_count(0)
    tx_row(page, "tx-kiosk").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name="Dining out").click()
    just_this_one(page)
    expect(tx_row(page, "tx-kiosk").locator(".cat-btn")).to_have_text("Dining out")

    # "+ Add category" with a type and a group, then it's selectable elsewhere.
    tx_row(page, "tx-cafe").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("button", name="+ Add category").click()
    form = page.locator(".cat-pop")
    form.get_by_role("button", name="Add and use").click()
    expect(form.get_by_role("alert")).to_have_text("Enter a name.")
    form.get_by_label("Category name").fill("Groceries")
    form.get_by_role("button", name="Add and use").click()
    expect(form.get_by_role("alert")).to_have_text("A category with that name already exists (it may be archived).")
    form.get_by_label("Category name").fill("Coffee")
    form.get_by_label("Category group").select_option(label="+ New group")
    form.get_by_role("button", name="Add and use").click()  # checked before "How should this apply?" opens
    expect(form.get_by_role("alert")).to_have_text("Enter a name for the new group.")
    expect(page.locator("#scope-modal")).not_to_be_visible()
    form.get_by_label("Category group").select_option(label="Wants")
    screenshot("add-category")
    form.get_by_role("button", name="Add and use").click()
    just_this_one(page)
    expect(page.locator(".cat-pop")).to_have_count(0)
    expect(tx_row(page, "tx-cafe").locator(".cat-btn")).to_have_text("Coffee")
    tx_row(page, "tx-grocer").locator(".cat-btn").click()
    expect(page.locator(".cat-pop .lbl")).to_have_text(["Income", "Needs", "Wants", "No group"])
    expect(page.locator(".cat-pop").get_by_role("option", name="Coffee")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".cat-pop")).to_have_count(0)

    # An Income category added from the dropdown: no group to choose.
    tx_row(page, "tx-pay").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("button", name="+ Add category").click()
    page.locator(".cat-pop").get_by_label("Income").check()
    expect(page.locator(".cat-pop").get_by_label("Category group")).to_be_hidden()
    page.locator(".cat-pop").get_by_label("Category name").fill("Salary")
    page.locator(".cat-pop").get_by_label("Category name").press("Enter")
    just_this_one(page)
    expect(tx_row(page, "tx-pay").locator(".cat-btn")).to_have_text("Salary")

    # Plaid's suggestion is a one-click choice in the expanded row; the row stays open.
    tx_row(page, "tx-grocer").get_by_role("button", name="Show details").click()
    detail = page.locator('tr.detail[data-row="tx-grocer"]')
    expect(detail).to_contain_text("No category yet")
    screenshot("suggestion")
    detail.get_by_role("button", name="Use Groceries").click()
    expect(tx_row(page, "tx-grocer").locator(".cat-btn")).to_have_text("Groceries")
    expect(detail).to_be_visible()
    expect(detail).to_contain_text("Set by you for this transaction only (never overwritten)")
    expect(needs_badge(page)).to_have_text("0")
    settled(page, "#tx-list")

    # A note on one transaction.
    note = tx_row(page, "tx-rent").get_by_label("Note")
    note.fill("December rent")
    note.press("Tab")
    expect(page.locator("#toast")).to_contain_text("Note saved")
    page.reload()
    expect(tx_row(page, "tx-rent").get_by_label("Note")).to_have_value("December rent")
    screenshot("categorized")


def test_needs_a_category_filter(live_server, page, screenshot, fake_plaid):
    arrange_bank(fake_plaid)
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()

    page.get_by_role("link", name="Needs a category").click()
    expect(page.locator("tr.tx-row")).to_have_count(4)
    expect(page.get_by_role("link", name="Needs a category")).to_have_attribute("aria-pressed", "true")
    tx_row(page, "tx-cafe").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name="Dining out").click()
    just_this_one(page)
    expect(page.locator("tr.tx-row")).to_have_count(3)  # categorized rows leave the filtered list
    expect(needs_badge(page)).to_have_text("3")
    screenshot("filtered")

    page.get_by_role("link", name="Needs a category").click()
    expect(page.locator("tr.tx-row")).to_have_count(5)


def test_categories_tab_adds_and_renames(live_server, page, screenshot):
    page.goto(live_server + "/categories")
    rows = page.locator("#categories-table tbody tr")
    expect(rows.first.get_by_label("Name")).to_have_value("Paycheck")
    screenshot("start")

    page.get_by_label("New category name").fill("Pets")
    page.get_by_label("New category name").press("Enter")
    expect(page.locator("#saved")).to_have_text("Saved")
    expect(page.locator('#categories-table input[value="Pets"]')).to_have_count(1)
    settled(page, "#categories-table")

    page.get_by_label("New category name").fill("Bonus")
    page.get_by_label("New category type").select_option("income")
    expect(page.locator("#categories-table tr.table-light").get_by_label("Category group")).to_be_disabled()
    page.get_by_role("button", name="Add").click()
    bonus = page.locator('#categories-table tbody tr').filter(has=page.locator('input[value="Bonus"]'))
    expect(bonus.get_by_label("Type")).to_have_value("income")
    settled(page, "#categories-table")

    rent = page.locator('#categories-table input[value="Rent"]')
    rent.fill("Housing")
    rent.press("Tab")
    housing = page.locator('#categories-table tbody tr').filter(has=page.locator('input[value="Housing"]'))
    expect(housing.get_by_label("Type")).to_have_value("spending")
    expect(housing.get_by_label("Category group")).to_have_value(re.compile(r"\d+"))  # still in Needs
    settled(page, "#categories-table")

    groceries = page.locator('#categories-table input[value="Groceries"]')
    groceries.fill("housing")
    groceries.press("Tab")
    expect(page.get_by_role("alert")).to_have_text("A category with that name already exists (it may be archived).")
    expect(page.locator('#categories-table input[value="Groceries"]')).to_have_count(1)  # the old name is back
    screenshot("rename-rejected")

    page.goto(live_server + "/categories")
    expect(page.locator('#categories-table input[value="Housing"]')).to_have_count(1)
    expect(page.locator('#categories-table input[value="Pets"]')).to_have_count(1)
