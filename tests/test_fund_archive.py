"""Archive, restore and delete Funds (ticket #35).

Archiving a Fund (from its Settings) sends its whole balance back to Available.
After that it stays at $0: anything still categorized into it goes in or out of
Available. Restore brings it back at $0 with its settings. A Fund with no
transactions can be deleted, any balance going back to Available.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
Tests run on a fixed "now" of 2026-12-15 09:30, so a transaction dated later
that day or after counts after an archive made "now".
"""
from tests.actions import picker, set_category
from tests.html import row, rows
from tests.test_fund_contributions import balance, cards, checking, contribute, new_fund, summary, toast
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)

HX = {"HX-Request": "true"}


def archive(client, fund: int):
    return client.post(f"/funds/{fund}/archive", headers=HX)


def restore(client, fund: int):
    return client.post(f"/funds/{fund}/restore", headers=HX)


def delete(client, fund: int):
    return client.post(f"/funds/{fund}/delete", headers=HX)


def active_names(client) -> list[str]:
    return [r["name"] for r in rows(client.get("/funds").text) if r["id"].startswith("fund-")]


def archived(client) -> dict[str, dict]:
    return {r["name"]: r for r in rows(client.get("/funds").text) if r["id"].startswith("archived-fund-")}


def picker_funds(client) -> list[str]:
    sections = [s for s in picker(client)["sections"] if s["label"] == "Funds"]
    return [c["name"] for s in sections for c in s["categories"]]


def test_archive_returns_the_balance_to_available_and_lists_the_fund_as_archived(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")
    new_fund(client, "Christmas", "500", start="100")

    response = archive(client, car)

    assert response.status_code == 200
    assert toast(response)["message"] == "Archived Car. $300.00 went back to Available."
    assert active_names(client) == ["Christmas"]
    assert archived(client)["Car"]["balance"] == "$0.00"
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$100.00", "$900.00")
    assert summary(client) == "$100.00 set aside in 1 fund · $900.00 Available"


def test_an_archived_fund_is_hidden_from_the_picker_and_takes_no_contributions(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")
    new_fund(client, "Christmas", "500")

    archive(client, car)

    assert picker_funds(client) == ["Christmas"]
    assert contribute(client, car, "50").status_code == 404
    assert cards(client)["in-funds"] == "$0.00"


def test_the_archive_lives_in_the_fund_settings(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")

    dialog = client.get(f"/funds/{car}/settings").text

    assert row(dialog, "fund-archive")["archive-note"] == "Done with this fund? Its $300.00 goes back to Available."
    assert f'hx-post="/funds/{car}/archive"' in dialog


def a_fund_with(client, fake_plaid) -> int:
    """Checking holds $2,000 and Car has $600 in it."""
    checking(client, fake_plaid, "2000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "600")
    return car


def test_a_late_refund_in_an_archived_fund_goes_to_available(client, fake_plaid):
    car = a_fund_with(client, fake_plaid)
    fake_plaid.add("refund", date="2026-12-16", amount="-50", name="JOES AUTO REFUND", pending=True)
    client.post("/sync")
    set_category(client, "refund", "Car")
    assert balance(client, "Car") == "$650.00"

    assert toast(archive(client, car))["message"] == "Archived Car. $650.00 went back to Available."
    fake_plaid.post("refund", "refund-posted", date="2026-12-17")
    fake_plaid.set_checking_balance("2050.00")
    client.post("/sync")

    assert archived(client)["Car"]["balance"] == "$0.00"
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$0.00", "$2,050.00")


def test_a_late_charge_in_an_archived_fund_comes_from_available(client, fake_plaid):
    car = a_fund_with(client, fake_plaid)
    fake_plaid.add("hold", date="2026-12-16", amount="80", name="TIRE SHOP", pending=True)
    fake_plaid.add("repair", date="2026-12-10", amount="250", name="JOES AUTO REPAIR")
    client.post("/sync")
    set_category(client, "hold", "Car")
    set_category(client, "repair", "Car")
    assert balance(client, "Car") == "$270.00"

    archive(client, car)
    fake_plaid.post("hold", "hold-posted", amount="900")  # far more than Car ever held
    fake_plaid.modify("repair", amount="400")  # the bank changes an earlier charge too
    fake_plaid.set_checking_balance("1000.00")
    client.post("/sync")

    assert archived(client)["Car"]["balance"] == "$0.00"
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$0.00", "$1,000.00")


def test_restore_brings_the_fund_back_at_zero_with_its_settings(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300", monthly="100")
    archive(client, car)

    response = restore(client, car)

    assert response.status_code == 200
    assert toast(response)["message"] == "Restored Car at $0.00. Contribute to put money back in."
    car_row = next(r for r in rows(client.get("/funds").text) if r["id"] == f"fund-{car}")
    assert (car_row["balance"], car_row["target"], car_row["monthly"]) == ("$0.00", "$1,000.00", "+$100.00 on the 1st")
    assert archived(client) == {}
    assert picker_funds(client) == ["Car"]
    assert cards(client)["available"] == "$1,000.00"
    contribute(client, car, "200")
    assert balance(client, "Car") == "$200.00"


def test_a_fund_with_no_transactions_can_be_deleted_and_its_balance_goes_back(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")

    response = delete(client, car)

    assert response.status_code == 200
    assert toast(response)["message"] == "Deleted Car. $300.00 went back to Available."
    assert active_names(client) == [] and archived(client) == {}
    assert cards(client)["available"] == "$1,000.00"
    assert picker_funds(client) == []


def test_an_archived_fund_with_no_transactions_can_be_deleted(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")
    archive(client, car)
    assert 'data-action="delete"' in client.get("/funds").text

    delete(client, car)

    assert archived(client) == {}


def test_a_fund_with_transactions_cannot_be_deleted(client, fake_plaid):
    car = a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="250", name="JOES AUTO REPAIR")
    client.post("/sync")
    set_category(client, "repair", "Car")
    assert 'data-action="delete"' not in client.get(f"/funds/{car}/settings").text

    response = delete(client, car)

    assert response.status_code == 409
    assert response.text == "Car has transactions. Archive it instead."
    assert balance(client, "Car") == "$350.00"
    archive(client, car)
    assert 'data-action="delete"' not in client.get("/funds").text
    assert delete(client, car).status_code == 409


def test_the_settings_offer_delete_only_for_a_fund_with_no_transactions(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")

    assert 'data-action="delete"' in client.get(f"/funds/{car}/settings").text


def test_a_fund_is_not_archived_or_deleted_on_the_categories_routes(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")

    client.post(f"/categories/{car}/archive", headers=HX)
    client.post(f"/categories/{car}/delete", headers=HX)

    assert balance(client, "Car") == "$300.00"


def test_the_archived_section_shows_when_every_fund_is_archived(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")

    archive(client, car)

    assert list(archived(client)) == ["Car"]
    assert "Archived funds (1)" in client.get("/funds").text


def test_a_restored_funds_history_shows_the_archive_and_the_restore(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="300")
    archive(client, car)
    restore(client, car)

    text = " ".join(client.get(f"/funds/{car}/history").text.split())

    assert "Archived" in text and "Restored at $0.00" in text
