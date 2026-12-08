"""Undo and the Recent changes list: every category change (bulk or single) is
kept in change history; undoing one restores each affected transaction's exact
previous category and set-individually flag, and the saved categorization the
change created or changed.

The app's clock is fixed at 2026-12-15 09:30 (tests/conftest.py). Amounts
given to FakePlaid use Plaid's sign: positive is money out.
"""
import json

from tests.actions import category_id, picker
from tests.html import row, rows

CAFE_1 = ("cafe-1", dict(date="2026-12-05", amount="4.50", name="SQ *CORNER CAFE 0042", merchant_name="Corner Cafe"))
CAFE_2 = ("cafe-2", dict(date="2026-12-09", amount="6.25", name="CORNER CAFE #17 POS", merchant_name="Corner Cafe"))
CAFE_3 = ("cafe-3", dict(date="2026-12-11", amount="3.75", name="CORNER CAFE #17 POS", merchant_name="Corner Cafe"))
CAFE_4 = ("cafe-4", dict(date="2026-12-12", amount="5.00", name="CORNER CAFE #17 POS", merchant_name="Corner Cafe"))
SHOP = ("shop-1", dict(date="2026-12-08", amount="30.00", name="BOOKSHOP 123", merchant_name="Bookshop"))


def synced(client, fake_plaid, *transactions):
    for transaction_id, fields in transactions:
        fake_plaid.add(transaction_id, **fields)
    client.post("/sync")


def choose(client, plaid_id, name, scope="one"):
    return client.post(f"/transactions/{plaid_id}/category?month=2026-12", headers={"HX-Request": "true"},
                       data={"category_id": category_id(client, name), "scope": scope})


def toast(response) -> dict:
    return json.loads(response.headers["HX-Trigger"])["showToast"]


def page(client) -> str:
    return client.get("/transactions?month=2026-12").text


def category_state(client, plaid_id) -> tuple[str, str]:
    """(category shown, where it came from) for one transaction."""
    r = row(page(client), plaid_id)
    return r["category"], r["category source"]


def saved_categorizations(client) -> dict[str, str]:
    """matching key -> category, as the Saved categorizations tab lists them."""
    found = [r for r in rows(client.get("/categories/saved").text) if r["id"].startswith("saved-")]
    return {r["matching key"]: r["category"] for r in found}


def recent_changes(client) -> list[dict]:
    return [r for r in rows(page(client)) if r["id"].startswith("change-")]


INDIVIDUAL = "Set by you for this transaction only (never overwritten)"
FROM_SAVED = "Set by a saved categorization"
NONE = "No category yet"


def test_undo_of_a_bulk_change_restores_each_transaction_and_the_saved_categorization(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2, CAFE_3, CAFE_4)
    choose(client, "cafe-1", "Groceries", scope="all")  # saved categorization: Corner Cafe -> Groceries
    choose(client, "cafe-3", "Shopping")  # set individually
    synced(client, fake_plaid, ("cafe-5", dict(date="2026-12-13", amount="2.00", name="CORNER CAFE #17 POS",
                                                merchant_name="Corner Cafe")))
    choose(client, "cafe-4", "Entertainment")  # set individually, will be the clicked one
    before = {t: category_state(client, t) for t in ("cafe-1", "cafe-2", "cafe-3", "cafe-4", "cafe-5")}

    response = choose(client, "cafe-4", "Dining out", scope="all")
    assert toast(response)["message"] == "Dining out applied to 4 transactions"
    assert saved_categorizations(client)["Corner Cafe"] == "Dining out"

    undone = client.post(toast(response)["undo"], headers={"HX-Request": "true"})

    assert undone.status_code == 200
    assert toast(undone) == {"message": "Change undone", "brief": True}
    assert {t: category_state(client, t) for t in before} == before
    assert before["cafe-4"] == ("Entertainment", INDIVIDUAL)
    assert before["cafe-2"] == ("Groceries", FROM_SAVED)
    assert saved_categorizations(client)["Corner Cafe"] == "Groceries"


def test_undo_removes_the_saved_categorization_the_change_created(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2, SHOP)
    response = choose(client, "cafe-1", "Dining out", scope="all")
    assert "Corner Cafe" in saved_categorizations(client)

    client.post(toast(response)["undo"], headers={"HX-Request": "true"})

    assert saved_categorizations(client) == {}
    assert category_state(client, "cafe-1") == ("Choose a category...", NONE)
    assert category_state(client, "cafe-2") == ("Choose a category...", NONE)
    # A later sync no longer applies it.
    synced(client, fake_plaid, ("cafe-9", dict(date="2026-12-14", amount="1.00", name="CORNER CAFE",
                                                merchant_name="Corner Cafe")))
    assert category_state(client, "cafe-9") == ("Choose a category...", NONE)


def test_undo_of_a_single_change_restores_the_previous_category(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2, SHOP)
    choose(client, "cafe-1", "Groceries", scope="all")
    response = choose(client, "cafe-2", "Shopping")
    assert toast(response)["message"] == "Shopping set on Corner Cafe"
    assert category_state(client, "cafe-2") == ("Shopping", INDIVIDUAL)

    client.post(toast(response)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "cafe-2") == ("Groceries", FROM_SAVED)
    assert saved_categorizations(client) == {"Corner Cafe": "Groceries"}


def test_adding_a_category_and_using_the_suggestion_can_be_undone(client, fake_plaid):
    synced(client, fake_plaid, SHOP, ("gro-1", dict(date="2026-12-10", amount="20", name="FRESH MART 9",
                                                     category="FOOD_AND_DRINK",
                                                     category_detail="FOOD_AND_DRINK_GROCERIES")))
    added = client.post("/transactions/shop-1/new-category?month=2026-12", headers={"HX-Request": "true"},
                        data={"name": "Books", "type": "spending", "group_id": ""})
    suggested = client.post("/transactions/gro-1/suggestion?month=2026-12", headers={"HX-Request": "true"})
    assert category_state(client, "shop-1") == ("Books", INDIVIDUAL)
    assert category_state(client, "gro-1") == ("Groceries", INDIVIDUAL)

    client.post(toast(added)["undo"], headers={"HX-Request": "true"})
    client.post(toast(suggested)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "shop-1") == ("Choose a category...", NONE)
    assert category_state(client, "gro-1") == ("Choose a category...", NONE)


def test_recent_changes_lists_each_change_and_marks_undone_ones(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2, SHOP)
    assert "No changes yet." in page(client)
    choose(client, "cafe-1", "Dining out", scope="all")
    choose(client, "shop-1", "Shopping")

    # Leave the page and come back: the list is still there, newest first.
    single, bulk = recent_changes(client)
    assert single["kind"] == "Single"
    assert single["text"] == "Set Shopping on Bookshop (Dec 8)"
    assert single["time"] == "Dec 15, 9:30 AM"
    assert bulk["kind"] == "Bulk"
    assert bulk["text"] == "Set Dining out on 2 transactions like Corner Cafe"

    undone = client.post(f"/changes/{bulk['id'].removeprefix('change-')}/undo?month=2026-12",
                         headers={"HX-Request": "true"})

    assert toast(undone)["message"] == "Change undone"
    single, bulk = recent_changes(client)
    assert bulk["kind"] == "Bulk"
    assert bulk["status"] == "Undone"
    assert "status" not in single
    assert category_state(client, "cafe-1") == ("Choose a category...", NONE)
    assert single["kind"] == "Single"  # the other change is untouched
    assert category_state(client, "shop-1") == ("Shopping", INDIVIDUAL)


def test_an_undone_change_cannot_be_undone_again(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    first = choose(client, "cafe-1", "Dining out")
    client.post(toast(first)["undo"], headers={"HX-Request": "true"})
    assert category_state(client, "cafe-1") == ("Choose a category...", NONE)

    html = page(client)
    change = recent_changes(client)[0]
    assert change["status"] == "Undone"
    undo_button = html[html.index(f'data-row="{change["id"]}"'):].split("</li>")[0]
    assert "disabled" in undo_button

    choose(client, "cafe-1", "Groceries")
    client.post(toast(first)["undo"], headers={"HX-Request": "true"})
    assert category_state(client, "cafe-1") == ("Groceries", INDIVIDUAL)


def test_undo_of_an_unknown_change_is_not_found(client):
    assert client.post("/changes/999/undo").status_code == 404


def test_plain_form_undo_goes_back_to_the_transactions_page(client, fake_plaid):
    synced(client, fake_plaid, SHOP)
    response = choose(client, "shop-1", "Shopping")
    plain = client.post(toast(response)["undo"], follow_redirects=False)
    assert plain.status_code == 303
    assert plain.headers["location"] == "/transactions?month=2026-12"
    assert category_state(client, "shop-1") == ("Choose a category...", NONE)


def test_a_category_that_a_change_not_yet_undone_refers_to_can_only_be_archived(client, fake_plaid):
    """Deleting it would leave an Undo with a category to restore that no longer exists."""
    synced(client, fake_plaid, SHOP)
    choose(client, "shop-1", "Gifts")
    choose(client, "shop-1", "Shopping")  # no transaction keeps Gifts; undoing this would restore it
    gifts = category_id(client, "Gifts")

    assert row(client.get("/categories").text, f"category-{gifts}")["action"] == "Archive"
    deleted = client.post(f"/categories/{gifts}/delete", headers={"HX-Request": "true"})

    assert deleted.status_code == 422
    assert "Recent changes refers to this category. Archive it instead." in deleted.text
    assert client.post(f"/categories/{gifts}/archive", headers={"HX-Request": "true"}).status_code == 200
    # Archived, it is still named in Recent changes.
    assert recent_changes(client)[1]["text"] == "Set Gifts on Bookshop (Dec 8)"


def test_undone_changes_do_not_keep_a_category_from_being_deleted(client, fake_plaid):
    synced(client, fake_plaid, SHOP)
    response = choose(client, "shop-1", "Gifts")
    client.post(toast(response)["undo"], headers={"HX-Request": "true"})  # no transaction keeps Gifts
    gifts = category_id(client, "Gifts")

    assert row(client.get("/categories").text, f"category-{gifts}")["action"] == "Delete"
    deleted = client.post(f"/categories/{gifts}/delete", headers={"HX-Request": "true"})

    assert deleted.status_code == 200
    assert "Gifts" not in [c["name"] for s in picker(client)["sections"] for c in s["categories"]]
    # The history list still shows the undone change, by the name the category had.
    [change] = recent_changes(client)
    assert (change["text"], change["status"]) == ("Set Gifts on Bookshop (Dec 8)", "Undone")


def test_undo_can_restore_a_category_that_was_archived_since(client, fake_plaid):
    synced(client, fake_plaid, SHOP)
    choose(client, "shop-1", "Gifts")
    response = choose(client, "shop-1", "Shopping")
    client.post(f"/categories/{category_id(client, 'Gifts')}/archive", headers={"HX-Request": "true"})

    client.post(toast(response)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "shop-1") == ("Gifts", INDIVIDUAL)


def test_undo_reaches_the_posted_transaction_that_replaced_a_pending_one(client, fake_plaid):
    synced(client, fake_plaid, ("shop-p", dict(date="2026-12-12", amount="30.00", name="BOOKSHOP 123",
                                                merchant_name="Bookshop", pending=True)))
    response = choose(client, "shop-p", "Gifts")
    fake_plaid.post("shop-p", "shop-posted", date="2026-12-13")
    client.post("/sync")
    assert category_state(client, "shop-posted") == ("Gifts", INDIVIDUAL)

    client.post(toast(response)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "shop-posted") == ("Choose a category...", NONE)


def test_recent_changes_names_a_transaction_by_its_display_name(client, fake_plaid):
    synced(client, fake_plaid, SHOP)
    client.post("/transactions/shop-1/display-name?month=2026-12", data={"display_name": "Book Nook"},
                headers={"HX-Request": "true"})
    choose(client, "shop-1", "Gifts")

    assert recent_changes(client)[0]["text"] == "Set Gifts on Book Nook (Dec 8)"


def test_undoing_an_older_change_keeps_later_edits_and_says_how_many(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2, CAFE_3)
    bulk = choose(client, "cafe-1", "Dining out", scope="all")
    choose(client, "cafe-2", "Groceries")  # a later edit

    undone = client.post(toast(bulk)["undo"], headers={"HX-Request": "true"})

    assert toast(undone)["message"] == "Change undone. 1 transaction was left as it is: changed since."
    assert category_state(client, "cafe-2") == ("Groceries", INDIVIDUAL)
    assert category_state(client, "cafe-1") == ("Choose a category...", NONE)
    assert category_state(client, "cafe-3") == ("Choose a category...", NONE)


def test_undoing_an_older_single_change_keeps_a_later_one(client, fake_plaid):
    synced(client, fake_plaid, SHOP)
    first = choose(client, "shop-1", "Gifts")
    choose(client, "shop-1", "Shopping")

    undone = client.post(toast(first)["undo"], headers={"HX-Request": "true"})

    assert toast(undone)["message"] == "Change undone. 1 transaction was left as it is: changed since."
    assert category_state(client, "shop-1") == ("Shopping", INDIVIDUAL)


def test_undo_also_reverts_what_its_saved_categorization_categorized_later(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    bulk = choose(client, "cafe-1", "Dining out", scope="all")
    synced(client, fake_plaid, CAFE_3)  # categorized by the new saved categorization
    synced(client, fake_plaid, CAFE_4)
    choose(client, "cafe-4", "Groceries")  # then set individually: not the saved categorization's doing
    assert category_state(client, "cafe-3") == ("Dining out", FROM_SAVED)

    client.post(toast(bulk)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "cafe-3") == ("Choose a category...", NONE)
    assert category_state(client, "cafe-4") == ("Groceries", INDIVIDUAL)
    assert saved_categorizations(client) == {}


def test_undo_of_a_changed_saved_categorization_reverts_later_ones_to_its_old_category(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    choose(client, "cafe-1", "Groceries", scope="all")
    bulk = choose(client, "cafe-1", "Dining out", scope="all")
    synced(client, fake_plaid, CAFE_3)

    client.post(toast(bulk)["undo"], headers={"HX-Request": "true"})

    assert category_state(client, "cafe-3") == ("Groceries", FROM_SAVED)
    assert saved_categorizations(client) == {"Corner Cafe": "Groceries"}
