"""Spending from a Fund: transactions categorized into a Fund (ticket #26).

A transaction in a Fund lowers (a refund raises) its Current fund balance,
pending ones included. On the Budget page Fund spending counts in Money out,
never in a budget bar or the Spending budget card.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
from tests.actions import category_id, picker, set_category
from tests.html import row, rows
from tests.test_fund_contributions import balance, cards, checking, contribute, new_fund
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)

HX = {"HX-Request": "true"}


def test_the_picker_lists_funds_in_their_own_section_without_archived_ones(client, fake_plaid):
    new_fund(client, "Car", "1000")
    new_fund(client, "Christmas", "500")
    old = new_fund(client, "Vacation", "2000")
    client.post(f"/funds/{old}/archive")

    sections = picker(client)["sections"]

    assert sections[-1]["label"] == "Funds"
    assert [c["name"] for c in sections[-1]["categories"]] == ["Car", "Christmas"]
    others = [c["name"] for s in sections[:-1] for c in s["categories"]]
    assert not {"Car", "Christmas", "Vacation"} & set(others)


def a_fund_with(client, fake_plaid, name="Car", target="1000", amount="600") -> int:
    """Checking holds $2,000 and the Fund `name` has `amount` in it."""
    checking(client, fake_plaid, "2000.00")
    fund = new_fund(client, name, target)
    contribute(client, fund, amount)
    return fund


def test_a_posted_transaction_in_a_fund_lowers_it(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="250", name="JOES AUTO REPAIR")
    client.post("/sync")

    set_category(client, "repair", "Car")

    assert balance(client, "Car") == "$350.00"
    assert cards(client)["in-funds"] == "$350.00"


def test_a_pending_transaction_in_a_fund_lowers_it_and_stops_when_the_bank_drops_it(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("hold", date="2026-12-14", amount="80", name="TIRE SHOP", pending=True)
    client.post("/sync")

    set_category(client, "hold", "Car")
    assert balance(client, "Car") == "$520.00"

    fake_plaid.remove("hold")
    client.post("/sync")
    assert balance(client, "Car") == "$600.00"


def test_a_refund_into_a_fund_raises_it(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="250", name="JOES AUTO REPAIR")
    fake_plaid.add("refund", date="2026-12-12", amount="-40", name="JOES AUTO REFUND")
    client.post("/sync")

    set_category(client, "repair", "Car")
    set_category(client, "refund", "Car")

    assert balance(client, "Car") == "$390.00"


def test_a_saved_categorization_can_point_at_a_fund_and_categorizes_future_transactions(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("oil-1", date="2026-12-02", amount="60", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    client.post("/sync")

    client.post("/transactions/oil-1/category", headers=HX,
                data={"category_id": category_id(client, "Car"), "scope": "all"})
    fake_plaid.add("oil-2", date="2026-12-13", amount="70", name="JIFFY LUBE 5678", merchant_name="Jiffy Lube")
    client.post("/sync")

    assert row(client.get("/transactions?month=2026-12").text, "oil-2")["category"] == "Car"
    assert balance(client, "Car") == "$470.00"


def test_money_out_includes_fund_spending_and_says_how_much_but_budgets_do_not(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    for plaid_id, day, amount, name in [("food", "2026-12-04", "100", "MARKET"),
                                        ("repair", "2026-12-10", "250", "JOES AUTO REPAIR"),
                                        ("refund", "2026-12-12", "-40", "JOES AUTO REFUND")]:
        fake_plaid.add(plaid_id, date=day, amount=amount, name=name)
    fake_plaid.add("hold", date="2026-12-14", amount="80", name="TIRE SHOP", pending=True)
    client.post("/sync")
    client.post(f"/categories/{category_id(client, 'Groceries')}/budget", data={"budget": "400"}, headers=HX)
    for plaid_id, name in [("food", "Groceries"), ("repair", "Car"), ("refund", "Car"), ("hold", "Car")]:
        set_category(client, plaid_id, name)

    html = client.get("/").text

    totals = row(html, "totals")
    assert totals["money-out"] == "$310.00"  # $100 groceries + $250 repair - $40 refund; pending left out
    assert totals["from-funds"] == "includes $210.00 spent from funds"
    assert totals["money-in"] == "$0.00"
    assert (totals["budget-spent"], totals["budget-planned"]) == ("$100.00", "$400.00")
    assert row(html, "group-Needs")["spent"] == "$100.00"
    assert "Car" not in [r.get("name") for r in rows(html) if r["id"].startswith(("category-", "group-"))]
    assert "need a category" not in html


def test_no_from_funds_line_without_fund_spending(client, fake_plaid):
    fake_plaid.add("food", date="2026-12-04", amount="100", name="MARKET")
    client.post("/sync")
    set_category(client, "food", "Groceries")

    assert "from-funds" not in row(client.get("/").text, "totals")
