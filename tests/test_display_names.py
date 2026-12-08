"""Display names: a nickname for a matching key, set from a transaction's
expanded row and shown on every transaction with that key.

The app's clock is fixed at 2026-12-15 (tests/conftest.py). Amounts given to
FakePlaid use Plaid's sign: positive is money out.
"""
import json

from tests.actions import category_id
from tests.html import row, rows

# Fake values shaped like the owner's real Zelle descriptions and a merchant.
ZELLE_1 = ("zel-1", dict(date="2026-12-02", amount="1450", name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO"))
ZELLE_2 = ("zel-2", dict(date="2026-11-01", amount="1450", name="JANE DOE PAYMENT ID 70456 ZELLE PAYMENT TO"))
ZELLE_3 = ("zel-3", dict(date="2026-12-08", amount="1450", name="JANE DOE PAYMENT ID 91234 ZELLE PAYMENT TO"))
ZELLE_OTHER = ("zel-9", dict(date="2026-12-03", amount="40", name="SAM LEE PAYMENT ID 7Q2Z ZELLE PAYMENT TO"))
CAFE_1 = ("cafe-1", dict(date="2026-12-05", amount="4.50", name="SQ *CORNER CAFE 0042", merchant_name="Corner Cafe"))


def synced(client, fake_plaid, *transactions):
    for transaction_id, fields in transactions:
        fake_plaid.add(transaction_id, **fields)
    client.post("/sync")


def listed(client, month="2026-12"):
    return client.get(f"/transactions?month={month}").text


def set_display_name(client, plaid_id, display_name, month="2026-12"):
    """Type a display name in a transaction's expanded row and save it."""
    return client.post(f"/transactions/{plaid_id}/display-name?month={month}",
                       data={"display_name": display_name}, headers={"HX-Request": "true"})


def saved_categorizations(client) -> list[dict]:
    return [r for r in rows(client.get("/categories/saved").text) if r["id"].startswith("saved-")]


def test_a_display_name_shows_on_every_transaction_with_the_key(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_2, ZELLE_3, ZELLE_OTHER)

    response = set_display_name(client, "zel-1", "Willis Plumbing")

    assert response.status_code == 200
    assert row(response.text, "zel-1")["name"] == "Willis Plumbing"  # the list fragment, updated in place
    december = listed(client)
    assert row(december, "zel-1")["name"] == "Willis Plumbing"
    assert row(december, "zel-3")["name"] == "Willis Plumbing"
    assert row(listed(client, "2026-11"), "zel-2")["name"] == "Willis Plumbing"
    assert row(december, "zel-9")["name"] == "SAM LEE PAYMENT ID 7Q2Z ZELLE PAYMENT TO"


def test_the_expanded_row_says_how_many_transactions_it_applies_to(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_2, ZELLE_3, CAFE_1)

    december = listed(client)

    assert row(december, "zel-1")["display name help"] == "Shown on all 3 transactions with this matching key"
    assert row(december, "cafe-1")["display name help"] == "Shown on the 1 transaction with this matching key"


def test_the_display_name_field_shows_the_current_display_name(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)
    assert row(listed(client), "zel-1")["Display name"] == ""

    set_display_name(client, "zel-3", "Willis Plumbing")

    assert row(listed(client), "zel-1")["Display name"] == "Willis Plumbing"


def test_the_original_description_and_matching_key_stay_in_the_expanded_row(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)

    set_display_name(client, "zel-1", "Willis Plumbing")

    shown = row(listed(client), "zel-1")
    assert shown["Original bank description"] == "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO"
    assert shown["Matching key"] == "JANE DOE PAYMENT ID ZELLE PAYMENT TO"


def test_a_display_name_needs_no_saved_categorization(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)

    set_display_name(client, "zel-1", "Willis Plumbing")

    assert saved_categorizations(client) == []
    assert [row(listed(client), t)["category"] for t in ("zel-1", "zel-3")] == ["Choose a category..."] * 2


def test_clearing_the_field_brings_back_the_bank_name(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)
    set_display_name(client, "zel-1", "Willis Plumbing")

    set_display_name(client, "zel-3", "  ")

    assert row(listed(client), "zel-1")["name"] == "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO"
    assert row(listed(client), "zel-1")["Display name"] == ""


def test_changing_a_display_name_replaces_it(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)
    set_display_name(client, "zel-1", "Willis Plumbing")

    set_display_name(client, "zel-3", "Jane (plumber)")

    assert [row(listed(client), t)["name"] for t in ("zel-1", "zel-3")] == ["Jane (plumber)"] * 2


def test_new_transactions_with_the_key_get_the_display_name(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1)
    set_display_name(client, "zel-1", "Willis Plumbing")

    synced(client, fake_plaid, ZELLE_3)

    assert row(listed(client), "zel-3")["name"] == "Willis Plumbing"


def test_a_display_name_is_used_in_messages_and_the_scope_step(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3)
    set_display_name(client, "zel-1", "Willis Plumbing")
    groceries = category_id(client, "Groceries")

    step = client.get("/transactions/zel-1/scope", params={"category_id": groceries}).text
    assert "Willis Plumbing" in step and "88123" not in step  # the key itself is still named

    response = client.post("/transactions/zel-1/category", headers={"HX-Request": "true"},
                           data={"category_id": groceries})
    assert json.loads(response.headers["HX-Trigger"])["showToast"]["message"] == "Groceries set on Willis Plumbing"


def test_the_saved_categorizations_tab_shows_the_display_name(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_3, CAFE_1)
    client.post("/transactions/zel-1/category", headers={"HX-Request": "true"},
                data={"category_id": category_id(client, "Rent"), "scope": "all"})
    client.post("/transactions/cafe-1/category", headers={"HX-Request": "true"},
                data={"category_id": category_id(client, "Dining out"), "scope": "all"})

    set_display_name(client, "zel-3", "Willis Plumbing")

    assert [s["display name"] for s in saved_categorizations(client)] == ["Corner Cafe", "Willis Plumbing"]


def test_an_unknown_transaction_is_not_found(client):
    assert set_display_name(client, "nope", "Willis Plumbing").status_code == 404
