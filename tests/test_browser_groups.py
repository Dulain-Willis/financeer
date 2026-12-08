"""Browser check: Category groups, "+ New group", archiving, restoring and deleting."""
from playwright.sync_api import expect

from tests.test_browser_categorize import just_this_one, settled, tx_row


def category_row(page, name):
    return page.locator("#categories-table tbody tr").filter(has=page.locator(f'input[value="{name}"]'))


def test_new_group_archive_restore_and_delete(live_server, page, screenshot, fake_plaid):
    fake_plaid.add("tx-power", date="2026-12-03", amount="40", name="CITY POWER")
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    tx_row(page, "tx-power").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name="Utilities").click()
    just_this_one(page)
    expect(tx_row(page, "tx-power").locator(".cat-btn")).to_have_text("Utilities")

    page.goto(live_server + "/categories")
    expect(page.get_by_role("link", name="Groups")).to_have_css("color", "rgb(33, 37, 41)")  # inactive tab: black
    expect(category_row(page, "Utilities").get_by_role("button", name="Archive")).to_be_visible()
    expect(category_row(page, "Gifts").get_by_role("button", name="Delete")).to_be_visible()
    screenshot("categories-tab")

    # "+ New group" in a row's group dropdown; x goes back without saving.
    shopping = category_row(page, "Shopping")
    shopping.get_by_label("Category group").select_option(label="+ New group")
    expect(shopping.get_by_placeholder("New group name")).to_be_focused()
    shopping.get_by_role("button", name="Cancel new group").click()
    expect(shopping.get_by_label("Category group").locator("option:checked")).to_have_text("Wants")
    expect(shopping.get_by_label("Category group")).to_be_visible()
    gifts = category_row(page, "Gifts")
    gifts.get_by_label("Category group").select_option(label="+ New group")
    gifts.get_by_placeholder("New group name").fill("Giving")
    screenshot("new-group-inline")
    gifts.get_by_role("button", name="Add").click()
    expect(page.locator("#saved")).to_have_text("Saved")
    expect(category_row(page, "Gifts").get_by_label("Category group").locator("option:checked")).to_have_text("Giving")
    settled(page, "#categories-table")

    # A new category with a new group, from the add row.
    page.get_by_label("New category name").fill("Gym")
    add_row = page.locator("#categories-table tr.table-light")
    add_row.get_by_label("Category group").select_option(label="+ New group")
    add_row.get_by_placeholder("New group name").fill("Health")
    add_row.get_by_placeholder("New group name").press("Enter")
    expect(category_row(page, "Gym").get_by_label("Category group").locator("option:checked")).to_have_text("Health")
    settled(page, "#categories-table")

    # Delete needs a second click.
    delete = category_row(page, "Gym").get_by_role("button", name="Delete")
    delete.click()
    expect(category_row(page, "Gym").get_by_role("button", name="Really delete?")).to_be_visible()
    screenshot("delete-armed")
    category_row(page, "Gym").get_by_role("button", name="Really delete?").click()
    expect(category_row(page, "Gym")).to_have_count(0)
    settled(page, "#categories-table")

    # Archive, then restore from the Archived list.
    category_row(page, "Utilities").get_by_role("button", name="Archive").click()
    expect(category_row(page, "Utilities")).to_have_count(0)
    settled(page, "#categories-table")
    page.get_by_role("button", name="Archived (1)").click()
    archived = page.locator("#archived-list")
    expect(archived.get_by_role("button", name="Restore Utilities")).to_be_visible()
    page.wait_for_function("!document.querySelector('#archived-list.collapsing')")
    screenshot("archived-list")

    page.goto(live_server + "/transactions")
    expect(tx_row(page, "tx-power").locator(".cat-btn")).to_have_text("Utilities")  # past transactions keep it
    tx_row(page, "tx-power").locator(".cat-btn").click()
    expect(page.locator(".cat-pop").get_by_role("option", name="Utilities")).to_have_count(0)
    page.keyboard.press("Escape")

    page.goto(live_server + "/categories")
    page.get_by_role("button", name="Archived (1)").click()
    page.get_by_role("button", name="Restore Utilities").click()
    expect(page.locator("#archived-list")).to_contain_text("No archived categories.")
    expect(category_row(page, "Utilities")).to_have_count(1)


def test_groups_tab(live_server, page, screenshot):
    page.goto(live_server + "/categories")
    page.get_by_role("link", name="Groups").click()
    expect(page).to_have_url(live_server + "/categories/groups")
    items = page.locator("#groups-list li[data-row]")
    expect(items.get_by_label("Group name")).to_have_count(2)
    screenshot("start")

    page.get_by_label("New group name").fill("Savings")
    page.get_by_label("New group name").press("Enter")
    expect(page.locator('#groups-list input[value="Savings"]')).to_have_count(1)
    expect(page.locator("#saved")).to_have_text("Saved")
    settled(page, "#groups-list")

    page.get_by_label("New group name").fill("needs")
    page.get_by_label("New group name").press("Enter")
    expect(page.get_by_role("alert")).to_have_text("A group with that name already exists.")
    settled(page, "#groups-list")

    wants = page.locator('#groups-list input[value="Wants"]')
    wants.fill("Nice to have")
    wants.press("Tab")
    expect(page.locator('#groups-list input[value="Nice to have"]')).to_have_count(1)
    settled(page, "#groups-list")

    nice = page.locator("#groups-list li").filter(has=page.locator('input[value="Nice to have"]'))
    nice.get_by_role("button", name="Remove").click()
    expect(nice.get_by_role("button", name="Sure?")).to_be_visible()
    screenshot("remove-armed")
    nice.get_by_role("button", name="Sure?").click()
    expect(page.locator('#groups-list input[value="Nice to have"]')).to_have_count(0)
    screenshot("removed")

    page.get_by_role("link", name="Categories", exact=True).last.click()
    dining = category_row(page, "Dining out")
    expect(dining.get_by_label("Category group").locator("option:checked")).to_have_text("No group")

    page.get_by_role("link", name="Saved categorizations").click()
    expect(page.locator("main")).to_contain_text("No saved categorizations.")
    screenshot("saved-tab")


def test_new_group_from_a_transaction(live_server, page, screenshot, fake_plaid):
    fake_plaid.add("tx-gym", date="2026-12-03", amount="30", name="CITY GYM")
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()

    tx_row(page, "tx-gym").locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("button", name="+ Add category").click()
    form = page.locator(".cat-pop")
    form.get_by_label("Category name").fill("Gym")
    expect(form.get_by_label("Category group").locator("option:checked")).to_have_text("No group")
    form.get_by_label("Category group").select_option(label="+ New group")
    form.get_by_role("button", name="Add and use").click()
    expect(form.get_by_role("alert")).to_have_text("Enter a name for the new group.")
    form.get_by_label("New group name").fill("Health")
    screenshot("new-group")
    form.get_by_role("button", name="Add and use").click()
    just_this_one(page)
    expect(tx_row(page, "tx-gym").locator(".cat-btn")).to_have_text("Gym")

    tx_row(page, "tx-gym").locator(".cat-btn").click()
    expect(page.locator(".cat-pop .lbl")).to_have_text(["Income", "Needs", "Wants", "Health", "No group"])
