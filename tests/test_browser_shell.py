"""Browser check: the app opens on Budget and the navigation reaches every page."""
from playwright.sync_api import expect


def test_navigation_reaches_every_page(live_server, page, screenshot):
    page.goto(live_server)
    expect(page.get_by_role("heading", level=1)).to_have_text("Budget")

    nav = page.get_by_role("navigation")
    names = [link.get_attribute("aria-label") or link.inner_text()
             for link in nav.locator(".nav-link").all()]
    assert names == ["Budget", "Transactions", "Funds", "Categories", "Settings"]
    expect(nav.get_by_role("link", name="Budget")).to_have_attribute("aria-current", "page")
    screenshot("budget")

    for name in ["Transactions", "Funds", "Categories", "Settings"]:
        nav.get_by_role("link", name=name).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(name)
        expect(nav.get_by_role("link", name=name)).to_have_attribute("aria-current", "page")
        screenshot(name.lower())

    nav.get_by_role("link", name="Budget").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Budget")
