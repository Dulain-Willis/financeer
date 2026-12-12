"""Overspending a Fund (ticket #27): a Fund never goes below $0.

Anything a Fund can't cover comes out of Available. Before the owner
categorizes a transaction (single or "Also apply to N others") that is more
than its Fund holds, the app asks first: the category change answers with the
overspend popup and changes nothing until the owner says OK.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
from tests.actions import category_id
from tests.html import row
from tests.test_fund_contributions import balance, cards, checking, contribute, new_fund

HX = {"HX-Request": "true"}


def a_fund_with(client, fake_plaid, name="Car", amount="500", target="1000") -> int:
    """Checking holds $4,000 and the Fund `name` has `amount` in it."""
    checking(client, fake_plaid, "4000.00")
    fund = new_fund(client, name, target)
    contribute(client, fund, amount)
    return fund


def categorize(client, plaid_id: str, name: str, scope: str = "one", ok: bool = False):
    data = {"category_id": category_id(client, name), "scope": scope}
    if ok:
        data["overspend"] = "ok"
    return client.post(f"/transactions/{plaid_id}/category", headers=HX, data=data)


def category_of(client, plaid_id: str) -> str:
    return row(client.get("/transactions?month=2026-12").text, plaid_id)["category"]


def test_an_overspent_fund_stays_at_zero_and_available_covers_the_rest(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")

    categorize(client, "repair", "Car", ok=True)

    assert balance(client, "Car") == "$0.00"
    # Checking $4,000 already has the $800 charge taken off. Car covered $500
    # of it; the other $300 came out of Available, which keeps all $4,000.
    assert cards(client)["in-funds"] == "$0.00"
    assert cards(client)["available"] == "$4,000.00"


def test_categorizing_more_than_the_fund_holds_asks_first_and_changes_nothing(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")

    response = categorize(client, "repair", "Car")

    assert response.status_code == 409
    popup = row(response.text, "overspend")
    assert popup["title"] == "Car only has $500.00"
    assert popup["detail"] == ("This charge is $800.00. $500.00 comes out of Car, which drops to $0, "
                               "and the other $300.00 comes out of Available.")
    assert popup["available"] == "Available goes from $3,500.00 to $4,000.00."
    assert popup["ok"] == "OK, categorize as Car"
    # Nothing changed until the owner says OK (Cancel just never sends it).
    assert category_of(client, "repair") == "Choose a category..."
    assert balance(client, "Car") == "$500.00"
    assert cards(client)["available"] == "$3,500.00"


def test_a_charge_the_fund_covers_is_categorized_without_asking(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="500", name="FIRESTONE AUTO CARE")
    client.post("/sync")

    response = categorize(client, "repair", "Car")

    assert response.status_code == 200
    assert balance(client, "Car") == "$0.00"


def test_also_apply_to_others_asks_first_when_together_they_overspend_the_fund(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    for plaid_id, day in [("oil-1", "2026-12-02"), ("oil-2", "2026-12-06"), ("oil-3", "2026-12-09")]:
        fake_plaid.add(plaid_id, date=day, amount="200", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    client.post("/sync")

    response = categorize(client, "oil-1", "Car", scope="all")

    assert response.status_code == 409
    popup = row(response.text, "overspend")
    assert popup["title"] == "Car only has $500.00"
    assert popup["detail"] == ("These 3 charges come to $600.00. $500.00 comes out of Car, which drops to $0, "
                               "and the other $100.00 comes out of Available.")
    assert [category_of(client, p) for p in ("oil-1", "oil-2", "oil-3")] == ["Choose a category..."] * 3

    categorize(client, "oil-1", "Car", scope="all", ok=True)

    assert [category_of(client, p) for p in ("oil-1", "oil-2", "oil-3")] == ["Car"] * 3
    assert balance(client, "Car") == "$0.00"
    assert cards(client)["available"] == "$4,000.00"


def test_an_overspent_fund_is_rederived_when_the_bank_changes_the_charge(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")
    categorize(client, "repair", "Car", ok=True)

    fake_plaid.modify("repair", amount="300")
    client.post("/sync")

    assert balance(client, "Car") == "$200.00"


def test_an_overspent_fund_is_rederived_when_the_charge_is_recategorized(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")
    categorize(client, "repair", "Car", ok=True)

    categorize(client, "repair", "Shopping")

    assert balance(client, "Car") == "$500.00"
    assert cards(client)["available"] == "$3,500.00"


def test_moving_one_charge_between_funds_asks_about_the_fund_it_goes_into(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    a_fund_with(client, fake_plaid, "Travel", amount="100")
    fake_plaid.add("repair", date="2026-12-10", amount="300", name="FIRESTONE AUTO CARE")
    client.post("/sync")
    categorize(client, "repair", "Car")

    response = categorize(client, "repair", "Travel")

    assert response.status_code == 409
    assert row(response.text, "overspend")["title"] == "Travel only has $100.00"


def test_a_saved_categorization_during_sync_overspends_without_asking_but_still_stops_at_zero(client, fake_plaid):
    a_fund_with(client, fake_plaid, amount="100")
    fake_plaid.add("oil-1", date="2026-12-02", amount="60", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    client.post("/sync")
    categorize(client, "oil-1", "Car", scope="all")

    fake_plaid.add("oil-2", date="2026-12-13", amount="70", name="JIFFY LUBE 5678", merchant_name="Jiffy Lube")
    client.post("/sync")

    assert category_of(client, "oil-2") == "Car"
    assert balance(client, "Car") == "$0.00"
    assert cards(client)["available"] == "$4,000.00"


def test_a_pending_overspend_is_rederived_when_it_posts(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("hold", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE", pending=True)
    client.post("/sync")
    categorize(client, "hold", "Car", ok=True)

    fake_plaid.post("hold", "posted", amount="450")
    client.post("/sync")

    assert category_of(client, "posted") == "Car"
    assert balance(client, "Car") == "$50.00"


def test_plaids_suggestion_is_never_a_fund(client, fake_plaid):
    # One click on a suggestion would skip the overspend popup, so a Fund is never offered.
    a_fund_with(client, fake_plaid, "Travel")
    fake_plaid.add("flight", date="2026-12-10", amount="800", name="DELTA AIR", category="TRAVEL")
    client.post("/sync")

    assert "suggestion choice" not in row(client.get("/transactions?month=2026-12").text, "flight")
