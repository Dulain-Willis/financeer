"""Browser check: Refresh now reads the Checking balance; the Budget page shows the three cards."""
from pathlib import Path

from playwright.sync_api import expect

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t21")


def shot(page, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)


def test_checking_balance_cards(live_server, page, screenshot, fake_plaid):
    for plaid_id, day, amount, name in [
        ("pay", "2026-12-01", "-2850", "ACME PAYROLL"),
        ("rent", "2026-12-01", "1450", "LANDLORD"),
        ("oct", "2026-10-30", "5", "SHOP"),  # history starts in October: November is a full month
    ]:
        fake_plaid.add(plaid_id, date=day, amount=amount, name=name)
    fake_plaid.set_checking_balance("4210.55")
    page.set_viewport_size({"width": 1400, "height": 900})

    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.get_by_text("Last synced Dec 15, 9:30 AM")).to_be_visible()
    page.get_by_role("link", name="Budget").first.click()

    cards = page.locator('[data-row="balance"]')
    expect(cards.locator('[data-field="checking"]')).to_have_text("$4,210.55")
    expect(cards.locator('[data-field="as-of"]')).to_have_text("as of Dec 15, 9:30 AM")
    expect(cards.locator('[data-field="in-funds"]')).to_have_text("$0.00")
    expect(cards.locator('[data-field="available"]')).to_have_text("$4,210.55")
    # The three cards sit side by side above Money in / Money out, all the same height.
    boxes = [cards.locator(".card").nth(i).bounding_box() for i in range(3)]
    assert len({round(b["y"]) for b in boxes}) == 1
    assert len({round(b["height"]) for b in boxes}) == 1
    totals = page.locator("[data-row=totals] .card").first.bounding_box()
    assert boxes[0]["y"] + boxes[0]["height"] < totals["y"]
    shot(page, "1-budget-current-month")

    # A failed sync keeps the last good balance.
    fake_plaid.set_checking_balance("10.00")
    fake_plaid.fail_next_balance()
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.get_by_text("The last sync failed.")).to_be_visible()
    page.goto(live_server + "/")
    expect(cards.locator('[data-field="checking"]')).to_have_text("$4,210.55")

    # Past months show no Checking or Available.
    page.get_by_label("Month").select_option(label="November 2026")
    expect(page.get_by_label("Month")).to_have_value("2026-11")
    expect(page.locator('[data-row="balance"]')).to_have_count(0)
    shot(page, "2-budget-past-month")

    # Available below $0 is red.
    fake_plaid.set_checking_balance("-25.10")
    page.goto(live_server + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    page.goto(live_server + "/")
    available = cards.locator('[data-field="available"]')
    expect(available).to_have_text("-$25.10")
    expect(available).to_have_css("color", "rgb(220, 53, 69)")
    shot(page, "3-budget-available-negative")
