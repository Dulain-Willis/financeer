"""Fund contributions and Fund withdrawals by hand (ticket #23).

Money moves only in the app: Available is the Checking balance minus every
Current fund balance, and each Current fund balance comes from the Fund's history.
"""
import json

from tests.html import row, rows
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)

HX = {"HX-Request": "true"}


def checking(client, fake_plaid, dollars: str):
    """The bank says checking holds `dollars`, and the app has synced."""
    fake_plaid.set_checking_balance(dollars)
    client.post("/sync")


def new_fund(client, name: str, target: str, start: str = "", monthly: str = "") -> int:
    client.post("/funds", data={"name": name, "target": target, "monthly": monthly, "start": start})
    return fund_id(client, name)


def fund_id(client, name: str) -> int:
    return next(int(r["id"].removeprefix("fund-")) for r in rows(client.get("/funds").text)
                if r["id"].startswith("fund-") and r["name"] == name)


def balance(client, name: str) -> str:
    return next(r["balance"] for r in rows(client.get("/funds").text)
                if r["id"].startswith("fund-") and r["name"] == name)


def target(client, name: str) -> str:
    return next(r["target"] for r in rows(client.get("/funds").text)
                if r["id"].startswith("fund-") and r["name"] == name)


def summary(client) -> str:
    return row(client.get("/funds").text, "funds-summary")["summary"]


def cards(client) -> dict:
    return row(client.get("/").text, "balance")


def contribute(client, fund: int, amount: str):
    return client.post(f"/funds/{fund}/contribute", data={"amount": amount}, headers=HX)


def withdraw(client, fund: int, amount: str):
    return client.post(f"/funds/{fund}/withdraw", data={"amount": amount}, headers=HX)


def toast(response) -> dict:
    return json.loads(response.headers["HX-Trigger"])["showToast"]


def test_contributing_moves_money_from_available_into_the_fund(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")

    response = contribute(client, car, "250")

    assert response.status_code == 200
    assert balance(client, "Car") == "$250.00"
    assert cards(client)["in-funds"] == "$250.00"
    assert cards(client)["available"] == "$750.00"


def test_withdrawing_moves_money_from_the_fund_back_into_available(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")
    contribute(client, car, "250")

    response = withdraw(client, car, "100.50")

    assert response.status_code == 200
    assert balance(client, "Car") == "$149.50"
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$149.50", "$850.50")


def test_the_toast_names_the_contribution_or_withdrawal_and_offers_undo(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")

    contributed = toast(contribute(client, car, "250"))
    withdrew = toast(withdraw(client, car, "50"))

    assert contributed["message"] == "Contributed $250.00 to Car."
    assert withdrew["message"] == "Withdrew $50.00 from Car into Available."
    assert contributed["undo"] and withdrew["undo"]


def test_a_contribution_above_available_is_refused(client, fake_plaid):
    checking(client, fake_plaid, "300.00")
    car = new_fund(client, "Car", "1000")
    trip = new_fund(client, "Trip", "1000")
    contribute(client, car, "200")

    response = contribute(client, trip, "100.01")

    assert response.status_code == 422
    assert "Only $100.00 is available." in response.text
    assert balance(client, "Trip") == "$0.00"


def test_a_contribution_before_the_checking_balance_is_known_is_refused(client):
    car = new_fund(client, "Car", "1000")

    response = contribute(client, car, "10")

    assert response.status_code == 422
    assert "refresh to read your Checking balance" in response.text
    assert balance(client, "Car") == "$0.00"


def test_a_withdrawal_above_the_balance_is_refused(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "200")

    response = withdraw(client, car, "200.01")

    assert response.status_code == 422
    assert "Car only has $200.00." in response.text
    assert balance(client, "Car") == "$200.00"


def test_an_amount_that_is_not_one_is_refused(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")

    for typed in ("", "0", "lots", "-5", "1.234"):
        response = contribute(client, car, typed)
        assert response.status_code == 422 and "Enter an amount, like 50." in response.text
    assert balance(client, "Car") == "$0.00"


def test_a_contribution_past_the_target_asks_first_instead_of_contributing(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "900")

    response = contribute(client, car, "150")

    assert response.status_code == 200 and "HX-Trigger" not in response.headers
    question = row(response.text, "past-target")
    assert question["title"] == "That would go past Car’s target"
    assert question["detail"] == "Car has $900.00 and its target is $1,000.00. Adding $150.00 would make it $1,050.00."
    assert question["fit"] == "Add only $100.00 (up to target)"
    assert question["raise"] == "Raise target to $1,050.00"
    assert balance(client, "Car") == "$900.00"
    assert target(client, "Car") == "$1,000.00"


def answer(client, fund: int, amount: str, choice: str):
    """The owner's answer to the over-target question."""
    return client.post(f"/funds/{fund}/contribute", data={"amount": amount, "past_target": choice}, headers=HX)


def test_add_only_up_to_the_target_adds_just_what_fits(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "900")

    response = answer(client, car, "150", "fit")

    assert response.status_code == 200
    assert toast(response)["message"] == "Contributed $100.00 to Car."
    assert balance(client, "Car") == "$1,000.00"
    assert target(client, "Car") == "$1,000.00"
    assert cards(client)["available"] == "$4,000.00"


def test_raise_target_raises_the_target_and_adds_the_full_amount(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "900")

    response = answer(client, car, "150", "raise")

    assert response.status_code == 200
    assert toast(response)["message"] == "Contributed $150.00 to Car. Its target is now $1,050.00."
    assert balance(client, "Car") == "$1,050.00"
    assert target(client, "Car") == "$1,050.00"
    assert cards(client)["available"] == "$3,950.00"


def test_a_full_fund_can_only_raise_its_target(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000", start="1000")

    question = row(contribute(client, car, "50").text, "past-target")
    still_full = answer(client, car, "50", "fit")

    assert "fit" not in question and question["raise"] == "Raise target to $1,050.00"
    assert "past-target" in [r["id"] for r in rows(still_full.text)]
    assert balance(client, "Car") == "$1,000.00"


def test_the_raised_target_holds_for_later_contributions(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    answer(client, car, "1200", "raise")
    withdraw(client, car, "200")

    response = contribute(client, car, "200")

    assert toast(response)["message"] == "Contributed $200.00 to Car."
    assert balance(client, "Car") == "$1,200.00"


def test_cancel_changes_nothing(client, fake_plaid):
    # Cancel only closes the question; nothing was recorded when it was asked.
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "900")

    contribute(client, car, "150")

    assert (balance(client, "Car"), target(client, "Car")) == ("$900.00", "$1,000.00")
    assert cards(client)["available"] == "$4,100.00"


def test_more_than_available_is_refused_before_asking_about_the_target(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "500")

    for response in (contribute(client, car, "1500"), answer(client, car, "1500", "raise")):
        assert response.status_code == 422 and "Only $1,000.00 is available." in response.text
    assert (balance(client, "Car"), target(client, "Car")) == ("$0.00", "$500.00")


def test_a_plain_post_past_the_target_shows_the_page_with_the_question_open(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")

    response = client.post(f"/funds/{car}/contribute", data={"amount": "1500"})

    assert response.status_code == 200 and "data-open" in response.text
    assert row(response.text, "past-target")["raise"] == "Raise target to $1,500.00"


def test_a_refused_plain_post_shows_the_page_with_the_dialog_open(client, fake_plaid):
    checking(client, fake_plaid, "100.00")
    car = new_fund(client, "Car", "1000")

    response = client.post(f"/funds/{car}/contribute", data={"amount": "500"})

    assert response.status_code == 422
    assert 'id="dialog"' in response.text and "data-open" in response.text
    assert "Only $100.00 is available." in response.text


def test_the_dialogs_say_what_is_available_and_what_the_fund_has(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")
    contribute(client, car, "250")

    contribute_hint = row(client.get(f"/funds/{car}/contribute").text, "fund-dialog")
    withdraw_dialog = client.get(f"/funds/{car}/withdraw").text

    assert "Contribute to Car" in client.get(f"/funds/{car}/contribute").text
    assert "$750.00 Available" in contribute_hint["hint"] and "Car has $250.00 of $800.00" in contribute_hint["hint"]
    assert "Withdraw from Car" in withdraw_dialog and "Car has $250.00." in withdraw_dialog


def test_withdraw_is_disabled_for_an_empty_fund(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    new_fund(client, "Car", "800")

    html = client.get("/funds").text

    assert 'data-action="withdraw"' in html
    assert html.split('data-action="withdraw"')[1].split(">")[0].rstrip().endswith("disabled")


def test_a_new_fund_can_start_with_an_amount_from_available(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")

    new_fund(client, "Car", "800", start="300")

    assert balance(client, "Car") == "$300.00"
    assert cards(client)["available"] == "$700.00"


def test_a_starting_amount_above_available_or_above_the_target_is_refused(client, fake_plaid):
    checking(client, fake_plaid, "500.00")

    above_available = client.post("/funds", data={"name": "Car", "target": "800", "start": "600"}, headers=HX)
    above_target = client.post("/funds", data={"name": "Car", "target": "300", "start": "400"}, headers=HX)
    not_an_amount = client.post("/funds", data={"name": "Car", "target": "300", "start": "abc"}, headers=HX)

    assert above_available.status_code == above_target.status_code == not_an_amount.status_code == 422
    assert "Only $500.00 is available." in above_available.text
    assert "The starting amount is more than the target." in above_target.text
    assert "Enter a starting amount" in not_an_amount.text
    assert 'value="600"' in above_available.text  # what was typed stays
    assert "No funds yet" in client.get("/funds").text


def test_the_funds_page_sums_up_what_is_set_aside_and_available(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    new_fund(client, "Car", "800", start="300")
    assert summary(client) == "$300.00 set aside in 1 fund · $1,700.00 Available"

    new_fund(client, "Trip", "800", start="450.25")

    assert summary(client) == "$750.25 set aside in 2 funds · $1,249.75 Available"


def test_the_summary_comes_back_with_each_change(client, fake_plaid):
    checking(client, fake_plaid, "2000.00")
    car = new_fund(client, "Car", "800")

    response = contribute(client, car, "100")

    assert row(response.text, "funds-summary")["summary"] == "$100.00 set aside in 1 fund · $1,900.00 Available"


def test_undo_right_after_a_contribution_restores_the_previous_balances(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="100")
    undo_url = toast(contribute(client, car, "250"))["undo"]

    response = client.post(undo_url, headers=HX)

    assert response.status_code == 200
    assert toast(response)["message"] == "Contribution undone"
    assert row(response.text, f"fund-{car}")["balance"] == "$100.00"
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$100.00", "$900.00")


def test_undo_right_after_a_withdrawal_restores_the_previous_balances(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="300")
    undo_url = toast(withdraw(client, car, "120"))["undo"]

    client.post(undo_url, headers=HX)

    assert balance(client, "Car") == "$300.00"
    assert cards(client)["available"] == "$700.00"


def test_undo_twice_does_nothing_more(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="100")
    undo_url = toast(contribute(client, car, "250"))["undo"]
    client.post(undo_url, headers=HX)

    again = client.post(undo_url, headers=HX)

    assert again.status_code == 404
    assert balance(client, "Car") == "$100.00"


def test_undo_is_refused_once_the_fund_has_a_later_entry(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")
    first_undo = toast(contribute(client, car, "250"))["undo"]
    contribute(client, car, "50")

    response = client.post(first_undo, headers=HX)

    assert response.status_code == 409 and "Car changed since" in response.text
    assert balance(client, "Car") == "$300.00"


def test_undo_is_refused_after_the_fund_was_archived(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="300")
    undo_url = toast(withdraw(client, car, "100"))["undo"]
    client.post(f"/funds/{car}/archive", headers=HX)

    response = client.post(undo_url, headers=HX)

    assert response.status_code == 409
    assert cards(client)["available"] == "$1,000.00"


def test_undoing_a_withdrawal_is_refused_when_available_no_longer_covers_it(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000", start="500")
    trip = new_fund(client, "Trip", "1000")
    undo_url = toast(withdraw(client, car, "400"))["undo"]
    contribute(client, trip, "800")

    response = client.post(undo_url, headers=HX)

    assert response.status_code == 409 and "Only $100.00 is available." in response.text
    assert balance(client, "Car") == "$100.00"


def test_balances_come_from_the_history_so_a_new_balance_from_the_bank_only_moves_available(
        db_path, fake_plaid, client):
    from fastapi.testclient import TestClient

    from financeer.app import create_app
    from tests.conftest import FAKE_ACCESS_TOKEN, NOW

    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="100")
    contribute(client, car, "250")
    withdraw(client, car, "50")
    checking(client, fake_plaid, "1500.00")

    with TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                               clock=lambda: NOW)) as restarted:
        assert balance(restarted, "Car") == "$300.00"
        assert (cards(restarted)["in-funds"], cards(restarted)["available"]) == ("$300.00", "$1,200.00")


def test_undo_after_raising_the_target_also_puts_the_target_back(client, fake_plaid):
    checking(client, fake_plaid, "5000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "900")
    raised = answer(client, car, "150", "raise")

    client.post(toast(raised)["undo"], headers=HX)

    assert (balance(client, "Car"), target(client, "Car")) == ("$900.00", "$1,000.00")
    assert cards(client)["available"] == "$4,100.00"
