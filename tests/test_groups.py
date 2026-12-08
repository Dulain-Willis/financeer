"""Category groups: the Groups tab, and "+ New group" in a group dropdown."""
import re

from tests.actions import category_id, group_id, picker
from tests.html import row, rows

HX = {"HX-Request": "true"}


def groups_tab(client):
    """[(name, number of categories)] as the Groups tab lists them."""
    return [(r["name"], r["categories"]) for r in rows(client.get("/categories/groups").text)
            if r["id"].startswith("group-")]


def group_of(client, category):
    return row(client.get("/categories").text, f"category-{category_id(client, category)}")["group"]


def test_the_groups_tab_lists_needs_and_wants_with_their_category_counts(client):
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3")]


def test_a_group_can_be_added(client):
    response = client.post("/groups", headers=HX, data={"name": "Savings"})

    assert response.status_code == 200
    assert ("Savings", "0") in [(r["name"], r["categories"]) for r in rows(response.text)
                                if r["id"].startswith("group-")]
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3"), ("Savings", "0")]
    assert "Savings" in [g["name"] for g in picker(client)["groups"]]


def test_a_group_needs_a_new_name(client):
    blank = client.post("/groups", headers=HX, data={"name": "  "})
    taken = client.post("/groups", headers=HX, data={"name": "wants"})

    assert blank.status_code == taken.status_code == 422
    assert "Enter a name for the group." in blank.text
    assert "A group with that name already exists." in taken.text
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3")]


def test_a_group_can_be_renamed_and_its_categories_follow(client):
    wants = group_id(client, "Wants")

    response = client.post(f"/groups/{wants}", headers=HX, data={"name": "Nice to have"})

    assert response.status_code == 200
    assert groups_tab(client) == [("Needs", "5"), ("Nice to have", "3")]
    assert group_of(client, "Dining out") == "Nice to have"
    sections = [s["label"] for s in picker(client)["sections"]]
    assert sections == ["Income", "Needs", "Nice to have", "No group"]


def test_renaming_a_group_to_a_taken_or_empty_name_keeps_the_old_name(client):
    wants = group_id(client, "Wants")

    taken = client.post(f"/groups/{wants}", headers=HX, data={"name": "NEEDS"})
    blank = client.post(f"/groups/{wants}", headers=HX, data={"name": ""})

    assert taken.status_code == blank.status_code == 422
    assert row(taken.text, f"group-{wants}")["name"] == "Wants"
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3")]


def test_removing_a_group_leaves_its_categories_ungrouped(client):
    wants = group_id(client, "Wants")

    response = client.post(f"/groups/{wants}/remove", headers=HX)

    assert response.status_code == 200
    assert groups_tab(client) == [("Needs", "5")]
    for name in ("Dining out", "Shopping", "Entertainment"):
        assert group_of(client, name) == "No group"
    no_group = next(s for s in picker(client)["sections"] if s["label"] == "No group")
    assert [c["name"] for c in no_group["categories"]] == ["Dining out", "Shopping", "Entertainment", "Gifts"]


def test_plain_form_posts_return_to_the_groups_tab(client):
    response = client.post("/groups", data={"name": "Savings"}, follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/categories/groups")


def test_an_unknown_group_is_rejected(client):
    assert client.post("/groups/9999", data={"name": "X"}).status_code == 404
    assert client.post("/groups/9999/remove").status_code == 404


def test_a_group_can_be_created_from_a_categorys_group_dropdown(client):
    gifts = category_id(client, "Gifts")

    response = client.post(f"/categories/{gifts}", headers=HX,
                           data={"name": "Gifts", "type": "spending", "group_id": "__new", "new_group_name": "Giving"})

    assert response.status_code == 200
    assert row(response.text, f"category-{gifts}")["group"] == "Giving"
    assert ("Giving", "1") in groups_tab(client)


def test_a_new_category_can_get_a_new_group(client):
    client.post("/categories", data={"name": "Gym", "type": "spending", "group_id": "__new",
                                     "new_group_name": "Health"})

    assert group_of(client, "Gym") == "Health"


def test_a_new_group_from_a_dropdown_needs_a_name(client):
    gifts = category_id(client, "Gifts")

    response = client.post(f"/categories/{gifts}", headers=HX,
                           data={"name": "Gifts", "type": "spending", "group_id": "__new", "new_group_name": " "})

    assert response.status_code == 422
    assert "Enter a name for the new group." in response.text
    assert group_of(client, "Gifts") == "No group"


def test_a_new_group_with_an_existing_name_reuses_that_group(client):
    gifts = category_id(client, "Gifts")

    client.post(f"/categories/{gifts}", data={"name": "Gifts", "type": "spending", "group_id": "__new",
                                              "new_group_name": "wants"})

    assert group_of(client, "Gifts") == "Wants"
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "4")]


def test_adding_a_category_from_a_transaction_can_create_a_group(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="30", name="CITY GYM")
    client.post("/sync")

    response = client.post("/transactions/tx-1/new-category", headers=HX,
                           data={"name": "Gym", "type": "spending", "group_id": "__new", "new_group_name": "Health"})

    assert response.status_code == 200
    assert row(client.get("/transactions").text, "tx-1")["category"] == "Gym"
    health = next(s for s in picker(client)["sections"] if s["label"] == "Health")
    assert [c["name"] for c in health["categories"]] == ["Gym"]


def test_the_categories_page_has_three_tabs_and_marks_the_open_one(client):
    for path, label in [("/categories", "Categories"), ("/categories/groups", "Groups"),
                        ("/categories/saved", "Saved categorizations")]:
        html = client.get(path).text.split('class="nav nav-tabs')[1].split("</ul>")[0]
        tabs = re.findall(r'<a class="nav-link[^"]*" href="(/categories[^"]*)"', html)
        assert tabs == ["/categories", "/categories/groups", "/categories/saved"]
        assert re.search(rf'<a class="nav-link active" href="{path}" aria-current="page">{label}</a>', html)


def test_a_rejected_category_leaves_no_new_group_behind(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="30", name="CITY GYM")
    client.post("/sync")
    new_group = {"type": "spending", "group_id": "__new", "new_group_name": "Health"}

    added = client.post("/categories", headers=HX, data={"name": "groceries", **new_group})
    renamed = client.post(f"/categories/{category_id(client, 'Gifts')}", headers=HX, data={"name": "", **new_group})
    from_transaction = client.post("/transactions/tx-1/new-category", headers=HX, data={"name": "Rent", **new_group})

    assert [r.status_code for r in (added, renamed, from_transaction)] == [422, 422, 422]
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3")]


def test_the_apply_step_checks_a_new_category_and_its_new_group_before_it_opens(client, fake_plaid):
    fake_plaid.add("tx-1", date="2026-12-03", amount="30", name="CITY GYM")
    client.post("/sync")

    no_group_name = client.get("/transactions/tx-1/scope", params={
        "name": "Gym", "type": "spending", "group_id": "__new", "new_group_name": " "})
    unknown_type = client.get("/transactions/tx-1/scope", params={"name": "Gym", "type": "other"})
    income_ignores_group = client.get("/transactions/tx-1/scope", params={
        "name": "Bonus", "type": "income", "group_id": "__new", "new_group_name": ""})

    assert (no_group_name.status_code, no_group_name.text) == (422, "Enter a name for the new group.")
    assert (unknown_type.status_code, unknown_type.text) == (422, "Choose Income or Spending.")
    assert income_ignores_group.status_code == 200
    assert groups_tab(client) == [("Needs", "5"), ("Wants", "3")]
