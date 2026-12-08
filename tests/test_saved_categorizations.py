"""Saved categorizations: the "Just this one" / "Also apply to the N others like
it" step after a category change, applying a saved categorization to past and
future transactions with the same matching key, the "saved" marker, and the
Saved categorizations tab on the Categories page.

The app's clock is fixed at 2026-12-15 (tests/conftest.py). Amounts given to
FakePlaid use Plaid's sign: positive is money out.
"""
import json

from tests.actions import category_id
from tests.html import row, rows


def synced(client, fake_plaid, *transactions):
    for transaction_id, fields in transactions:
        fake_plaid.add(transaction_id, **fields)
    client.post("/sync")


def listed(client, query="month=2026-12"):
    return client.get(f"/transactions?{query}").text


def toast(response) -> str:
    return json.loads(response.headers["HX-Trigger"])["showToast"]["message"]


def scope_step(client, plaid_id, **choice):
    """What the step shows before a category change: `choice` is category_id= or name= (a new category)."""
    return client.get(f"/transactions/{plaid_id}/scope", params=choice)


def choose(client, plaid_id, name, scope):
    return client.post(f"/transactions/{plaid_id}/category", headers={"HX-Request": "true"},
                       data={"category_id": category_id(client, name), "scope": scope})


def saved_categorizations(client) -> list[dict]:
    return [r for r in rows(client.get("/categories/saved").text) if r["id"].startswith("saved-")]


# Fake values shaped like the owner's real paycheck, Zelle and Venmo descriptions.
PAY_1 = ("pay-1", dict(date="2026-11-01", amount="-2000", name="PAYROLL ACME CO PPD7731 ID 4412 ACH CREDIT"))
PAY_2 = ("pay-2", dict(date="2026-12-01", amount="-2000", name="PAYROLL ACME CO PPD8810 ID 9915 ACH CREDIT"))
PAY_3 = ("pay-3", dict(date="2026-12-12", amount="-2100", name="PAYROLL ACME CO PPD9004 ID 1207 ACH CREDIT"))
ZELLE_1 = ("zel-1", dict(date="2026-12-02", amount="1450", name="JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO"))
ZELLE_2 = ("zel-2", dict(date="2026-11-02", amount="1450", name="JANE DOE PAYMENT ID 70456 ZELLE PAYMENT TO"))
ZELLE_OTHER = ("zel-3", dict(date="2026-12-03", amount="40", name="SAM LEE PAYMENT ID 7Q2Z ZELLE PAYMENT TO"))
VENMO_1 = ("ven-1", dict(date="2026-12-04", amount="15", name="Venmo",
                         original_description="PAYMENT VENMO 1029384 SAM LEE PAYMENT"))
VENMO_2 = ("ven-2", dict(date="2026-12-06", amount="22", name="Venmo",
                         original_description="PAYMENT VENMO 5551234 ALEX KIM PAYMENT"))
CAFE_1 = ("cafe-1", dict(date="2026-12-05", amount="4.50", name="SQ *CORNER CAFE 0042", merchant_name="Corner Cafe"))
CAFE_2 = ("cafe-2", dict(date="2026-12-09", amount="6.25", name="CORNER CAFE #17 POS", merchant_name="Corner Cafe"))


# --- the matching key -------------------------------------------------------

def test_matching_keys_group_paychecks_zelle_and_venmo_and_merchants(client, fake_plaid):
    synced(client, fake_plaid, PAY_2, PAY_3, ZELLE_1, ZELLE_OTHER, VENMO_1, VENMO_2, CAFE_1, CAFE_2)

    html = listed(client)

    assert row(html, "pay-2")["Matching key"] == row(html, "pay-3")["Matching key"] == "PAYROLL ACME CO ID ACH CREDIT"
    assert row(html, "zel-1")["Matching key"] == "JANE DOE PAYMENT ID ZELLE PAYMENT TO"
    assert row(html, "zel-3")["Matching key"] == "SAM LEE PAYMENT ID ZELLE PAYMENT TO"  # another person: no match
    assert row(html, "ven-1")["Matching key"] == row(html, "ven-2")["Matching key"] == "Venmo"
    assert row(html, "cafe-1")["Matching key"] == row(html, "cafe-2")["Matching key"] == "Corner Cafe"


# --- the scope step -----------------------------------------------------------

def test_the_step_previews_the_others_with_the_same_key(client, fake_plaid):
    synced(client, fake_plaid, PAY_1, PAY_2, PAY_3, ZELLE_1)

    step = scope_step(client, "pay-3", category_id=category_id(client, "Paycheck"))

    assert step.status_code == 200
    summary = row(step.text, "scope")
    assert summary["change"] == "Set PAYROLL ACME CO PPD9004 ID 1207 ACH CREDIT (+$2,100.00, Dec 12) to Paycheck"
    assert summary["also apply"] == "Also apply to the 2 others like it"
    assert summary["matching key"] == "PAYROLL ACME CO ID ACH CREDIT"
    preview = [r for r in rows(step.text) if r["id"].startswith("match-")]
    assert [r["id"] for r in preview] == ["match-pay-2", "match-pay-1"]  # newest first, across months
    assert preview[0]["match"] == "Dec 1 · PAYROLL ACME CO PPD8810 ID 9915 ACH CREDIT +$2,000.00 now: none"


def test_with_no_other_transaction_the_step_offers_future_ones(client, fake_plaid):
    synced(client, fake_plaid, PAY_1, ZELLE_1)

    step = scope_step(client, "zel-1", category_id=category_id(client, "Rent"))

    assert step.status_code == 200
    assert row(step.text, "scope")["also apply"] == "Also apply to future ones like it"
    assert 'value="one" checked' in step.text  # "Just this one" stays the default
    assert [r["id"] for r in rows(step.text) if r["id"].startswith("match-")] == []


def test_a_saved_categorization_can_be_made_before_a_second_transaction_arrives(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1)

    response = choose(client, "zel-1", "Rent", "all")
    synced(client, fake_plaid, ("zel-4", dict(date="2026-12-14", amount="1450",
                                               name="JANE DOE PAYMENT ID 99001 ZELLE PAYMENT TO")))

    assert toast(response) == "Rent applied to 1 transaction"
    assert [(r["matching key"], r["category"]) for r in saved_categorizations(client)] == [
        ("JANE DOE PAYMENT ID ZELLE PAYMENT TO", "Rent")]
    assert row(listed(client), "zel-4")["category"] == "Rent"


def test_the_step_is_skipped_when_also_apply_would_change_nothing(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1)
    choose(client, "zel-1", "Rent", "all")

    step = scope_step(client, "zel-1", category_id=category_id(client, "Rent"))

    assert step.status_code == 204


def test_the_preview_leaves_out_individually_set_ones_and_says_how_many(client, fake_plaid):
    synced(client, fake_plaid, PAY_1, PAY_2, PAY_3)
    choose(client, "pay-1", "Other income", "one")

    step = scope_step(client, "pay-3", category_id=category_id(client, "Paycheck"))

    assert row(step.text, "scope")["also apply"] == "Also apply to the 1 other like it"
    assert [r["id"] for r in rows(step.text) if r["id"].startswith("match-")] == ["match-pay-2"]
    assert row(step.text, "scope")["skipped"] == "1 with the same key you set individually will not be changed."


def test_the_step_for_a_new_category_checks_the_name_first(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)

    good = scope_step(client, "cafe-1", name="Coffee")
    taken = scope_step(client, "cafe-1", name="groceries")

    assert row(good.text, "scope")["change"] == "Set Corner Cafe (-$4.50, Dec 5) to Coffee"
    assert row(good.text, "scope")["also apply"] == "Also apply to the 1 other like it"
    assert (taken.status_code, taken.text) == (422, "A category with that name already exists (it may be archived).")


# --- applying -------------------------------------------------------------------

def test_just_this_one_changes_only_that_transaction(client, fake_plaid):
    synced(client, fake_plaid, PAY_1, PAY_2, PAY_3)

    response = choose(client, "pay-3", "Paycheck", "one")

    assert toast(response) == "Paycheck set on PAYROLL ACME CO PPD9004 ID 1207 ACH CREDIT"
    html = listed(client)
    assert row(html, "pay-3")["category"] == "Paycheck"
    assert row(html, "pay-2")["category"] == "Choose a category..."
    assert "saved" not in row(html, "pay-3")
    assert saved_categorizations(client) == []


def test_also_apply_changes_the_matching_ones_and_marks_them_saved(client, fake_plaid):
    synced(client, fake_plaid, PAY_1, PAY_2, PAY_3, ZELLE_1)

    response = choose(client, "pay-3", "Paycheck", "all")

    assert toast(response) == "Paycheck applied to 3 transactions"
    december = listed(client)
    for plaid_id in ("pay-2", "pay-3"):
        assert row(december, plaid_id)["category"] == "Paycheck"
        assert row(december, plaid_id)["saved"] == "saved"
        assert row(december, plaid_id)["category source"] == "Set by a saved categorization"
    assert row(listed(client, "month=2026-11"), "pay-1")["category"] == "Paycheck"
    assert row(december, "zel-1")["category"] == "Choose a category..."
    assert "saved" not in row(december, "zel-1")


def test_also_apply_with_a_new_category_adds_it_and_applies_it(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)

    response = client.post("/transactions/cafe-1/new-category", headers={"HX-Request": "true"},
                           data={"name": "Coffee", "type": "spending", "group_id": "", "scope": "all"})

    assert toast(response) == "Coffee applied to 2 transactions"
    html = listed(client)
    assert row(html, "cafe-1")["category"] == row(html, "cafe-2")["category"] == "Coffee"
    assert [s["category"] for s in saved_categorizations(client)] == ["Coffee"]


def test_individually_set_transactions_are_not_overwritten(client, fake_plaid):
    synced(client, fake_plaid, VENMO_1, VENMO_2, ("ven-3", dict(date="2026-12-10", amount="9", name="Venmo")))
    choose(client, "ven-1", "Gifts", "one")

    choose(client, "ven-3", "Dining out", "all")

    html = listed(client)
    assert row(html, "ven-1")["category"] == "Gifts"
    assert row(html, "ven-1")["category source"] == "Set by you for this transaction only (never overwritten)"
    assert row(html, "ven-2")["category"] == "Dining out"


def test_a_saved_categorization_does_not_overwrite_a_later_individual_choice(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    choose(client, "cafe-1", "Dining out", "all")

    choose(client, "cafe-2", "Gifts", "one")
    fake_plaid.modify("cafe-1", amount="4.75")  # Plaid modifies an existing one
    client.post("/sync")

    html = listed(client)
    assert row(html, "cafe-2")["category"] == "Gifts"
    assert "saved" not in row(html, "cafe-2")
    assert row(html, "cafe-1")["category"] == "Dining out"


def test_applying_again_with_another_category_replaces_the_saved_categorization(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    choose(client, "cafe-1", "Dining out", "all")

    step = scope_step(client, "cafe-2", category_id=category_id(client, "Shopping"))
    choose(client, "cafe-2", "Shopping", "all")

    assert row(step.text, "match-cafe-1")["match"].endswith("now: Dining out")
    html = listed(client)
    assert row(html, "cafe-1")["category"] == row(html, "cafe-2")["category"] == "Shopping"
    assert [(s["matching key"], s["category"]) for s in saved_categorizations(client)] == [("Corner Cafe", "Shopping")]


def test_plaids_suggestion_is_never_assigned_automatically(client, fake_plaid):
    synced(client, fake_plaid, ("cafe-1", dict(CAFE_1[1], category="FOOD_AND_DRINK",
                                               category_detail="FOOD_AND_DRINK_COFFEE")))

    assert row(listed(client), "cafe-1")["category"] == "Choose a category..."


# --- future transactions ------------------------------------------------------------

def test_future_synced_transactions_with_the_key_are_categorized_automatically(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_2)
    choose(client, "zel-1", "Rent", "all")

    synced(client, fake_plaid, ("zel-new", dict(date="2026-12-14", amount="1450",
                                                name="JANE DOE PAYMENT ID 99001 ZELLE PAYMENT TO")),
           ZELLE_OTHER, ("pending-pay", dict(date="2026-12-14", amount="1450", pending=True,
                                             name="JANE DOE PAYMENT ID 99002 ZELLE PAYMENT TO")))

    html = listed(client)
    assert row(html, "zel-new")["category"] == "Rent"
    assert row(html, "zel-new")["saved"] == "saved"
    assert row(html, "pending-pay")["category"] == "Rent"  # pending too; the marker is only for posted ones
    assert "saved" not in row(html, "pending-pay")
    assert row(html, "zel-3")["category"] == "Choose a category..."  # exact match only


def test_a_saved_categorization_beats_a_suggestion_for_future_transactions(client, fake_plaid):
    synced(client, fake_plaid, CAFE_1, CAFE_2)
    choose(client, "cafe-1", "Dining out", "all")

    synced(client, fake_plaid, ("cafe-3", dict(date="2026-12-13", amount="3", name="CORNER CAFE",
                                               merchant_name="Corner Cafe", category="FOOD_AND_DRINK",
                                               category_detail="FOOD_AND_DRINK_COFFEE")))

    assert row(listed(client), "cafe-3")["category"] == "Dining out"


# --- the Saved categorizations tab --------------------------------------------------

def test_the_tab_lists_display_name_key_category_and_match_count(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_2, CAFE_1, CAFE_2, ("cafe-3", dict(CAFE_2[1], date="2026-12-10")))
    choose(client, "cafe-1", "Dining out", "all")
    choose(client, "zel-1", "Rent", "all")

    assert [{k: s[k] for k in ("display name", "matching key", "category", "matching transactions")}
            for s in saved_categorizations(client)] == [
        {"display name": "Corner Cafe", "matching key": "Corner Cafe", "category": "Dining out",
         "matching transactions": "3"},
        {"display name": "JANE DOE PAYMENT ID 88123 ZELLE PAYMENT TO",
         "matching key": "JANE DOE PAYMENT ID ZELLE PAYMENT TO", "category": "Rent", "matching transactions": "2"},
    ]


def test_the_tab_says_when_there_are_none(client):
    assert "No saved categorizations." in client.get("/categories/saved").text


def test_deleting_a_saved_categorization_keeps_assigned_categories(client, fake_plaid):
    synced(client, fake_plaid, ZELLE_1, ZELLE_2)
    choose(client, "zel-1", "Rent", "all")
    (saved,) = saved_categorizations(client)

    response = client.post(f"/saved-categorizations/{saved['id'].removeprefix('saved-')}/delete",
                           headers={"HX-Request": "true"})

    assert response.status_code == 200
    assert "No saved categorizations." in response.text
    assert saved_categorizations(client) == []
    html = listed(client)
    assert row(html, "zel-1")["category"] == "Rent"
    assert "saved" not in row(html, "zel-1")
    synced(client, fake_plaid, ("zel-new", dict(date="2026-12-14", amount="1450",
                                                name="JANE DOE PAYMENT ID 99001 ZELLE PAYMENT TO")))
    assert row(listed(client), "zel-new")["category"] == "Choose a category..."  # no longer applied


def test_deleting_an_unknown_saved_categorization_is_not_found(client):
    assert client.post("/saved-categorizations/999/delete").status_code == 404
