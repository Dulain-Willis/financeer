"""Sync: transactions arrive from (fake) Plaid and show on the Transactions page."""
import pytest

from tests.html import row, rows
from tests.actions import set_category, set_note


def refresh(client):
    response = client.post("/sync", follow_redirects=False)
    assert response.status_code == 303
    return response


def listed(client, month):
    return client.get(f"/transactions?month={month}").text


def test_refresh_now_imports_all_history(client, fake_plaid):
    fake_plaid.add("tx-cafe", date="2026-11-03", amount="12.34",
                   name="CORNER CAFE 4411", merchant_name="Corner Cafe")
    fake_plaid.add("tx-pay", date="2026-10-01", amount="-2850",
                   name="PAYROLL ACME CO 99812 ACH CREDIT")

    refresh(client)

    assert [(r["id"], r["date"], r["name"], r["amount"]) for r in rows(listed(client, "2026-11"))] == [
        ("tx-cafe", "Nov 3", "Corner Cafe", "-$12.34"),
    ]
    assert row(listed(client, "2026-10"), "tx-pay")["amount"] == "+$2,850.00"


def test_modified_and_removed_transactions_are_applied_without_duplicates(client, fake_plaid):
    fake_plaid.add("tx-a", date="2026-11-01", amount="12.34", name="CORNER CAFE 4411")
    fake_plaid.add("tx-b", date="2026-11-04", amount="40", name="HARDWARE STORE")
    fake_plaid.add("tx-c", date="2026-11-05", amount="9.99", name="STREAMING CO")
    refresh(client)

    fake_plaid.modify("tx-a", amount="13.50", name="CORNER CAFE 4411 TIP")
    fake_plaid.remove("tx-b")
    fake_plaid.add("tx-d", date="2026-11-06", amount="-100", name="REFUND SHOP")
    refresh(client)
    refresh(client)  # nothing new: syncing again changes nothing

    assert [(r["id"], r["name"], r["amount"]) for r in rows(listed(client, "2026-11"))] == [
        ("tx-d", "REFUND SHOP", "+$100.00"),
        ("tx-c", "STREAMING CO", "-$9.99"),
        ("tx-a", "CORNER CAFE 4411 TIP", "-$13.50"),
    ]


def test_each_sync_asks_only_for_changes_since_the_last_one(client, fake_plaid):
    fake_plaid.add("tx-a", date="2026-11-01", amount="12.34", name="CORNER CAFE 4411")
    refresh(client)
    fake_plaid.add("tx-b", date="2026-11-04", amount="1", name="GUM")
    refresh(client)

    first_cursor = fake_plaid.sync_calls[0][1]
    second_cursor = fake_plaid.sync_calls[1][1]
    assert first_cursor == ""  # the first sync asks for all history
    assert second_cursor != ""  # later syncs continue from the stored cursor
    assert {r["id"] for r in rows(listed(client, "2026-11"))} == {"tx-a", "tx-b"}


def test_pending_transaction_shows_greyed_and_marked_pending(client, fake_plaid):
    fake_plaid.add("tx-p", date="2026-12-12", amount="23.10", name="GROCER 0042",
                   merchant_name="Grocer", pending=True)
    refresh(client)

    html = listed(client, "2026-12")
    assert row(html, "tx-p")["status"] == "pending"
    assert 'class="tx-row tx-pending" data-row="tx-p"' in html


def test_posted_transaction_replaces_pending_and_keeps_its_category(client, fake_plaid):
    fake_plaid.add("tx-p", date="2026-12-12", amount="23.10", name="GROCER 0042",
                   merchant_name="Grocer", pending=True)
    refresh(client)
    set_category(client, "tx-p", "Groceries")  # a pending transaction can be categorized
    set_note(client, "tx-p", "weekly shop")

    fake_plaid.post("tx-p", "tx-posted", date="2026-12-13", amount="24.60")
    refresh(client)

    [posted] = [r for r in rows(listed(client, "2026-12")) if r["id"].startswith("tx-")]  # not Recent changes
    assert posted["id"] == "tx-posted"
    assert "status" not in posted  # no longer pending
    assert (posted["amount"], posted["category"], posted["note"]) == ("-$24.60", "Groceries", "weekly shop")


@pytest.mark.parametrize("failure,message", [
    ("ITEM_LOGIN_REQUIRED", "Your bank login has expired"),
    ("INSTITUTION_DOWN", "The bank is not responding"),
    ("NETWORK", "Could not reach Plaid"),
])
def test_failed_sync_shows_a_message_and_keeps_existing_data(client, fake_plaid, failure, message):
    fake_plaid.add("tx-a", date="2026-11-01", amount="12.34", name="CORNER CAFE 4411")
    refresh(client)
    before = rows(listed(client, "2026-11"))

    fake_plaid.modify("tx-a", amount="99")
    fake_plaid.add("tx-b", date="2026-11-04", amount="1", name="GUM")
    fake_plaid.fail_next_sync(failure)
    refresh(client)

    html = listed(client, "2026-11")
    assert "The last sync failed." in html and message in html
    assert "Your existing transactions are unchanged." in html
    assert rows(html) == before


def test_next_successful_sync_clears_the_message_and_catches_up(client, fake_plaid):
    fake_plaid.add("tx-a", date="2026-11-01", amount="12.34", name="CORNER CAFE 4411")
    fake_plaid.fail_next_sync("ITEM_LOGIN_REQUIRED")
    refresh(client)
    assert rows(listed(client, "2026-11")) == []

    refresh(client)

    html = listed(client, "2026-11")
    assert "The last sync failed." not in html
    assert [r["id"] for r in rows(html)] == ["tx-a"]
    assert "Last synced Dec 15, 9:30 AM" in html


def test_refresh_now_goes_back_to_the_month_it_was_pressed_on(client, fake_plaid):
    assert refresh_from(client, "2026-12").headers["location"] == "/transactions?month=2026-12"
    assert refresh_from(client, "2026-12&needs=1").headers["location"] == "/transactions?month=2026-12%26needs%3D1"


def refresh_from(client, month):
    return client.post("/sync", params={"month": month}, follow_redirects=False)
