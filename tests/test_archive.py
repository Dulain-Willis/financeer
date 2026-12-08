"""Archiving, restoring and deleting categories on the Categories tab."""
from tests.actions import category_id, picker, set_category
from tests.html import row, rows

HX = {"HX-Request": "true"}


def table_names(html):
    return [r["name"] for r in rows(html) if r["id"].startswith("category-")]


def archived_list(html):
    return [(r["name"], r["type"]) for r in rows(html) if r["id"].startswith("archived-")]


def picker_names(client):
    return [c["name"] for s in picker(client)["sections"] for c in s["categories"]]


def bank_with_utilities_bill(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="40", name="CITY POWER")
    client.post("/sync")
    set_category(client, "tx-1", "Utilities")
    return category_id(client, "Utilities")


def test_a_category_with_transactions_offers_archive_and_one_without_offers_delete(client, fake_plaid):
    utilities = bank_with_utilities_bill(client, fake_plaid)
    page = client.get("/categories").text

    assert row(page, f"category-{utilities}")["action"] == "Archive"
    assert row(page, f"category-{category_id(client, 'Gifts')}")["action"] == "Delete"


def test_an_archived_category_leaves_dropdowns_but_past_transactions_keep_it(client, fake_plaid):
    utilities = bank_with_utilities_bill(client, fake_plaid)

    response = client.post(f"/categories/{utilities}/archive", headers=HX)

    assert response.status_code == 200
    assert "Utilities" not in table_names(response.text)
    assert "Utilities" not in picker_names(client)
    assert row(client.get("/transactions").text, "tx-1")["category"] == "Utilities"
    assert archived_list(client.get("/categories").text) == [("Utilities", "Spending")]
    assert row(client.get("/categories").text, "archived")["link"] == "Archived (1)"


def test_archived_categories_can_be_restored(client, fake_plaid):
    utilities = bank_with_utilities_bill(client, fake_plaid)
    client.post(f"/categories/{utilities}/archive")

    response = client.post(f"/categories/{utilities}/restore", headers=HX)

    assert response.status_code == 200
    assert archived_list(response.text) == []
    assert "No archived categories." in response.text
    assert "Utilities" in table_names(client.get("/categories").text)
    assert "Utilities" in picker_names(client)
    assert row(client.get("/categories").text, f"category-{utilities}")["group"] == "Needs"


def test_an_archived_name_stays_taken(client, fake_plaid):
    utilities = bank_with_utilities_bill(client, fake_plaid)
    client.post(f"/categories/{utilities}/archive")

    taken = client.post("/categories", headers=HX, data={"name": "utilities", "type": "spending", "group_id": ""})

    assert taken.status_code == 422
    assert "A category with that name already exists (it may be archived)." in taken.text


def test_a_category_with_no_transactions_can_be_deleted(client):
    gifts = category_id(client, "Gifts")

    response = client.post(f"/categories/{gifts}/delete", headers=HX)

    assert response.status_code == 200
    assert "Gifts" not in table_names(response.text)
    assert archived_list(client.get("/categories").text) == []
    assert "Gifts" not in picker_names(client)
    client.post("/categories", data={"name": "Gifts", "type": "spending", "group_id": ""})
    assert "Gifts" in table_names(client.get("/categories").text)  # the name is free again


def test_a_category_with_transactions_can_only_be_archived(client, fake_plaid):
    utilities = bank_with_utilities_bill(client, fake_plaid)

    response = client.post(f"/categories/{utilities}/delete", headers=HX)

    assert response.status_code == 422
    assert "This category has transactions. Archive it instead." in response.text
    assert "Utilities" in table_names(client.get("/categories").text)
    assert row(client.get("/transactions").text, "tx-1")["category"] == "Utilities"


def test_a_pending_transaction_counts_as_a_transaction(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-14", amount="9", name="KIOSK", pending=True)
    client.post("/sync")
    set_category(client, "tx-1", "Gifts")

    assert client.post(f"/categories/{category_id(client, 'Gifts')}/delete").status_code == 422


def test_plain_form_posts_return_to_the_categories_tab(client):
    response = client.post(f"/categories/{category_id(client, 'Gifts')}/archive", follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/categories")


def test_unknown_categories_are_rejected(client):
    for action in ("archive", "restore", "delete"):
        assert client.post(f"/categories/9999/{action}").status_code == 404


def test_a_category_a_saved_categorization_uses_can_only_be_archived(client, fake_plaid):
    fake_plaid.add("cafe-1", date="2026-12-05", amount="4.50", name="CORNER CAFE 1", merchant_name="Corner Cafe")
    fake_plaid.add("cafe-2", date="2026-12-09", amount="6.25", name="CORNER CAFE 2", merchant_name="Corner Cafe")
    client.post("/sync")
    gifts = category_id(client, "Gifts")
    client.post("/transactions/cafe-1/category", data={"category_id": gifts, "scope": "all"})
    for plaid_id in ("cafe-1", "cafe-2"):  # no transaction keeps Gifts; the saved categorization still has it
        client.post(f"/transactions/{plaid_id}/category",
                    data={"category_id": category_id(client, "Dining out"), "scope": "one"})

    assert row(client.get("/categories").text, f"category-{gifts}")["action"] == "Archive"
    response = client.post(f"/categories/{gifts}/delete", headers=HX)

    assert response.status_code == 422
    assert "A saved categorization uses this category. Archive it instead." in response.text
    assert "Gifts" in table_names(client.get("/categories").text)
    assert client.post(f"/categories/{gifts}/archive").status_code == 200


def test_an_archived_category_is_never_suggested_or_assigned_by_plaids_suggestion(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="20", name="FRESH MART 9",
                   category="FOOD_AND_DRINK", category_detail="FOOD_AND_DRINK_GROCERIES")
    client.post("/sync")
    client.post(f"/categories/{category_id(client, 'Groceries')}/archive")

    expanded = row(client.get("/transactions").text, "tx-1")
    chosen = client.post("/transactions/tx-1/suggestion", headers={"HX-Request": "true"})

    assert "suggestion choice" not in expanded
    assert chosen.status_code == 404
    assert row(client.get("/transactions").text, "tx-1")["category"] == "Choose a category..."


def test_sync_does_not_apply_a_saved_categorization_whose_category_is_archived(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="4.50", name="CAFE 1", merchant_name="Corner Cafe")
    client.post("/sync")
    client.post("/transactions/tx-1/category", data={"category_id": category_id(client, "Dining out"),
                                                     "scope": "all"})
    client.post(f"/categories/{category_id(client, 'Dining out')}/archive")

    fake_plaid.add("tx-2", date="2026-12-09", amount="6.25", name="CAFE 2", merchant_name="Corner Cafe")
    client.post("/sync")

    assert row(client.get("/transactions").text, "tx-2")["category"] == "Choose a category..."
