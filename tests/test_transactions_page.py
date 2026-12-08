"""The Transactions page: month picker, rows and expanded details.

The app's clock is fixed at 2026-12-15 (tests/conftest.py).
"""
import re

from tests.html import row, rows


def synced(client, fake_plaid, *transactions):
    for transaction_id, fields in transactions:
        fake_plaid.add(transaction_id, **fields)
    client.post("/sync")


def month_options(html):
    select = re.search(r'<select name="month".*?</select>', html, re.S).group(0)
    return [(value, " ".join(label.split()), bool(selected))
            for value, selected, label in re.findall(r'<option value="([^"]+)"( selected)?>(.*?)</option>', select, re.S)]


def test_month_picker_offers_only_full_months_and_the_current_month(client, fake_plaid):
    # History starts mid-September, so September is not a full month.
    synced(client, fake_plaid,
           ("tx-sep", dict(date="2026-09-09", amount="5", name="OLD")),
           ("tx-oct", dict(date="2026-10-02", amount="5", name="OCT")),
           ("tx-dec", dict(date="2026-12-14", amount="5", name="NOW")))

    assert month_options(client.get("/transactions").text) == [
        ("2026-12", "December 2026", True),  # the in-progress month, shown by default
        ("2026-11", "November 2026", False),
        ("2026-10", "October 2026", False),
    ]


def test_history_starting_on_the_first_counts_that_month_as_full(client, fake_plaid):
    synced(client, fake_plaid, ("tx-nov", dict(date="2026-11-01", amount="5", name="FIRST")))

    assert [v for v, _, _ in month_options(client.get("/transactions").text)] == ["2026-12", "2026-11"]


def test_before_any_sync_only_the_current_month_is_offered(client):
    html = client.get("/transactions").text
    assert month_options(html) == [("2026-12", "December 2026", True)]
    assert "No transactions yet" in html


def test_current_month_lists_its_transactions_live_newest_first(client, fake_plaid):
    synced(client, fake_plaid,
           ("tx-1", dict(date="2026-12-01", amount="3", name="ONE")),
           ("tx-2", dict(date="2026-12-14", amount="4", name="TWO", pending=True)),
           ("tx-old", dict(date="2026-11-30", amount="5", name="OLD")))

    assert [r["id"] for r in rows(client.get("/transactions").text)] == ["tx-2", "tx-1"]


def test_amounts_are_exact(client, fake_plaid):
    synced(client, fake_plaid,
           ("tx-a", dict(date="2026-12-01", amount="0.1", name="A")),
           ("tx-b", dict(date="2026-12-02", amount="1234567.89", name="B")),
           ("tx-c", dict(date="2026-12-03", amount="-45", name="C")))

    html = client.get("/transactions?month=2026-12").text
    assert [row(html, i)["amount"] for i in ("tx-a", "tx-b", "tx-c")] == [
        "-$0.10", "-$1,234,567.89", "+$45.00"]


def test_expanded_row_shows_plaids_details(client, fake_plaid):
    synced(client, fake_plaid, ("tx-cafe", dict(
        date="2026-12-05", authorized_date="2026-12-03", amount="12.84",
        name="CORNER CAFE", merchant_name="Corner Cafe",
        original_description="SQ *CORNER CAFE 0412 SPRINGFIELD",
        category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_COFFEE",
        payment_channel="in store")))

    details = row(client.get("/transactions?month=2026-12").text, "tx-cafe")
    assert details["Original bank description"] == "SQ *CORNER CAFE 0412 SPRINGFIELD"
    assert details["Matching key"] == "Corner Cafe"
    assert details["Plaid's suggested category"] == "Food and drink > Coffee"
    assert details["Payment channel"] == "in store"
    assert details["Authorized date"] == "Dec 3"


def test_expanded_row_hides_empty_fields(client, fake_plaid):
    synced(client, fake_plaid, ("tx-zelle", dict(
        date="2026-12-05", authorized_date="2026-12-05", amount="1450",
        name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO", payment_channel=None)))

    details = row(client.get("/transactions?month=2026-12").text, "tx-zelle")
    assert details["Original bank description"] == "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO"
    assert details["Matching key"] == "JANE DOE PAYMENT ID ZELLE PAYMENT TO"
    for hidden in ("Plaid's suggested category", "Payment channel", "Authorized date"):
        assert hidden not in details  # absent, or the same as the posted date


def test_matching_key_drops_words_with_digits_so_payments_group(client, fake_plaid):
    # Fake values shaped like the owner's real payroll, Zelle and Venmo descriptions.
    synced(client, fake_plaid,
           ("pay-1", dict(date="2026-12-01", amount="-2000", name="PAYROLL ACME CO PPD7731 ID 4412 ACH CREDIT")),
           ("pay-2", dict(date="2026-12-12", amount="-2000", name="PAYROLL ACME CO PPD8810 ID 9915 ACH CREDIT")),
           ("zel-1", dict(date="2026-12-02", amount="40", name="SAM LEE PAYMENT ID 7Q2Z ZELLE PAYMENT TO")),
           ("ven-1", dict(date="2026-12-03", amount="15", name="Venmo",
                          original_description="PAYMENT VENMO 1029384 SAM LEE PAYMENT")))

    html = client.get("/transactions?month=2026-12").text
    assert row(html, "pay-1")["Matching key"] == row(html, "pay-2")["Matching key"] == "PAYROLL ACME CO ID ACH CREDIT"
    assert row(html, "zel-1")["Matching key"] == "SAM LEE PAYMENT ID ZELLE PAYMENT TO"
    assert row(html, "ven-1")["Matching key"] == "Venmo"
    assert "1 other transaction shares it" in html
