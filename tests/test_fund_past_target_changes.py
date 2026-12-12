"""Refunds and recategorizing past a Fund target ask first (ticket #29).

Categorizing a refund into a Fund, or moving a charge out of one, can take the
Fund past its Fund target. Before such a change the owner is asked the same
question as for a contribution: keep the Fund at its target (the rest stays in
Available) or raise the target. Their answer is recorded with the change. A
Fund is never over its target without a recorded answer: without one, it is
held at its target.

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
import itertools
from datetime import timedelta

import pytest

from financeer.app import create_app
from tests.actions import category_id
from tests.conftest import FAKE_ACCESS_TOKEN, NOW, use_funds_layout
from tests.html import row, rows
from tests.test_fund_contributions import balance, cards, checking, contribute, fund_id, new_fund, target, toast

HX = {"HX-Request": "true"}
NONE = "Choose a category..."


@pytest.fixture
def app(db_path, fake_plaid, funds_layout):
    """The clock moves on a second with every reading, so each step happens after the one before."""
    ticks = itertools.count()
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                     clock=lambda: NOW + timedelta(seconds=next(ticks)))
    use_funds_layout(app, funds_layout)
    return app


def choose(client, plaid_id: str, name: str, scope: str = "one", past_target: str = ""):
    """Pick a category in a transaction's dropdown (and answer the over-target question)."""
    data = {"category_id": category_id(client, name), "scope": scope}
    if past_target:
        data["past_target"] = past_target
    return client.post(f"/transactions/{plaid_id}/category", data=data, headers=HX)


def asked(response) -> dict:
    """The over-target question a category change answered with."""
    assert response.status_code == 409 and response.headers.get("Fund-Question") == "past-target"
    assert "HX-Trigger" not in response.headers
    return row(response.text, "past-target-change")


def category_of(client, plaid_id: str) -> str:
    return row(client.get("/transactions?month=2026-12").text, plaid_id)["category"]


def a_full_car_fund(client, fake_plaid) -> int:
    """Checking holds $2,000; Car has $1,000 of its $1,000 target."""
    checking(client, fake_plaid, "2000.00")
    return new_fund(client, "Car", "1000", start="1000")


def a_refund(client, fake_plaid, plaid_id="refund", amount="-150", name="AUTOZONE REFUND", date="2026-12-08"):
    fake_plaid.add(plaid_id, date=date, amount=amount, name=name)
    client.post("/sync")


# ---- a refund into a Fund -------------------------------------------------------

def test_a_refund_into_a_full_fund_asks_first_and_changes_nothing(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)

    question = asked(choose(client, "refund", "Car"))

    assert question["title"] == "That would go past Car’s target"
    assert question["detail"] == ("Car has $1,000.00 and its target is $1,000.00. "
                                  "This would make it $1,150.00.")
    assert question["fit"] == "Keep Car at $1,000.00 (the other $150.00 stays in Available)"
    assert question["raise"] == "Raise target to $1,150.00"
    assert category_of(client, "refund") == NONE
    assert balance(client, "Car") == "$1,000.00"


def test_keeping_the_fund_at_its_target_puts_the_rest_in_available(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)

    response = choose(client, "refund", "Car", past_target="fit")

    assert response.status_code == 200 and toast(response)["undo"]
    assert category_of(client, "refund") == "Car"
    assert balance(client, "Car") == "$1,000.00"
    assert target(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"


def test_raising_the_target_puts_the_whole_refund_in_the_fund(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)

    response = choose(client, "refund", "Car", past_target="raise")

    assert response.status_code == 200
    assert category_of(client, "refund") == "Car"
    assert balance(client, "Car") == "$1,150.00"
    assert target(client, "Car") == "$1,150.00"
    assert cards(client)["available"] == "$850.00"


def test_a_refund_that_fits_is_not_asked_about(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    new_fund(client, "Car", "1000", start="800")
    a_refund(client, fake_plaid)

    response = choose(client, "refund", "Car")

    assert response.status_code == 200 and "Fund-Question" not in response.headers
    assert balance(client, "Car") == "$950.00"


def test_the_question_offers_only_raising_for_a_partly_full_fund_too(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    new_fund(client, "Car", "1000", start="900")
    a_refund(client, fake_plaid)

    question = asked(choose(client, "refund", "Car"))

    assert question["fit"] == "Keep Car at $1,000.00 (the other $50.00 stays in Available)"
    assert question["raise"] == "Raise target to $1,050.00"


def test_undoing_a_raised_refund_puts_the_target_back(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)
    response = choose(client, "refund", "Car", past_target="raise")

    client.post(toast(response)["undo"], headers=HX)

    assert category_of(client, "refund") == NONE
    assert balance(client, "Car") == "$1,000.00"
    assert target(client, "Car") == "$1,000.00"


# ---- moving a charge out of a Fund ------------------------------------------------

def a_refilled_car_fund_with_a_charge(client, fake_plaid) -> int:
    """Car ($1,000 target) was full, a $200 repair came out of it, and the owner topped it back up."""
    car = a_full_car_fund(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-03", amount="200", name="JOES AUTO REPAIR")
    client.post("/sync")
    choose(client, "repair", "Car")
    contribute(client, car, "200")
    return car


def test_moving_a_charge_out_of_a_fund_past_its_target_asks_first(client, fake_plaid):
    a_refilled_car_fund_with_a_charge(client, fake_plaid)

    question = asked(choose(client, "repair", "Shopping"))

    assert question["detail"] == ("Car has $1,000.00 and its target is $1,000.00. "
                                  "This would make it $1,200.00.")
    assert question["raise"] == "Raise target to $1,200.00"
    assert category_of(client, "repair") == "Car"


def test_moving_a_charge_out_and_keeping_the_fund_at_its_target(client, fake_plaid):
    a_refilled_car_fund_with_a_charge(client, fake_plaid)

    choose(client, "repair", "Shopping", past_target="fit")

    assert category_of(client, "repair") == "Shopping"
    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"


def test_moving_a_charge_out_and_raising_the_target(client, fake_plaid):
    a_refilled_car_fund_with_a_charge(client, fake_plaid)

    choose(client, "repair", "Shopping", past_target="raise")

    assert category_of(client, "repair") == "Shopping"
    assert balance(client, "Car") == "$1,200.00"
    assert target(client, "Car") == "$1,200.00"
    assert cards(client)["available"] == "$800.00"


def test_the_suggestion_button_asks_too(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-03", amount="200", name="JOES AUTO REPAIR",
                   category="TRANSPORTATION", category_detail="TRANSPORTATION_GAS")
    client.post("/sync")
    choose(client, "repair", "Car")
    contribute(client, fund_id(client, "Car"), "200")

    response = client.post("/transactions/repair/suggestion", headers=HX)
    asked(response)
    client.post("/transactions/repair/suggestion", data={"past_target": "fit"}, headers=HX)

    assert category_of(client, "repair") == "Gas"
    assert balance(client, "Car") == "$1,000.00"


# ---- bulk changes -------------------------------------------------------------------

def test_also_apply_to_others_asks_when_together_they_go_past_the_target(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    new_fund(client, "Car", "1000", start="900")
    a_refund(client, fake_plaid, "r1", "-60", date="2026-12-02")
    a_refund(client, fake_plaid, "r2", "-60", date="2026-12-09")

    question = asked(choose(client, "r2", "Car", scope="all"))

    assert question["detail"] == ("Car has $900.00 and its target is $1,000.00. "
                                  "This would make it $1,020.00.")
    assert question["raise"] == "Raise target to $1,020.00"
    assert category_of(client, "r1") == NONE and category_of(client, "r2") == NONE


def test_bulk_changes_record_the_answer_with_the_change(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    new_fund(client, "Car", "1000", start="900")
    a_refund(client, fake_plaid, "r1", "-60", date="2026-12-02")
    a_refund(client, fake_plaid, "r2", "-60", date="2026-12-09")

    choose(client, "r2", "Car", scope="all", past_target="raise")

    assert category_of(client, "r1") == "Car" and category_of(client, "r2") == "Car"
    assert balance(client, "Car") == "$1,020.00"
    assert target(client, "Car") == "$1,020.00"


# ---- never over a target without an answer -------------------------------------------

def test_without_an_answer_a_fund_is_held_at_its_target(client, fake_plaid):
    # A saved categorization puts a refund into a full Fund during a sync: nobody is asked.
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid, "r1", "-10", date="2026-12-01")
    choose(client, "r1", "Car", scope="all", past_target="fit")
    available = cards(client)["available"]
    a_refund(client, fake_plaid, "r2", "-150", date="2026-12-09")

    assert category_of(client, "r2") == "Car"
    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == available


def test_the_bank_removing_a_charge_never_takes_a_fund_past_its_target(client, fake_plaid):
    a_refilled_car_fund_with_a_charge(client, fake_plaid)

    fake_plaid.remove("repair")
    client.post("/sync")

    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"


def test_an_unknown_answer_is_asked_again(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)

    asked(choose(client, "refund", "Car", past_target="maybe"))


def test_a_top_up_after_a_charge_that_day_is_not_held_back(client, fake_plaid):
    # The charge is dated today: it counts from when the app saw it, before the top-up.
    car = a_full_car_fund(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-15", amount="200", name="JOES AUTO REPAIR")
    client.post("/sync")
    choose(client, "repair", "Car")

    contribute(client, car, "200")

    assert balance(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$1,000.00"


def test_an_answer_for_a_pending_refund_holds_once_it_posts(client, fake_plaid):
    a_full_car_fund(client, fake_plaid)
    fake_plaid.add("hold", date="2026-12-15", amount="-150", name="AUTOZONE REFUND", pending=True)
    client.post("/sync")
    choose(client, "hold", "Car", past_target="raise")

    fake_plaid.post("hold", "posted")
    client.post("/sync")

    assert category_of(client, "posted") == "Car"
    assert balance(client, "Car") == "$1,150.00"
    assert target(client, "Car") == "$1,150.00"


# ---- History and the Budget page's Funds section (#34, #36) -----------------------

def test_a_refund_held_at_the_target_reconciles_in_history_and_the_budget_page(client, fake_plaid):
    from tests.test_budget_funds import section_row
    from tests.test_fund_history import history
    car = a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)
    choose(client, "refund", "Car", past_target="fit")

    lines = [(line["what"], line.get("amount")) for line in history(client, car)]
    assert lines[:2] == [("AUTOZONE REFUND", "+$150.00"),
                         ("↳ Car was at its target, so $150.00 stayed in Available", None)]
    month = section_row(client, "2026-12", "Car")
    assert (month["start"], month["added"], month["spent"], month["end"]) == (
        "$0.00", "+$1,000.00", "+$150.00", "$1,000.00")
    assert month["held-at-target"] == "$150.00 stayed in Available: the fund was at its target"


def test_a_refund_that_raised_the_target_has_nothing_held(client, fake_plaid):
    from tests.test_budget_funds import section_row
    a_full_car_fund(client, fake_plaid)
    a_refund(client, fake_plaid)
    choose(client, "refund", "Car", past_target="raise")

    month = section_row(client, "2026-12", "Car")
    assert month["end"] == "$1,150.00"
    assert "held-at-target" not in month


def test_one_change_taking_two_funds_past_their_targets_asks_about_both(client, fake_plaid):
    checking(client, fake_plaid, "3000.00")
    car = new_fund(client, "Car", "1000", start="1000")
    christmas = new_fund(client, "Christmas", "500", start="500")
    fake_plaid.add("a", date="2026-12-03", amount="200", name="JOES AUTO REPAIR")
    fake_plaid.add("b", date="2026-12-04", amount="100", name="JOES AUTO REPAIR")
    client.post("/sync")
    choose(client, "a", "Car")
    choose(client, "b", "Christmas", scope="all")  # not set one by one, so a later "Also apply" includes it
    contribute(client, car, "200")
    contribute(client, christmas, "100")

    response = choose(client, "a", "Shopping", scope="all")

    question = asked(response)
    assert question["title"] == "That would go past 2 funds’ targets"
    assert question["raise"] == "Raise the targets"
    listed = {r["id"]: r["detail"] for r in rows(response.text) if r["id"].startswith("past-target-fund-")}
    assert listed == {
        f"past-target-fund-{car}": "Car has $1,000.00 and its target is $1,000.00. This would make it $1,200.00.",
        f"past-target-fund-{christmas}": ("Christmas has $500.00 and its target is $500.00. "
                                          "This would make it $600.00."),
    }

    choose(client, "a", "Shopping", scope="all", past_target="raise")

    assert category_of(client, "a") == "Shopping" and category_of(client, "b") == "Shopping"
    assert (balance(client, "Car"), target(client, "Car")) == ("$1,200.00", "$1,200.00")
    assert (balance(client, "Christmas"), target(client, "Christmas")) == ("$600.00", "$600.00")
