"""Browser check: the Budget page and setting Category budgets on the Categories page."""
from playwright.sync_api import expect

from tests.actions import set_category
from tests.test_browser_groups import category_row
from tests.test_browser_categorize import settled


def budget_row(page, name):
    return page.locator("main tbody tr").filter(has=page.get_by_text(name, exact=True))


def test_budget_page(live_server, page, screenshot, client, fake_plaid):
    for plaid_id, day, amount, name, category in [
        ("pay", "2026-12-01", "-2850", "ACME PAYROLL", "Paycheck"),
        ("rent", "2026-12-01", "1450", "LANDLORD", "Rent"),
        ("food", "2026-12-04", "412.34", "MARKET", "Groceries"),
        ("cafe", "2026-12-06", "136", "CAFE", "Dining out"),
        ("shoes", "2026-12-02", "120", "SHOE STORE", "Shopping"),
        ("refund", "2026-12-08", "-45", "SHOE STORE REFUND", "Shopping"),
        ("trip", "2026-12-09", "900", "AIRLINE", "Entertainment"),
        ("a", "2026-12-10", "100.05", "SHOP A", None),
        ("b", "2026-12-11", "30.50", "SHOP B", None),
        ("nov", "2026-11-12", "80", "MARKET", "Groceries"),
        ("oct", "2026-10-30", "5", "SHOP", "Groceries"),  # history starts in October: November is a full month
    ]:
        fake_plaid.add(plaid_id, date=day, amount=amount, name=name)
    fake_plaid.add("pending", date="2026-12-14", amount="70", name="PENDING SHOP", pending=True)
    client.post("/sync")
    for plaid_id, category in [("pay", "Paycheck"), ("rent", "Rent"), ("food", "Groceries"),
                               ("cafe", "Dining out"), ("shoes", "Shopping"), ("refund", "Shopping"),
                               ("trip", "Entertainment"), ("nov", "Groceries")]:
        set_category(client, plaid_id, category)

    # Budgets are set in the Monthly budget column of the Categories table.
    page.goto(live_server + "/categories")
    for name, amount in [("Rent", "1450"), ("Groceries", "400"), ("Dining out", "150"), ("Shopping", "120")]:
        field = category_row(page, name).get_by_label("Monthly budget")
        field.fill(amount)
        field.press("Tab")
        expect(category_row(page, name).get_by_label("Monthly budget")).to_have_value(f"{amount}.00")
        settled(page, "#categories-table")
    expect(category_row(page, "Paycheck")).to_contain_text("not budgeted")
    expect(page.get_by_text("Changing a Category budget applies from December 2026 onward.")).to_be_visible()
    screenshot("categories-budgets")

    # The app opens on the Budget page.
    page.goto(live_server)
    expect(page.get_by_role("heading", name="Budget")).to_be_visible()
    expect(page.locator(".money-card").nth(0)).to_contain_text("$2,850.00")
    expect(page.locator(".money-card").nth(1)).to_contain_text("$3,103.89")  # refund lowers it; no category: out
    expect(page.get_by_text("1 pending transaction not counted in any total.")).to_be_visible()
    groceries = budget_row(page, "Groceries")
    expect(groceries.get_by_text("over budget")).to_be_visible()
    expect(groceries).to_contain_text("Over by $12.34")
    expect(groceries.locator(".progress-bar")).to_have_class("progress-bar bar-over")
    expect(budget_row(page, "Shopping")).to_contain_text("$75.00")
    expect(budget_row(page, "Dining out").locator(".progress-bar")).to_have_class("progress-bar bar-warn")
    entertainment = budget_row(page, "Entertainment")  # no budget: spending only
    expect(entertainment).to_contain_text("$900.00")
    expect(entertainment.locator(".progress")).to_have_count(0)
    expect(entertainment.get_by_text("over budget")).to_have_count(0)
    screenshot("december")

    # Past months keep their budgets; changing one now does not touch them.
    page.get_by_label("Month").select_option(label="November 2026")
    expect(page).to_have_url(live_server + "/?month=2026-11")
    expect(budget_row(page, "Groceries")).to_contain_text("$80.00")
    expect(page.get_by_role("link", name="need a category")).to_have_count(0)
    screenshot("november")

    page.goto(live_server)
    link = page.get_by_role("link", name="2 transactions ($130.55) need a category")
    expect(link).to_be_visible()
    link.click()
    expect(page).to_have_url(live_server + "/transactions?month=2026-12&needs=1")
    expect(page.locator("#tx-list tbody tr[data-row]:not(.detail)")).to_have_count(2)
