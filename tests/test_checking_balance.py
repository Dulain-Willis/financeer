"""The Checking balance: read from the bank on every sync and shown on the Budget page.

The fake bank's checking balance is Plaid's `available` balance, in dollars.
"""
from datetime import datetime

from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row


def cards(client, month=None):
    return row(client.get("/" + (f"?month={month}" if month else "")).text, "balance")


def test_after_a_sync_the_budget_page_shows_the_checking_balance_with_its_as_of_time(client, fake_plaid):
    fake_plaid.add("cafe", date="2026-12-03", amount="12.50", name="CAFE")
    fake_plaid.set_checking_balance("4210.55")

    client.post("/sync")

    shown = cards(client)
    assert shown["checking"] == "$4,210.55"
    assert shown["as-of"] == "as of Dec 15, 9:30 AM"


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def test_a_failed_sync_keeps_the_previous_balance_and_its_as_of_time(db_path, fake_plaid):
    clock = Clock(datetime(2026, 12, 14, 7, 5))
    with TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                               clock=clock)) as client:
        fake_plaid.set_checking_balance("4210.55")
        client.post("/sync")
        clock.now = datetime(2026, 12, 15, 9, 30)
        fake_plaid.set_checking_balance("3000.00")

        fake_plaid.fail_next_sync("INSTITUTION_DOWN")
        client.post("/sync")
        after_transactions_failed = cards(client)
        fake_plaid.fail_next_balance()
        client.post("/sync")
        after_balance_failed = cards(client)
        fake_plaid.expire_login()
        client.post("/sync")
        after_login_expired = cards(client)

    for shown in (after_transactions_failed, after_balance_failed, after_login_expired):
        assert (shown["checking"], shown["as-of"]) == ("$4,210.55", "as of Dec 14, 7:05 AM")


def test_a_failed_balance_read_saves_none_of_the_sync(client, fake_plaid):
    fake_plaid.set_checking_balance("100.00")
    fake_plaid.add("cafe", date="2026-12-03", amount="12.50", name="CAFE")
    fake_plaid.fail_next_balance()

    client.post("/sync")

    assert "CAFE" not in client.get("/transactions").text
    assert "Checking" not in client.get("/").text
    client.post("/sync")
    assert "CAFE" in client.get("/transactions").text


def test_in_funds_is_zero_and_available_equals_checking(client, fake_plaid):
    fake_plaid.set_checking_balance("4210.55")
    client.post("/sync")

    shown = cards(client)

    assert shown["in-funds"] == "$0.00"
    assert shown["available"] == "$4,210.55"


def test_available_below_zero_is_red(client, fake_plaid):
    fake_plaid.set_checking_balance("-25.10")
    client.post("/sync")

    html = client.get("/").text

    assert cards(client)["available"] == "-$25.10"
    assert 'class="num neg-num" data-field="available"' in html


def test_past_months_do_not_show_the_balance_cards(client, fake_plaid):
    fake_plaid.add("oct", date="2026-10-31", amount="12.50", name="CAFE")  # November is a full month
    fake_plaid.set_checking_balance("4210.55")
    client.post("/sync")

    html = client.get("/?month=2026-11").text

    assert 'data-row="balance"' not in html
    assert 'data-field="checking"' not in html and 'data-field="available"' not in html
    assert "Past month: Checking and Available only show for today." in html


def test_no_cards_before_the_first_balance_is_read(client, fake_plaid):
    fake_plaid.add("cafe", date="2026-12-03", amount="12.50", name="CAFE")
    client.post("/sync")  # the bank reports no checking account

    assert 'data-row="balance"' not in client.get("/").text


def test_the_navbar_is_unchanged(client, fake_plaid):
    before = client.get("/").text
    fake_plaid.set_checking_balance("4210.55")
    client.post("/sync")
    after = client.get("/").text

    def navbar(html):
        return html[html.index("<nav"):html.index("</nav>")]

    assert navbar(after) == navbar(before)
    assert "4,210.55" not in navbar(after)
