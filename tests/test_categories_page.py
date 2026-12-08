"""The Categories tab: one editable table for adding and renaming categories."""
from tests.actions import category_id, group_id, picker, set_category
from tests.html import row, rows

HX = {"HX-Request": "true"}


def table(html):
    return [(r["name"], r["type"], r["group"]) for r in rows(html) if r["id"].startswith("category-")]


def test_the_starter_list_is_shown_income_first_then_by_group(client):
    assert table(client.get("/categories").text) == [
        ("Paycheck", "Income", "No group"),
        ("Other income", "Income", "No group"),
        ("Rent", "Spending", "Needs"),
        ("Groceries", "Spending", "Needs"),
        ("Utilities", "Spending", "Needs"),
        ("Transportation", "Spending", "Needs"),
        ("Medical", "Spending", "Needs"),
        ("Dining out", "Spending", "Wants"),
        ("Shopping", "Spending", "Wants"),
        ("Entertainment", "Spending", "Wants"),
        ("Gifts", "Spending", "No group"),
    ]


def test_a_category_can_be_added(client):
    response = client.post("/categories", headers=HX,
                           data={"name": "Pets", "type": "spending", "group_id": group_id(client, "Needs")})

    assert response.status_code == 200
    assert ("Pets", "Spending", "Needs") in table(response.text)
    assert ("Pets", "Spending", "Needs") in table(client.get("/categories").text)
    needs = next(s for s in picker(client)["sections"] if s["label"] == "Needs")
    assert "Pets" in [c["name"] for c in needs["categories"]]  # selectable on transactions right away


def test_an_added_income_category_has_no_group(client):
    client.post("/categories", data={"name": "Interest", "type": "income", "group_id": group_id(client, "Wants")})

    assert ("Interest", "Income", "No group") in table(client.get("/categories").text)


def test_adding_needs_a_new_name(client):
    before = table(client.get("/categories").text)

    blank = client.post("/categories", headers=HX, data={"name": "", "type": "spending", "group_id": ""})
    taken = client.post("/categories", headers=HX, data={"name": "RENT", "type": "spending", "group_id": ""})

    assert blank.status_code == taken.status_code == 422
    assert "Enter a name." in blank.text
    assert "A category with that name already exists (it may be archived)." in taken.text
    assert table(client.get("/categories").text) == before


def test_a_category_can_be_renamed_and_transactions_show_the_new_name(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="40", name="CITY POWER")
    client.post("/sync")
    set_category(client, "tx-1", "Utilities")
    utilities = category_id(client, "Utilities")

    response = client.post(f"/categories/{utilities}", headers=HX,
                           data={"name": "Power and water", "type": "spending", "group_id": group_id(client, "Needs")})

    assert response.status_code == 200
    assert row(response.text, f"category-{utilities}")["name"] == "Power and water"
    assert row(client.get("/transactions").text, "tx-1")["category"] == "Power and water"


def test_renaming_to_a_taken_or_empty_name_keeps_the_old_name(client):
    rent = category_id(client, "Rent")

    taken = client.post(f"/categories/{rent}", headers=HX, data={"name": "groceries", "type": "spending", "group_id": ""})
    blank = client.post(f"/categories/{rent}", headers=HX, data={"name": " ", "type": "spending", "group_id": ""})

    assert taken.status_code == blank.status_code == 422
    assert row(taken.text, f"category-{rent}")["name"] == "Rent"
    assert row(client.get("/categories").text, f"category-{rent}")["name"] == "Rent"


def test_changing_a_category_to_income_drops_its_group(client):
    gifts = category_id(client, "Gifts")

    client.post(f"/categories/{gifts}", data={"name": "Gifts", "type": "income", "group_id": group_id(client, "Wants")})

    assert row(client.get("/categories").text, f"category-{gifts}")["group"] == "No group"
    assert row(client.get("/categories").text, f"category-{gifts}")["type"] == "Income"


def test_a_plain_form_post_returns_to_the_page(client):
    response = client.post("/categories", data={"name": "Pets", "type": "spending", "group_id": ""},
                           follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/categories")


def test_an_unknown_category_is_rejected(client):
    assert client.post("/categories/9999", data={"name": "X", "type": "spending", "group_id": ""}).status_code == 404
