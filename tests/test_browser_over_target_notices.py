"""Browser check: the "over a target without you" banner, both answers (ticket #30)."""
import shutil
from pathlib import Path

from playwright.sync_api import expect

from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)
from tests.test_fund_past_target_changes import app  # noqa: F401  (a clock that ticks on every reading)

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t30")


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def test_over_a_target_without_you_banner(live_server, page, screenshot, fake_plaid):
    # Car is full ($1,000 of $1,000). Refunds from AutoZone are saved to go into Car;
    # the nightly sync brings a $200 one with nobody there.
    fake_plaid.set_checking_balance("2000.00")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "1000"})
    car = page.request.get(live_server + "/funds").text().split('data-row="fund-')[1].split('"')[0]
    fake_plaid.add("r1", date="2026-12-01", amount="-10", name="AUTOZONE REFUND", merchant_name="AutoZone")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/transactions/r1/category",
                      form={"category_id": car, "scope": "all", "past_target": "fit"})
    fake_plaid.add("r2", date="2026-12-09", amount="-200", name="AUTOZONE REFUND", merchant_name="AutoZone")
    page.request.post(live_server + "/sync")

    page.goto(live_server + "/funds")
    banner = page.locator("#notices [data-row^=notice-target-]")
    expect(banner).to_have_count(1)
    expect(banner).to_contain_text("A $200.00 refund went into Car, which was already at its $1,000.00 target.")
    expect(banner).to_contain_text("Car is kept at $1,000.00 and the $200.00 is in Available until you choose.")
    car_row = page.locator(f'[data-row="fund-{car}"]')
    expect(car_row.locator('[data-field="balance"]')).to_have_text("$1,000.00")
    # Right under the navbar, full width; the buttons stay on one line.
    nav_box, banner_box = page.locator("nav.navbar").bounding_box(), banner.bounding_box()
    assert abs(banner_box["y"] - (nav_box["y"] + nav_box["height"])) < 1
    assert banner_box["width"] == nav_box["width"]
    for name in ["Keep it in Available", "Raise target to $1,200.00"]:
        box = banner.get_by_role("button", name=name).bounding_box()
        assert box["height"] < 40, name
    keep(screenshot("banner-funds"))
    page.set_viewport_size({"width": 800, "height": 700})
    keep(screenshot("banner-narrow"))
    page.set_viewport_size({"width": 1280, "height": 720})

    # Keep it in Available: the banner goes, nothing moves.
    banner.get_by_role("button", name="Keep it in Available").click()
    expect(banner).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("Kept Car at $1,000.00; the $200.00 stays in Available.")
    keep(screenshot("kept"))
    page.reload()
    expect(banner).to_have_count(0)

    # Another refund later: a new banner, on every page. Raise the target this time.
    fake_plaid.add("r3", date="2026-12-11", amount="-50", name="AUTOZONE REFUND", merchant_name="AutoZone")
    page.request.post(live_server + "/sync")
    page.goto(live_server + "/")
    expect(banner).to_contain_text("A $50.00 refund went into Car")
    keep(screenshot("banner-budget"))
    page.goto(live_server + "/funds")
    banner.get_by_role("button", name="Raise target to $1,050.00").click()
    expect(page.locator("#toast")).to_contain_text("Car’s target is now $1,050.00.")
    expect(banner).to_have_count(0)
    # The page reloaded: Car's numbers are fresh.
    expect(car_row.locator('[data-field="balance"]')).to_have_text("$1,050.00")
    expect(car_row.locator('[data-field="target"]')).to_contain_text("$1,050.00")
    keep(screenshot("raised"))
