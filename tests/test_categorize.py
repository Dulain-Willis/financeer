"""Categorizing transactions on the Transactions page: the dropdown, adding a
category from it, notes, Plaid's suggestion and the "Needs a category" filter.

The app's clock is fixed at 2026-12-15 (tests/conftest.py).
"""
import json
import re

from tests.actions import category_id, group_id, picker, set_category, set_note
from tests.html import row, rows


def synced(client, fake_plaid, *transactions):
    for transaction_id, fields in transactions:
        fake_plaid.add(transaction_id, **fields)
    client.post("/sync")


def listed(client, query="month=2026-12"):
    return client.get(f"/transactions?{query}").text


def toast(response) -> str:
    return json.loads(response.headers["HX-Trigger"])["showToast"]["message"]


CAFE = ("tx-cafe", dict(date="2026-12-05", amount="12.84", name="CORNER CAFE", merchant_name="Corner Cafe",
                        category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_COFFEE"))
GROCER = ("tx-grocer", dict(date="2026-12-06", amount="52.10", name="GROCER 0042", merchant_name="Grocer",
                            category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_GROCERIES"))


def test_a_transaction_starts_without_a_category(client, fake_plaid):
    synced(client, fake_plaid, CAFE)

    cafe = row(listed(client), "tx-cafe")
    assert cafe["category"] == "Choose a category..."
    assert cafe["category source"] == "No category yet"


def test_picking_a_category_sets_it_on_that_transaction_and_it_persists(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER)

    response = set_category(client, "tx-grocer", "Groceries")

    assert response.status_code == 200
    assert toast(response) == "Groceries set on Grocer"
    assert row(response.text, "tx-grocer")["category"] == "Groceries"  # the list fragment, updated
    html = listed(client)  # a fresh page load
    assert row(html, "tx-grocer")["category"] == "Groceries"
    assert row(html, "tx-grocer")["category source"] == "Set by you for this transaction only (never overwritten)"
    assert row(html, "tx-cafe")["category"] == "Choose a category..."


def test_a_category_can_be_changed_again(client, fake_plaid):
    synced(client, fake_plaid, GROCER)
    set_category(client, "tx-grocer", "Groceries")
    set_category(client, "tx-grocer", "Shopping")

    assert row(listed(client), "tx-grocer")["category"] == "Shopping"


def test_picking_without_htmx_returns_to_the_page(client, fake_plaid):
    synced(client, fake_plaid, GROCER)

    response = client.post("/transactions/tx-grocer/category?month=2026-12",
                           data={"category_id": category_id(client, "Groceries")}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/transactions?month=2026-12"


def test_an_unknown_transaction_or_category_is_rejected(client, fake_plaid):
    synced(client, fake_plaid, GROCER)

    assert client.post("/transactions/nope/category",
                       data={"category_id": category_id(client, "Groceries")}).status_code == 404
    assert client.post("/transactions/tx-grocer/category", data={"category_id": 9999}).status_code == 404


def test_the_dropdown_lists_starter_categories_by_income_and_spending_group(client):
    sections = [(s["label"], [c["name"] for c in s["categories"]]) for s in picker(client)["sections"]]

    assert sections == [
        ("Income", ["Paycheck", "Other income"]),
        ("Needs", ["Rent", "Groceries", "Utilities", "Transportation", "Medical"]),
        ("Wants", ["Dining out", "Shopping", "Entertainment"]),
        ("No group", ["Gifts"]),
    ]
    assert [g["name"] for g in picker(client)["groups"]] == ["Needs", "Wants"]


def test_a_category_added_from_the_dropdown_is_used_and_selectable(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER)

    response = client.post("/transactions/tx-cafe/new-category", headers={"HX-Request": "true"}, data={
        "name": "  Coffee ", "type": "spending", "group_id": group_id(client, "Wants")})

    assert response.status_code == 200
    assert toast(response) == "Coffee set on Corner Cafe"
    assert row(listed(client), "tx-cafe")["category"] == "Coffee"
    wants = next(s for s in picker(client)["sections"] if s["label"] == "Wants")
    assert [c["name"] for c in wants["categories"]][-1] == "Coffee"
    set_category(client, "tx-grocer", "Coffee")  # immediately selectable for another transaction
    assert row(listed(client), "tx-grocer")["category"] == "Coffee"


def test_an_income_category_added_from_the_dropdown_has_no_group(client, fake_plaid):
    synced(client, fake_plaid, ("tx-gift", dict(date="2026-12-07", amount="-50", name="GIFT FROM AUNT")))

    client.post("/transactions/tx-gift/new-category", data={
        "name": "Gifts received", "type": "income", "group_id": group_id(client, "Needs")})

    income = next(s for s in picker(client)["sections"] if s["label"] == "Income")
    assert [c["name"] for c in income["categories"]] == ["Paycheck", "Other income", "Gifts received"]
    assert row(listed(client), "tx-gift")["category"] == "Gifts received"


def test_adding_a_category_without_a_group_lists_it_under_no_group(client, fake_plaid):
    synced(client, fake_plaid, CAFE)

    client.post("/transactions/tx-cafe/new-category",
                data={"name": "Pets", "type": "spending", "group_id": ""})

    no_group = next(s for s in picker(client)["sections"] if s["label"] == "No group")
    assert [c["name"] for c in no_group["categories"]] == ["Gifts", "Pets"]


def test_adding_a_category_needs_a_new_name(client, fake_plaid):
    synced(client, fake_plaid, CAFE)
    before = picker(client)

    blank = client.post("/transactions/tx-cafe/new-category", data={"name": " ", "type": "spending"})
    taken = client.post("/transactions/tx-cafe/new-category", data={"name": "groceries", "type": "spending"})

    assert (blank.status_code, blank.text) == (422, "Enter a name.")
    assert (taken.status_code, taken.text) == (422, "A category with that name already exists (it may be archived).")
    assert picker(client) == before
    assert row(listed(client), "tx-cafe")["category"] == "Choose a category..."


def test_a_note_can_be_added_to_one_transaction(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER)

    response = set_note(client, "tx-cafe", "  coffee with Sam ")

    assert response.status_code == 200
    assert toast(response) == "Note saved"
    html = listed(client)
    assert row(html, "tx-cafe")["note"] == "coffee with Sam"
    assert row(html, "tx-grocer")["note"] == ""
    set_note(client, "tx-cafe", "")
    assert row(listed(client), "tx-cafe")["note"] == ""


def test_adding_a_category_for_an_unknown_transaction_adds_nothing(client):
    before = picker(client)
    assert client.post("/transactions/nope/new-category", data={"name": "Pets", "type": "spending"}).status_code == 404
    assert picker(client) == before


def test_a_note_on_an_unknown_transaction_is_rejected(client):
    assert client.post("/transactions/nope/note", data={"note": "x"}).status_code == 404


def needs_count(html: str) -> int:
    return int(re.search(r'data-field="needs-count">(\d+)<', html).group(1))


def test_needs_a_category_counts_uncategorized_posted_transactions_in_the_month(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER,
           ("tx-pend", dict(date="2026-12-14", amount="9", name="KIOSK", pending=True)),
           ("tx-nov", dict(date="2026-11-20", amount="9", name="NOVEMBER THING")))

    assert needs_count(listed(client)) == 2  # the pending one and November's don't count
    set_category(client, "tx-grocer", "Groceries")
    assert needs_count(listed(client)) == 1
    assert needs_count(listed(client, "month=2026-11")) == 1


def test_needs_a_category_filter_lists_only_those_transactions(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER,
           ("tx-pend", dict(date="2026-12-14", amount="9", name="KIOSK", pending=True)))
    set_category(client, "tx-grocer", "Groceries")

    html = listed(client, "month=2026-12&needs=1")
    assert [r["id"] for r in rows(html) if "date" in r] == ["tx-cafe"]
    assert 'aria-pressed="true"' in html

    set_category(client, "tx-cafe", "Dining out")
    assert "Nothing needs a category in this month." in listed(client, "month=2026-12&needs=1")


def test_picking_from_the_filtered_list_keeps_the_filter(client, fake_plaid):
    synced(client, fake_plaid, CAFE, GROCER)

    response = client.post("/transactions/tx-grocer/category?month=2026-12&needs=1",
                           data={"category_id": category_id(client, "Groceries")}, headers={"HX-Request": "true"})

    assert [r["id"] for r in rows(response.text) if "date" in r] == ["tx-cafe"]
    assert needs_count(response.text) == 1


def test_plaids_suggestion_is_offered_but_still_needs_a_category(client, fake_plaid):
    synced(client, fake_plaid, GROCER)

    html = listed(client)
    assert row(html, "tx-grocer")["Plaid's suggested category"] == "Food and drink > Groceries"
    assert row(html, "tx-grocer")["suggestion choice"] == "Use Groceries"
    assert row(html, "tx-grocer")["category"] == "Choose a category..."
    assert needs_count(html) == 1


def test_choosing_plaids_suggestion_confirms_it(client, fake_plaid):
    synced(client, fake_plaid, GROCER)

    response = client.post("/transactions/tx-grocer/suggestion", headers={"HX-Request": "true"})

    assert toast(response) == "Groceries set on Grocer"
    html = listed(client)
    assert row(html, "tx-grocer")["category"] == "Groceries"
    assert row(html, "tx-grocer")["category source"] == "Set by you for this transaction only (never overwritten)"
    assert needs_count(html) == 0


def test_a_suggestion_with_no_matching_category_offers_to_add_it(client, fake_plaid):
    synced(client, fake_plaid, CAFE,
           ("tx-pay", dict(date="2026-12-01", amount="-2000", name="PAYROLL ACME",
                           category="INCOME", category_detail="INCOME_WAGES")))
    assert row(listed(client), "tx-cafe")["suggestion choice"] == "Add and use Coffee"

    client.post("/transactions/tx-cafe/suggestion")
    client.post("/transactions/tx-pay/suggestion")

    html = listed(client)
    assert row(html, "tx-cafe")["category"] == "Coffee"
    assert row(html, "tx-pay")["category"] == "Wages"
    sections = {s["label"]: [c["name"] for c in s["categories"]] for s in picker(client)["sections"]}
    assert sections["No group"] == ["Gifts", "Coffee"]
    assert sections["Income"] == ["Paycheck", "Other income", "Wages"]


def test_a_transaction_without_a_suggestion_offers_no_choice(client, fake_plaid):
    synced(client, fake_plaid, ("tx-x", dict(date="2026-12-03", amount="5", name="MYSTERY")))

    assert "suggestion choice" not in row(listed(client), "tx-x")
    assert client.post("/transactions/tx-x/suggestion").status_code == 404
