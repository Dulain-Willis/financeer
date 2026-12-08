"""The Budget page (the home page): one month's spending against Category budgets.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.actions import category_id, set_category
from tests.conftest import FAKE_ACCESS_TOKEN, NOW
from tests.html import row, rows

HX = {"HX-Request": "true"}


def bank(client, fake_plaid, transactions):
    """Sync the given (plaid_id, date, amount, name, category or None) and categorize them."""
    for plaid_id, day, amount, name, _ in transactions:
        fake_plaid.add(plaid_id, date=day, amount=amount, name=name)
    client.post("/sync")
    for plaid_id, _, _, _, category in transactions:
        if category:
            set_category(client, plaid_id, category)


def set_budget(client, name, amount):
    return client.post(f"/categories/{category_id(client, name)}/budget", data={"budget": amount}, headers=HX)


def budget_page(client, month=None):
    return client.get("/" + (f"?month={month}" if month else "")).text


def category_line(html, client, name):
    return row(html, f"category-{category_id(client, name)}")


def test_spend_per_category_group_totals_and_money_in_and_out(client, fake_plaid):
    bank(client, fake_plaid, [
        ("pay", "2026-12-01", "-2850", "ACME PAYROLL", "Paycheck"),
        ("rent", "2026-12-01", "1450", "LANDLORD", "Rent"),
        ("food-1", "2026-12-04", "82.40", "MARKET 1", "Groceries"),
        ("food-2", "2026-12-09", "17.60", "MARKET 2", "Groceries"),
        ("cafe", "2026-12-06", "12.50", "CAFE", "Dining out"),
        ("gift", "2026-12-07", "30", "GIFT SHOP", "Gifts"),
        ("nov", "2026-11-20", "99", "MARKET 3", "Groceries"),  # another month
    ])
    fake_plaid.add("pending", date="2026-12-14", amount="500", name="BIG PENDING", pending=True)
    fake_plaid.add("pending-in", date="2026-12-14", amount="-700", name="PENDING DEPOSIT", pending=True)
    client.post("/sync")
    set_category(client, "pending", "Groceries")
    set_category(client, "pending-in", "Paycheck")

    html = budget_page(client)

    assert category_line(html, client, "Groceries")["spent"] == "$100.00"
    assert category_line(html, client, "Rent")["spent"] == "$1,450.00"
    assert category_line(html, client, "Utilities")["spent"] == "$0.00"
    assert row(html, "group-Needs")["spent"] == "$1,550.00"
    assert row(html, "group-Wants")["spent"] == "$12.50"
    assert row(html, "group-No group")["spent"] == "$30.00"
    totals = row(html, "totals")
    assert totals["money-in"] == "$2,850.00"
    assert totals["money-out"] == "$1,592.50"
    assert totals["pending"] == "2 pending transactions not counted in any total."
    # Groups in group order, "No group" last; Income categories are not listed.
    assert [r["name"] for r in rows(html) if r["id"].startswith("group-")] == ["Needs", "Wants", "No group"]
    assert "Paycheck" not in [r.get("name") for r in rows(html)]


def test_a_refund_into_a_spending_category_reduces_its_total(client, fake_plaid):
    bank(client, fake_plaid, [
        ("shoes", "2026-12-02", "120", "SHOE STORE", "Shopping"),
        ("refund", "2026-12-08", "-45", "SHOE STORE REFUND", "Shopping"),
    ])

    html = budget_page(client)

    assert category_line(html, client, "Shopping")["spent"] == "$75.00"
    assert row(html, "group-Wants")["spent"] == "$75.00"
    assert row(html, "totals")["money-out"] == "$75.00"
    assert row(html, "totals")["money-in"] == "$0.00"  # a refund is not income


def test_money_with_no_category_counts_in_and_out_by_direction(client, fake_plaid):
    bank(client, fake_plaid, [
        ("venmo-in", "2026-12-03", "-60", "VENMO CASHOUT", None),
        ("atm", "2026-12-05", "40", "ATM WITHDRAWAL", None),
        ("pay", "2026-12-01", "-1000", "ACME PAYROLL", "Paycheck"),
    ])

    totals = row(budget_page(client), "totals")

    assert (totals["money-in"], totals["money-out"]) == ("$1,060.00", "$40.00")


def test_the_need_a_category_message_counts_posted_transactions_and_links_to_the_filtered_list(client, fake_plaid):
    bank(client, fake_plaid, [
        ("a", "2026-12-03", "100.05", "SHOP A", None),
        ("b", "2026-12-04", "20.50", "SHOP B", None),
        ("c", "2026-12-05", "-10", "SOMEONE PAID ME", None),
        ("d", "2026-12-06", "5", "SHOP D", "Groceries"),
        ("old", "2026-11-01", "7", "SHOP OLD", None),  # November is a full month
    ])
    fake_plaid.add("p", date="2026-12-14", amount="3", name="PENDING SHOP", pending=True)
    client.post("/sync")

    html = budget_page(client)

    assert row(html, "needs")["message"] == "3 transactions ($130.55) need a category"
    assert 'href="/transactions?month=2026-12&amp;needs=1"' in html
    assert row(budget_page(client, "2026-11"), "needs")["message"] == "1 transaction ($7.00) needs a category"
    listed = [r["id"] for r in rows(client.get("/transactions?month=2026-12&needs=1").text) if r["id"] in "abcdp"]
    assert sorted(listed) == ["a", "b", "c"]


def test_no_message_when_nothing_needs_a_category(client, fake_plaid):
    bank(client, fake_plaid, [("d", "2026-12-06", "5", "SHOP D", "Groceries")])
    assert "need a category" not in budget_page(client)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock(NOW)


@pytest.fixture
def client_on_clock(db_path, fake_plaid, clock):
    """A client whose "now" the test can move."""
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)
    with TestClient(app) as c:
        yield c


def test_a_category_budget_is_set_on_the_categories_page(client, fake_plaid):
    bank(client, fake_plaid, [("food", "2026-12-04", "100", "MARKET", "Groceries")])

    response = set_budget(client, "Groceries", "400")

    assert response.status_code == 200
    assert row(response.text, f"category-{category_id(client, 'Groceries')}")["budget"] == "400.00"
    line = category_line(budget_page(client), client, "Groceries")
    assert (line["planned"], line["status"]) == ("$400.00", "$300.00 left")


def test_changing_a_category_budget_changes_the_current_and_future_months_only(client_on_clock, clock, fake_plaid):
    client = client_on_clock
    bank(client, fake_plaid, [
        ("oct", "2026-10-01", "100", "MARKET 1", "Groceries"),
        ("nov", "2026-11-04", "100", "MARKET 2", "Groceries"),
        ("dec", "2026-12-04", "100", "MARKET 3", "Groceries"),
    ])
    clock.now = datetime(2026, 11, 10, 9, 0)  # in November ...
    set_budget(client, "Groceries", "400")
    clock.now = datetime(2026, 12, 15, 9, 0)  # ... then in December
    set_budget(client, "Groceries", "250.50")

    planned = {m: category_line(budget_page(client, m), client, "Groceries")["planned"]
               for m in ("2026-10", "2026-11", "2026-12")}

    assert planned == {"2026-10": "—", "2026-11": "$400.00", "2026-12": "$250.50"}
    clock.now = datetime(2027, 1, 3, 9, 0)  # a later month keeps the newest amount
    assert category_line(budget_page(client, "2027-01"), client, "Groceries")["planned"] == "$250.50"
    page = client.get("/categories").text
    assert row(page, f"category-{category_id(client, 'Groceries')}")["budget"] == "250.50"
    assert "Changing a Category budget applies from January 2027 onward." in page


def test_a_category_without_a_budget_shows_spending_only(client, fake_plaid):
    bank(client, fake_plaid, [
        ("trip", "2026-12-04", "900", "AIRLINE", "Entertainment"),
        ("cafe", "2026-12-05", "20", "CAFE", "Dining out"),
    ])
    set_budget(client, "Dining out", "150")

    html = budget_page(client)

    trip = category_line(html, client, "Entertainment")
    assert (trip["spent"], trip["planned"], trip["status"]) == ("$900.00", "—", "No budget")
    assert "bar" not in trip and "badge" not in trip
    # The trip adds to the group's spending but does not push Wants over its budget.
    wants = row(html, "group-Wants")
    assert (wants["spent"], wants["planned"], wants["status"]) == ("$920.00", "$150.00", "$130.00 left")
    assert "over budget" not in html and "Over by" not in html
    assert (row(html, "totals")["budget-spent"], row(html, "totals")["budget-planned"]) == ("$20.00", "$150.00")


def test_spending_past_a_budget_is_over_budget(client, fake_plaid):
    bank(client, fake_plaid, [("food", "2026-12-04", "412.34", "MARKET", "Groceries")])
    set_budget(client, "Groceries", "400")
    set_budget(client, "Rent", "1450")

    html = budget_page(client)

    groceries = category_line(html, client, "Groceries")
    assert (groceries["badge"], groceries["status"]) == ("over budget", "Over by $12.34")
    assert 'class="progress-bar bar-over"' in html
    assert row(html, "group-Needs")["status"] == "$1,437.66 left"
    assert "badge" not in category_line(html, client, "Rent")


def test_an_archived_category_shows_only_in_months_where_it_has_spending(client, fake_plaid):
    bank(client, fake_plaid, [("gift", "2026-11-01", "30", "GIFT SHOP", "Gifts")])
    gifts = category_id(client, "Gifts")
    client.post(f"/categories/{gifts}/archive")

    assert row(budget_page(client, "2026-11"), f"category-{gifts}")["spent"] == "$30.00"
    assert f'data-row="category-{gifts}"' not in budget_page(client, "2026-12")
    assert 'data-row="group-No group"' not in budget_page(client, "2026-12")  # empty groups are hidden


def test_budget_amounts_are_checked(client):
    for bad in ("abc", "-5", "1.234"):
        response = set_budget(client, "Groceries", bad)
        assert response.status_code == 422
        assert "Enter an amount like 250 or 12.50." in response.text
    assert set_budget(client, "Paycheck", "100").status_code == 422  # Income categories have no budget


def test_emptying_a_budget_removes_it(client, fake_plaid):
    bank(client, fake_plaid, [("food", "2026-12-04", "10", "MARKET", "Groceries")])
    set_budget(client, "Groceries", "400")
    set_budget(client, "Groceries", "")

    assert category_line(budget_page(client), client, "Groceries")["planned"] == "—"


def test_income_categories_are_not_budgeted_and_switching_to_income_clears_the_budget(client):
    groceries = category_id(client, "Groceries")
    set_budget(client, "Groceries", "400")
    page = client.get("/categories").text
    assert row(page, f"category-{category_id(client, 'Paycheck')}")["budget"] == "not budgeted"

    client.post(f"/categories/{groceries}", data={"name": "Groceries", "type": "income", "group_id": ""})
    client.post(f"/categories/{groceries}", data={"name": "Groceries", "type": "spending", "group_id": ""})

    assert row(client.get("/categories").text, f"category-{groceries}")["budget"] == ""


def test_a_new_category_can_be_added_with_a_budget(client):
    client.post("/categories", data={"name": "Gym", "type": "spending", "group_id": "", "budget": "35"})
    assert row(client.get("/categories").text, f"category-{category_id(client, 'Gym')}")["budget"] == "35.00"

    rejected = client.post("/categories", headers=HX,
                           data={"name": "Pets", "type": "spending", "group_id": "", "budget": "x"})
    assert rejected.status_code == 422
    assert "Pets" not in [r.get("name") for r in rows(client.get("/categories").text)]


def test_the_month_picker_offers_full_months_and_the_current_one(client, fake_plaid):
    bank(client, fake_plaid, [("a", "2026-09-14", "5", "SHOP", None), ("b", "2026-12-01", "5", "SHOP", None)])

    html = budget_page(client)

    offered = re.findall(r'<option value="(\d{4}-\d\d)"', html)
    assert offered == ["2026-12", "2026-11", "2026-10"]  # September started mid-month
    assert '<option value="2026-12" selected>December 2026</option>' in html


def test_an_archived_categorys_budget_stops_counting_from_its_archive_month(client_on_clock, clock, fake_plaid):
    client = client_on_clock
    bank(client, fake_plaid, [("oct", "2026-10-01", "40", "GIFT SHOP 1", "Gifts"),
                              ("dec", "2026-12-04", "10", "GIFT SHOP 2", "Gifts"),
                              ("groc", "2026-12-05", "60", "MARKET", "Groceries")])
    clock.now = datetime(2026, 10, 10, 9, 0)
    set_budget(client, "Gifts", "50")
    set_budget(client, "Groceries", "100")
    clock.now = datetime(2026, 11, 20, 9, 0)  # archived in November
    gifts = category_id(client, "Gifts")
    client.post(f"/categories/{gifts}/archive")
    clock.now = datetime(2026, 12, 15, 9, 0)

    october, december = budget_page(client, "2026-10"), budget_page(client, "2026-12")

    assert row(october, f"category-{gifts}")["planned"] == "$50.00"  # past months keep it
    assert row(october, "totals")["budget-planned"] == "$150.00"
    assert f'data-row="category-{gifts}"' not in budget_page(client, "2026-11")  # no spending there
    assert row(december, f"category-{gifts}")["spent"] == "$10.00"
    assert row(december, f"category-{gifts}")["planned"] == "—"
    assert row(december, "totals")["budget-planned"] == "$100.00"


@pytest.mark.parametrize("month", ["2026-09", "2026-08", "2031-01", "nonsense"])
def test_a_month_that_is_not_offered_shows_the_current_month(client, fake_plaid, month):
    """History starts mid-September: September is partial, August and 2031 have no history."""
    bank(client, fake_plaid, [("a", "2026-09-14", "5", "SHOP", None), ("b", "2026-12-03", "7", "SHOP", None)])

    budget = budget_page(client, month)
    listed = client.get(f"/transactions?month={month}").text

    assert '<option value="2026-12" selected>December 2026</option>' in budget
    assert row(budget, "needs")["message"] == "1 transaction ($7.00) needs a category"
    assert '<option value="2026-12" selected>December 2026</option>' in listed
    assert [r["id"] for r in rows(listed)] == ["b"]


def test_a_new_income_category_with_a_budget_is_refused_whole(client):
    rejected = client.post("/categories", headers=HX,
                           data={"name": "Bonus", "type": "income", "group_id": "", "budget": "100"})

    assert rejected.status_code == 422
    assert "Only Spending categories have a budget." in rejected.text
    assert "Bonus" not in [r.get("name") for r in rows(client.get("/categories").text)]
