"""A charge from an earlier month put in a Fund (Dec 2026, after #41).

A charge from the current month put in a Fund draws from it automatically,
even one dated before the Fund was created. A charge from any earlier month
draws from the Fund only when the owner says so: they are asked "Pay from this
month's <Fund> money" or "Just label it". Just labelled, it has the Fund as its
category but counts as ordinary spending in Available, as if it had a non-Fund
category. The answer is kept on the charge until its category changes.

The tests move the app's clock by hand (December 12, 2026). The fake bank uses
Plaid's sign: amount="21.67" is money out.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row, rows
from tests.test_daily import Clock
from tests.test_fund_contributions import balance, cards, contribute, fund_id, new_fund
from tests.test_fund_notices import banners
from tests.test_fund_overspend import category_id, category_of
from tests.test_undo import toast

HX = {"HX-Request": "true"}


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 12, 9, 0))


@pytest.fixture
def client(db_path, fake_plaid, clock):
    fake_plaid.set_checking_balance("4000.00")
    # History from October 1, so the Transactions page offers October and November.
    fake_plaid.add("rent", date="2026-10-01", amount="1200", name="RENT")
    with TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                               clock=clock)) as c:
        yield c


def categorize(client, plaid_id: str, name: str, scope: str = "one", answer: str = ""):
    data = {"category_id": category_id(client, name), "scope": scope}
    if answer:
        data["fund_answer"] = answer
    return client.post(f"/transactions/{plaid_id}/category", headers=HX, data=data)


def category_in(client, plaid_id: str, month: str) -> str:
    return row(client.get(f"/transactions?month={month}").text, plaid_id)["category"]


def birthdays_with(client, fake_plaid, clock, amount: str = "100") -> int:
    """A Fund created on December 12 with `amount` in it."""
    clock.now = datetime(2026, 12, 12, 10, 0)
    fund = new_fund(client, "Birthdays", "1000", start=amount)
    clock.now = datetime(2026, 12, 12, 11, 0)
    return fund


def an_october_charge(client, fake_plaid, plaid_id="toys", amount="21.67", day="2026-10-20"):
    fake_plaid.add(plaid_id, date=day, amount=amount, name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")


def test_an_earlier_month_charge_put_in_a_fund_asks_first_and_changes_nothing(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)

    response = categorize(client, "toys", "Birthdays")

    assert response.status_code == 409
    assert response.headers["Fund-Question"] == "earlier-month"
    popup = row(response.text, "earlier-month")
    assert popup["title"] == "This charge is from October"
    assert popup["pay"] == "Pay from this month’s Birthdays money"
    assert popup["pay-detail"] == "Birthdays has $100.00 now. This October charge comes out of that."
    assert popup["label"] == "Just label it"
    assert popup["label-detail"] == "Birthdays and Available don’t change. It stays counted as October spending."
    assert popup["ok"] == "OK, categorize as Birthdays"
    assert row(response.text, "earlier-toys")["name"] == "Toy Store"
    assert category_in(client, "toys", "2026-10") == "Choose a category..."
    assert balance(client, "Birthdays") == "$100.00"


def test_pay_takes_an_earlier_month_charge_from_the_fund_now(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)

    response = categorize(client, "toys", "Birthdays", answer="pay")

    assert response.status_code == 200
    assert category_in(client, "toys", "2026-10") == "Birthdays"
    assert balance(client, "Birthdays") == "$78.33"
    assert cards(client)["available"] == "$3,921.67"  # Checking $4,000 less Birthdays' $78.33
    assert banners(client) == []


def history(client, fund: int) -> list[dict]:
    return [r for r in rows(client.get(f"/funds/{fund}/history").text) if r["id"].startswith("line-")]


def test_just_label_gives_the_charge_the_fund_but_leaves_the_fund_and_available_alone(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    fund = birthdays_with(client, fake_plaid, clock)

    response = categorize(client, "toys", "Birthdays", answer="label")

    assert response.status_code == 200
    assert category_in(client, "toys", "2026-10") == "Birthdays"
    assert balance(client, "Birthdays") == "$100.00"
    assert cards(client)["available"] == "$3,900.00"
    assert banners(client) == []
    lines = history(client, fund)
    assert [(l["what"], l.get("amount", "")) for l in lines[:2]] == [
        ("Toy Store", ""), ("↳ Labelled only: $21.67 stays October spending, not paid from Birthdays", "")]


def test_a_charge_from_this_month_dated_before_the_fund_existed_draws_without_asking(client, fake_plaid, clock):
    fake_plaid.add("cake", date="2026-12-10", amount="30", name="BAKERY")
    client.post("/sync")
    birthdays_with(client, fake_plaid, clock)

    response = categorize(client, "cake", "Birthdays")

    assert response.status_code == 200
    assert balance(client, "Birthdays") == "$70.00"


def test_a_short_fund_shows_what_paying_takes_inside_the_pay_choice_with_no_overspend_popup(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid, amount="184.30")
    birthdays_with(client, fake_plaid, clock, amount="9.08")

    asked = categorize(client, "toys", "Birthdays")

    assert asked.headers["Fund-Question"] == "earlier-month"
    assert row(asked.text, "earlier-month")["pay-detail"] == (
        "Birthdays has $9.08 now: $9.08 from Birthdays, $175.22 from Available.")

    paid = categorize(client, "toys", "Birthdays", answer="pay")

    assert paid.status_code == 200  # no overspend popup after
    assert balance(client, "Birthdays") == "$0.00"
    assert banners(client) == []  # the owner saw it come out of Available


def mixed_months(client, fake_plaid, clock):
    """Nine Toy Store charges: two from December, seven from September to November."""
    days = ["2026-09-03", "2026-09-28", "2026-10-05", "2026-10-20", "2026-11-02", "2026-11-15", "2026-11-30",
            "2026-12-02", "2026-12-08"]
    for n, day in enumerate(days, 1):
        fake_plaid.add(f"toys-{n}", date=day, amount="10", name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")
    return birthdays_with(client, fake_plaid, clock)


def test_also_apply_asks_once_for_the_earlier_ones_while_this_months_draw_as_usual(client, fake_plaid, clock):
    fake_plaid.add("rent-sep", date="2026-09-01", amount="1200", name="RENT")
    mixed_months(client, fake_plaid, clock)

    asked = categorize(client, "toys-9", "Birthdays", scope="all")

    assert asked.status_code == 409
    popup = row(asked.text, "earlier-month")
    assert popup["title"] == "7 of these 9 charges are from earlier months"
    assert popup["usual"] == "The 2 from December come out of Birthdays as usual."
    assert popup["older"] == "For the 7 older ones ($70.00 total):"
    assert popup["more"] == "and 4 more"
    assert popup["label"] == "Just label them"
    assert popup["label-detail"] == ("Birthdays and Available don’t change. "
                                     "They stay counted as September, October and November spending.")
    assert [r["date"] for r in rows(asked.text) if r["id"].startswith("earlier-toys")] == [
        "Sep 3", "Sep 28", "Oct 5", "Oct 20", "Nov 2", "Nov 15", "Nov 30"]

    categorize(client, "toys-9", "Birthdays", scope="all", answer="label")

    assert balance(client, "Birthdays") == "$80.00"  # only December's two
    assert category_in(client, "toys-1", "2026-09") == "Birthdays"


def test_also_apply_paying_the_earlier_ones_draws_all_of_them(client, fake_plaid, clock):
    fake_plaid.add("rent-sep", date="2026-09-01", amount="1200", name="RENT")
    mixed_months(client, fake_plaid, clock)

    categorize(client, "toys-9", "Birthdays", scope="all", answer="pay")

    assert balance(client, "Birthdays") == "$10.00"


def test_moving_a_labelled_charge_out_and_back_asks_again(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)
    categorize(client, "toys", "Birthdays", answer="label")
    categorize(client, "toys", "Shopping")

    again = categorize(client, "toys", "Birthdays")

    assert again.status_code == 409
    assert again.headers["Fund-Question"] == "earlier-month"
    categorize(client, "toys", "Birthdays", answer="pay")
    assert balance(client, "Birthdays") == "$78.33"


def test_picking_the_same_fund_again_keeps_the_answer(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)
    categorize(client, "toys", "Birthdays", answer="label")

    again = categorize(client, "toys", "Birthdays")

    assert again.status_code == 200
    assert balance(client, "Birthdays") == "$100.00"


def test_undo_puts_back_the_answer_exactly(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)
    categorize(client, "toys", "Birthdays", answer="pay")
    moved_out = categorize(client, "toys", "Shopping")
    assert balance(client, "Birthdays") == "$100.00"

    client.post(toast(moved_out)["undo"], headers=HX)

    assert category_in(client, "toys", "2026-10") == "Birthdays"
    assert balance(client, "Birthdays") == "$78.33"


def test_undo_of_just_labelling_leaves_the_fund_as_it_was(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)
    labelled = categorize(client, "toys", "Birthdays", answer="label")

    client.post(toast(labelled)["undo"], headers=HX)

    assert category_in(client, "toys", "2026-10") == "Choose a category..."
    assert balance(client, "Birthdays") == "$100.00"


def test_the_budget_counts_a_labelled_charge_as_ordinary_spending_not_from_funds(client, fake_plaid, clock):
    an_october_charge(client, fake_plaid)
    birthdays_with(client, fake_plaid, clock)
    fake_plaid.add("cake", date="2026-10-21", amount="30", name="BAKERY")
    client.post("/sync")
    categorize(client, "toys", "Birthdays", answer="label")
    categorize(client, "cake", "Birthdays", answer="pay")

    totals = row(client.get("/?month=2026-10").text, "totals")

    assert totals["from-funds"] == "includes $30.00 spent from funds"


def toy_store_saved_to_birthdays(client, fake_plaid, clock):
    """A December Toy Store charge put in Birthdays for all like it: Toy Store -> Birthdays is saved."""
    fake_plaid.add("toys-dec", date="2026-12-05", amount="10", name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")
    birthdays_with(client, fake_plaid, clock)
    categorize(client, "toys-dec", "Birthdays", scope="all")
    assert balance(client, "Birthdays") == "$90.00"
    clock.now = datetime(2026, 12, 12, 12, 0)


def test_a_sync_labels_an_earlier_month_charge_but_waits_for_the_owner_before_it_draws(client, fake_plaid, clock):
    toy_store_saved_to_birthdays(client, fake_plaid, clock)
    fake_plaid.add("toys-nov", date="2026-11-30", amount="21.67", name="TOY STORE", merchant_name="Toy Store")

    client.post("/sync")

    assert category_in(client, "toys-nov", "2026-11") == "Birthdays"
    assert balance(client, "Birthdays") == "$90.00"
    [banner] = banners(client)
    assert banner["id"].startswith("notice-earlier-")
    assert banner["title"] == "A November charge was put in Birthdays while you weren’t here."
    assert banner["detail"] == "It is labelled Birthdays but doesn’t come out of it until you choose."


def test_a_sync_puts_a_charge_from_this_month_in_the_fund_as_usual(client, fake_plaid, clock):
    toy_store_saved_to_birthdays(client, fake_plaid, clock)
    fake_plaid.add("toys-dec-2", date="2026-12-11", amount="5", name="TOY STORE", merchant_name="Toy Store")

    client.post("/sync")

    assert balance(client, "Birthdays") == "$85.00"
    assert banners(client) == []


def earlier_dialog(client):
    [banner] = banners(client)
    dialog = client.get(f"/notices/earlier/{banner['key']}")
    return banner, dialog


def test_answering_the_notice_with_pay_draws_from_the_fund(client, fake_plaid, clock):
    toy_store_saved_to_birthdays(client, fake_plaid, clock)
    fake_plaid.add("toys-nov", date="2026-11-30", amount="21.67", name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")

    banner, dialog = earlier_dialog(client)
    popup = row(dialog.text, "earlier-month")
    assert popup["title"] == "This charge is from November"
    assert popup["pay-detail"] == "Birthdays has $90.00 now. This November charge comes out of that."
    assert popup["ok"] == "OK"

    answered = client.post(f"/notices/earlier/{banner['key']}", data={"answer": "pay"}, headers=HX)

    assert answered.status_code == 200
    assert balance(client, "Birthdays") == "$68.33"
    assert banners(client) == []


def test_answering_the_notice_with_just_label_leaves_the_fund_alone(client, fake_plaid, clock):
    toy_store_saved_to_birthdays(client, fake_plaid, clock)
    fake_plaid.add("toys-nov", date="2026-11-30", amount="21.67", name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")
    banner, _ = earlier_dialog(client)

    client.post(f"/notices/earlier/{banner['key']}", data={"answer": "label"}, headers=HX)

    assert balance(client, "Birthdays") == "$90.00"
    assert banners(client) == []
    assert category_in(client, "toys-nov", "2026-11") == "Birthdays"


def test_a_short_fund_answered_pay_from_the_notice_does_not_raise_an_overspent_banner(client, fake_plaid, clock):
    toy_store_saved_to_birthdays(client, fake_plaid, clock)
    fake_plaid.add("toys-nov", date="2026-11-30", amount="120", name="TOY STORE", merchant_name="Toy Store")
    client.post("/sync")
    banner, dialog = earlier_dialog(client)
    assert row(dialog.text, "earlier-month")["pay-detail"] == (
        "Birthdays has $90.00 now: $90.00 from Birthdays, $30.00 from Available.")

    client.post(f"/notices/earlier/{banner['key']}", data={"answer": "pay"}, headers=HX)

    assert balance(client, "Birthdays") == "$0.00"
    assert banners(client) == []


def test_a_pending_charge_keeps_its_answer_when_it_posts(client, fake_plaid, clock):
    fake_plaid.add("hold", date="2026-11-29", amount="21.67", name="TOY STORE", pending=True)
    client.post("/sync")
    birthdays_with(client, fake_plaid, clock)
    categorize(client, "hold", "Birthdays", answer="label")

    fake_plaid.post("hold", "posted")
    client.post("/sync")

    assert category_in(client, "posted", "2026-11") == "Birthdays"
    assert balance(client, "Birthdays") == "$100.00"
    assert banners(client) == []


def test_paying_an_earlier_refund_into_a_full_fund_still_asks_about_its_target(client, fake_plaid, clock):
    fake_plaid.add("return", date="2026-10-22", amount="-40", name="TOY STORE REFUND")
    client.post("/sync")
    clock.now = datetime(2026, 12, 12, 10, 0)
    new_fund(client, "Birthdays", "100", start="100")
    clock.now = datetime(2026, 12, 12, 11, 0)

    asked = categorize(client, "return", "Birthdays")
    assert asked.headers["Fund-Question"] == "earlier-month"
    assert row(asked.text, "earlier-month")["pay-detail"] == (
        "Birthdays has $100.00 now. This October refund goes into it.")
    over = categorize(client, "return", "Birthdays", answer="pay")
    assert over.status_code == 409
    assert over.headers["Fund-Question"] == "past-target"

    data = {"category_id": category_id(client, "Birthdays"), "scope": "one", "fund_answer": "pay",
            "past_target": "raise"}
    done = client.post("/transactions/return/category", headers=HX, data=data)

    assert done.status_code == 200
    assert balance(client, "Birthdays") == "$140.00"
