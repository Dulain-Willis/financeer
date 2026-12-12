"""Browser check: refunds and recategorizing past a Fund target ask first (ticket #29)."""
import itertools
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN, NOW

SHOTS = Path("/home/dulain/projects/financeer-wt/notes/shots/t29")


@pytest.fixture
def app(db_path, fake_plaid):
    """The clock moves on a second with every reading, so each step happens after the one before."""
    ticks = itertools.count()
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=lambda: NOW + timedelta(seconds=next(ticks)))


def keep(path: Path) -> None:
    """Also keep the screenshot with the ticket's notes, to compare with the mockups."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, SHOTS / path.name)


def tx_row(page, plaid_id):
    return page.locator(f'tr.tx-row[data-row="{plaid_id}"]')


def pick(page, plaid_id, category):
    """Choose `category` in the transaction's dropdown, for just this one."""
    tx_row(page, plaid_id).locator(".cat-btn").click()
    page.locator(".cat-pop").get_by_role("option", name=category).click()
    scope = page.locator("#scope-modal")
    scope.get_by_role("button", name="Apply").click()
    expect(scope).not_to_be_visible()


def car(page):
    page.goto(page.url.split("/transactions")[0] + "/funds")
    row = page.locator("#funds-list tbody tr").filter(has=page.get_by_text("Car", exact=True))
    return row.locator("[data-field=balance]").inner_text(), row.locator("[data-field=target]").inner_text()


def test_a_refund_and_a_recategorized_charge_ask_before_going_past_the_target(live_server, page, screenshot,
                                                                               fake_plaid):
    fake_plaid.set_checking_balance("3000.00")
    fake_plaid.add("repair", date="2026-12-15", amount="200", name="JOES AUTO REPAIR", merchant_name="Joe's Auto",
                   category="TRANSPORTATION", category_detail="TRANSPORTATION_GAS")
    page.request.post(live_server + "/sync")
    page.request.post(live_server + "/funds", form={"name": "Car", "target": "1000", "start": "1000"})
    page.goto(live_server + "/transactions")
    pick(page, "repair", "Car")  # Car: $800
    expect(tx_row(page, "repair").locator(".cat-btn")).to_have_text("Car")
    fund_id = page.request.get(live_server + "/funds").text().split('data-row="fund-')[1].split('"')[0]
    page.request.post(f"{live_server}/funds/{fund_id}/contribute", form={"amount": "200"})  # full again
    fake_plaid.add("refund", date="2026-12-15", amount="-150", name="AUTOZONE REFUND", merchant_name="AutoZone")
    fake_plaid.add("refund2", date="2026-12-15", amount="-100", name="TIRE SHOP REFUND", merchant_name="Tire Shop")
    page.request.post(live_server + "/sync")
    page.goto(live_server + "/transactions")
    question = page.locator("#fund-question-modal")

    # A refund into the full Fund: the question first. Cancel changes nothing.
    pick(page, "refund", "Car")
    expect(question.get_by_role("heading")).to_have_text("That would go past Car’s target")
    expect(question).to_contain_text("Car has $1,000.00 and its target is $1,000.00. This would make it $1,150.00.")
    expect(page.locator("#fund-question-modal.show")).to_be_visible()
    page.wait_for_timeout(400)  # let the modal finish fading in
    keep(screenshot("refund-question"))
    question.get_by_role("button", name="Cancel").click()
    expect(question).to_be_hidden()
    expect(tx_row(page, "refund").locator(".cat-btn")).to_have_text("Choose a category...")

    # Keep Car at its target: the refund is in Car, the rest stays in Available.
    pick(page, "refund", "Car")
    question.get_by_role("button", name="Keep Car at $1,000.00 (the other $150.00 stays in Available)").click()
    expect(question).to_be_hidden()
    expect(page.locator(".modal-backdrop")).to_have_count(0)
    expect(tx_row(page, "refund").locator(".cat-btn")).to_have_text("Car")
    expect(page.locator("#toast")).to_contain_text("Car set on AutoZone")
    assert car(page) == ("$1,000.00", "$1,000.00")

    # Raise the target: the whole refund goes into Car.
    page.goto(live_server + "/transactions")
    pick(page, "refund2", "Car")
    question.get_by_role("button", name="Raise target to $1,100.00").click()
    expect(tx_row(page, "refund2").locator(".cat-btn")).to_have_text("Car")
    assert car(page) == ("$1,100.00", "$1,100.00")

    # Moving the charge out of Car with Plaid's suggestion asks too.
    page.goto(live_server + "/transactions")
    tx_row(page, "repair").get_by_role("button", name="Show details").click()
    page.locator("#detail-repair").get_by_role("button", name="Add and use Gas").click()
    expect(question.get_by_role("heading")).to_have_text("That would go past Car’s target")
    expect(question).to_contain_text("This would make it $1,300.00.")
    page.mouse.move(0, 0)  # not hovering a button
    page.wait_for_timeout(400)
    keep(screenshot("move-out-question"))
    question.get_by_role("button", name="Keep Car at $1,100.00 (the other $200.00 stays in Available)").click()
    expect(tx_row(page, "repair").locator(".cat-btn")).to_have_text("Gas")
    page.locator("#toast .toast-close").click()
    keep(screenshot("transactions-after"))
    assert car(page) == ("$1,100.00", "$1,100.00")
    keep(screenshot("funds-after"))
