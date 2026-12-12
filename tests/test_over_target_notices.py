"""Over a target without you (ticket #30).

When something pushes a Fund past its Fund target with nobody there (a saved
categorization during sync, the bank removing a charge that was in the Fund,
an Undo), the Fund is held at its target and the extra stays in Available. A
banner offers "Keep it in Available" or "Raise target to $Y" and stays until
answered.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
import json

from tests.test_fund_contributions import balance, cards, target, toast
from tests.test_fund_notices import banners, answer
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)
from tests.test_fund_past_target_changes import (  # noqa: F401  (app: a clock that ticks on every reading)
    a_full_car_fund, a_refilled_car_fund_with_a_charge, a_refund, app, choose)

HX = {"HX-Request": "true"}


def a_refund_during_sync(client, fake_plaid):
    """Car is full ($1,000 of $1,000; Available $1,000; the fake bank's
    Checking balance stays at $2,000). A saved categorization
    puts a $200 refund into it during the nightly sync."""
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid, "r1", "-10", date="2026-12-01")
    choose(client, "r1", "Car", scope="all", past_target="fit")
    a_refund(client, fake_plaid, "r2", "-200", date="2026-12-09")


def test_a_refund_during_sync_holds_the_fund_at_its_target_and_shows_a_banner(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)

    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"
    [banner] = banners(client)
    assert banner["title"] == "A $200.00 refund went into Car, which was already at its $1,000.00 target."
    assert banner["detail"] == "Car is kept at $1,000.00 and the $200.00 is in Available until you choose."
    assert banner["keep"] == "Keep it in Available"
    assert banner["raise"] == "Raise target to $1,200.00"


def test_the_banner_stays_until_answered(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)

    client.post("/sync")
    for page in ["/", "/transactions", "/funds", "/categories", "/settings"]:
        assert [b["kind"] for b in banners(client, page)] == ["target"], page


def test_keeping_it_in_available_removes_the_banner_and_moves_no_money(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)

    response = answer(client, banners(client)[0], "keep")

    assert response.status_code == 200
    assert toast(response)["message"] == "Kept Car at $1,000.00; the $200.00 stays in Available."
    assert banners(client) == []
    assert balance(client, "Car") == "$1,000.00"
    assert target(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"
    client.post("/sync")
    assert banners(client) == []


def test_raising_the_target_removes_the_banner_and_puts_the_money_in_the_fund(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)

    response = answer(client, banners(client)[0], "raise")

    # Money moved: the page reloads (every number on it changes), then shows the toast.
    assert json.loads(response.headers["HX-Trigger"])["reloadWithToast"]["message"] == "Car’s target is now $1,200.00."
    assert banners(client) == []
    assert balance(client, "Car") == "$1,200.00"
    assert target(client, "Car") == "$1,200.00"
    assert cards(client)["available"] == "$800.00"


def test_the_bank_removing_a_charge_shows_a_banner(client, fake_plaid):
    a_refilled_car_fund_with_a_charge(client, fake_plaid)  # Car $1,000 of $1,000 after a $200 repair and top-up

    fake_plaid.remove("repair")
    client.post("/sync")

    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"
    [banner] = banners(client)
    assert banner["title"] == "Car went $200.00 past its $1,000.00 target while you weren't here."
    assert banner["detail"] == "Car is kept at $1,000.00 and the $200.00 is in Available until you choose."

    answer(client, banner, "raise")

    assert balance(client, "Car") == "$1,200.00"
    assert cards(client)["available"] == "$800.00"
    assert banners(client) == []


def test_an_undo_that_takes_a_fund_past_its_target_shows_a_banner(client, fake_plaid):
    # The repair is moved out of Car (owner keeps Car at its target), then that move is undone
    # and the repair goes back in; Undoing it again, from Recent changes, has no popup.
    a_full_car_fund(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-03", amount="200", name="JOES AUTO REPAIR")
    client.post("/sync")
    moved_in = choose(client, "repair", "Car")  # Car $800
    a_refund(client, fake_plaid, "refund", "-200", date="2026-12-10")
    choose(client, "refund", "Car")  # Car back at $1,000, no question
    assert banners(client) == []

    client.post(toast(moved_in)["undo"], headers=HX)  # the repair leaves Car: the refund now overfills it

    assert balance(client, "Car") == "$1,000.00"
    [banner] = banners(client)
    assert banner["title"] == "A $200.00 refund went into Car, which was already at its $1,000.00 target."

    answer(client, banner, "keep")

    assert banners(client) == []
    assert balance(client, "Car") == "$1,000.00"


def test_a_refund_answered_in_the_popup_shows_no_banner(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)

    choose(client, "refund", "Car", past_target="fit")

    assert banners(client) == []


def test_more_past_the_target_later_shows_a_new_banner_for_the_extra(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)
    answer(client, banners(client)[0], "keep")

    a_refund(client, fake_plaid, "r3", "-50", date="2026-12-11")

    [banner] = banners(client)
    assert banner["title"] == "A $50.00 refund went into Car, which was already at its $1,000.00 target."


def test_an_answer_to_a_banner_that_changed_is_refused(client, fake_plaid):
    a_refund_during_sync(client, fake_plaid)
    seen = banners(client)[0]
    a_refund(client, fake_plaid, "r3", "-50", date="2026-12-11")

    response = answer(client, seen, "raise")

    assert response.status_code == 422
    assert balance(client, "Car") == "$1,000.00"
    [banner] = banners(client)
    assert banner["raise"] == "Raise target to $1,250.00"
