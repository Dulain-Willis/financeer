"""Browser check: a charge from an earlier month put in a Fund asks "Pay from
this month's <Fund> money" or "Just label it" (Dec 2026, after #41)."""
from datetime import datetime

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.test_browser_fund_overspend import pick, shown, tx_row
from tests.test_daily import Clock


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 12, 9, 0))


@pytest.fixture
def app(db_path, fake_plaid, clock):
    """The live server's app, on a clock the test moves."""
    fake_plaid.set_checking_balance("4000.00")
    fake_plaid.add("rent", date="2026-09-01", amount="1200", name="RENT")  # history from September 1
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)


def birthdays(page, live_server, clock, start="100") -> str:
    """Fund "Birthdays" created on December 12 with `start` in it. Returns its id."""
    page.request.post(live_server + "/sync")
    clock.now = datetime(2026, 12, 12, 10, 0)
    page.request.post(live_server + "/funds", form={"name": "Birthdays", "target": "1000", "start": start})
    page.goto(live_server + "/funds")
    clock.now = datetime(2026, 12, 12, 11, 0)
    return page.locator('tr[data-row^="fund-"]').get_attribute("data-row").removeprefix("fund-")


def fund_balance(page, live_server, fund_id):
    page.goto(live_server + "/funds")
    return page.locator(f'[data-row="fund-{fund_id}"] [data-field="balance"]')


def an_october_charge(fake_plaid, amount="21.67"):
    fake_plaid.add("toys", date="2026-10-20", amount=amount, name="TOY STORE", merchant_name="Toy Store")


def test_pay_for_one_earlier_charge_after_ok_waits_for_a_choice_and_cancel(live_server, page, screenshot, fake_plaid,
                                                                             clock):
    an_october_charge(fake_plaid)
    fund_id = birthdays(page, live_server, clock)
    page.goto(live_server + "/transactions?month=2026-10")

    pick(page, "toys", "Birthdays")
    popup = page.locator("#dialog")
    expect(popup.locator(".modal-title")).to_have_text("This charge is from October")
    ok = popup.get_by_role("button", name="OK, categorize as Birthdays")
    expect(ok).to_be_disabled()
    shown(page, popup)
    screenshot("earlier-month-popup")

    # Cancel changes nothing.
    popup.get_by_role("button", name="Cancel").click()
    expect(popup).not_to_be_visible()
    expect(tx_row(page, "toys").locator(".cat-btn")).to_have_text("Choose a category...")

    pick(page, "toys", "Birthdays")
    expect(ok).to_be_disabled()
    popup.get_by_label("Pay from this month’s Birthdays money").check()
    expect(ok).to_be_enabled()
    ok.click()
    expect(popup).not_to_be_visible()
    expect(tx_row(page, "toys").locator(".cat-btn")).to_have_text("Birthdays")
    expect(page.locator(".modal-backdrop")).to_have_count(0)

    expect(fund_balance(page, live_server, fund_id)).to_have_text("$78.33")


def test_just_label_leaves_the_fund_unchanged(live_server, page, screenshot, fake_plaid, clock):
    an_october_charge(fake_plaid)
    fund_id = birthdays(page, live_server, clock)
    page.goto(live_server + "/transactions?month=2026-10")

    pick(page, "toys", "Birthdays")
    popup = page.locator("#dialog")
    popup.get_by_label("Just label it").check()
    popup.get_by_role("button", name="OK, categorize as Birthdays").click()

    expect(popup).not_to_be_visible()
    expect(tx_row(page, "toys").locator(".cat-btn")).to_have_text("Birthdays")
    expect(fund_balance(page, live_server, fund_id)).to_have_text("$100.00")
    page.locator(f'[data-row="fund-{fund_id}"] [data-action="menu"]').click()
    page.locator(f'[data-row="fund-{fund_id}"] [data-action="history"]').click()
    expect(page.locator("#dialog")).to_contain_text("Labelled only: $21.67 stays October spending")


def test_also_apply_asks_once_and_and_more_shows_the_whole_list(live_server, page, screenshot, fake_plaid, clock):
    days = ["2026-09-03", "2026-09-28", "2026-10-05", "2026-10-20", "2026-11-02", "2026-11-15", "2026-11-30",
            "2026-12-02", "2026-12-08"]
    for n, day in enumerate(days, 1):
        fake_plaid.add(f"toys-{n}", date=day, amount="10", name="TOY STORE", merchant_name="Toy Store")
    fund_id = birthdays(page, live_server, clock, start="20")
    page.goto(live_server + "/transactions")

    pick(page, "toys-9", "Birthdays", scope="Also apply to the 8 others like it")
    popup = page.locator("#dialog")
    expect(popup.locator(".modal-title")).to_have_text("7 of these 9 charges are from earlier months")
    expect(popup).to_contain_text("The 2 from December come out of Birthdays as usual.")
    charges = popup.locator('[data-row^="earlier-toys"]')
    expect(charges.filter(visible=True)).to_have_count(3)
    shown(page, popup)
    screenshot("earlier-month-batch")
    popup.get_by_role("button", name="and 4 more").click()
    expect(charges.filter(visible=True)).to_have_count(7)
    screenshot("earlier-month-batch-all")
    popup.get_by_label("Just label them").check()
    popup.get_by_role("button", name="OK, categorize as Birthdays").click()

    expect(popup).not_to_be_visible()
    expect(tx_row(page, "toys-8").locator(".cat-btn")).to_have_text("Birthdays")
    expect(fund_balance(page, live_server, fund_id)).to_have_text("$0.00")  # December's two: $20


def test_answering_the_notice_for_a_charge_a_sync_put_in_the_fund(live_server, page, screenshot, fake_plaid, clock):
    fake_plaid.add("toys-dec", date="2026-12-05", amount="10", name="TOY STORE", merchant_name="Toy Store")
    fund_id = birthdays(page, live_server, clock)
    page.goto(live_server + "/transactions")
    pick(page, "toys-dec", "Birthdays", scope="Also apply to future ones like it")
    expect(tx_row(page, "toys-dec").locator(".cat-btn")).to_have_text("Birthdays")
    fake_plaid.add("toys-nov", date="2026-11-30", amount="21.67", name="TOY STORE", merchant_name="Toy Store")
    page.request.post(live_server + "/sync")

    page.goto(live_server + "/funds")
    banner = page.locator('[data-row^="notice-earlier-"]')
    expect(banner).to_contain_text("A November charge was put in Birthdays while you weren’t here.")
    screenshot("earlier-month-notice")
    banner.get_by_role("button", name="Decide").click()
    dialog = page.locator("#dialog")
    expect(dialog.locator(".modal-title")).to_have_text("This charge is from November")
    ok = dialog.get_by_role("button", name="OK")
    expect(ok).to_be_disabled()
    dialog.get_by_label("Pay from this month’s Birthdays money").check()
    shown(page, dialog)
    screenshot("earlier-month-notice-dialog")
    ok.click()

    expect(page.locator("#toast")).to_contain_text("Paid it from Birthdays.")
    expect(page.locator('[data-row^="notice-earlier-"]')).to_have_count(0)
    expect(page.locator(f'[data-row="fund-{fund_id}"] [data-field="balance"]')).to_have_text("$68.33")
