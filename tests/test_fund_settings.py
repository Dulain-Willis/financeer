"""Fund settings (ticket #25): rename a Fund, change its Fund target, change or
clear its Monthly fund contribution. Lowering the target below the Current fund
balance says how much goes back to Available, and saving sends it there."""
from tests.html import row, rows
from tests.test_fund_contributions import HX, balance, cards, checking, contribute, new_fund, summary, target, toast
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)


def fund_row(client, name: str) -> dict:
    return next(r for r in rows(client.get("/funds").text) if r["id"].startswith("fund-") and r["name"] == name)


def save(client, fund: int, name: str, target: str, monthly: str = ""):
    return client.post(f"/funds/{fund}/settings", data={"name": name, "target": target, "monthly": monthly},
                       headers=HX)


def test_settings_change_the_name_target_and_monthly_amount(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", monthly="50")

    response = save(client, car, "Car repairs", "1,200", "75")

    assert response.status_code == 200
    changed = fund_row(client, "Car repairs")
    assert (changed["target"], changed["monthly"]) == ("$1,200.00", "+$75.00 on the 1st")
    assert toast(response)["message"] == "Saved Car repairs."


def test_clearing_the_monthly_amount_leaves_the_fund_filling_by_hand(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", monthly="50")

    save(client, car, "Car", "800", "")

    assert fund_row(client, "Car")["monthly"] == "No monthly contribution"


def test_the_settings_dialog_starts_with_the_funds_current_settings(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", monthly="50")

    dialog = row(client.get(f"/funds/{car}/settings", headers=HX).text, "fund-settings")

    assert (dialog["title"], dialog["hint"]) == ("Car settings", "Monthly contributions stop once the balance reaches it.")


def test_settings_are_in_each_funds_menu(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800")

    page = client.get("/funds").text

    assert f'hx-get="/funds/{car}/settings"' in page


def test_refused_settings_change_nothing_and_say_why(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", monthly="50")
    new_fund(client, "Christmas", "500")

    cases = [("", "800", "50", "Enter a name for the fund."),
             ("Car", "", "50", "Enter a target, like 1000."),
             ("Car", "lots", "50", "Enter a target, like 1000."),
             ("Car", "800", "-5", "Enter a monthly amount, like 100, or leave it empty.")]
    for name, typed_target, monthly, why in cases:
        response = save(client, car, name, typed_target, monthly)
        assert response.status_code == 422
        assert row(response.text, "fund-settings")["error"] == why

    taken = save(client, car, "christmas", "800", "50")
    assert taken.status_code == 422
    assert "already" in row(taken.text, "fund-settings")["error"]
    unchanged = fund_row(client, "Car")
    assert (unchanged["target"], unchanged["monthly"]) == ("$800.00", "+$50.00 on the 1st")


def test_lowering_the_target_below_the_balance_warns_with_the_amount_first(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="500")

    hint = client.post(f"/funds/{car}/settings/hint", data={"target": "300"}, headers=HX).text
    unchanged = client.post(f"/funds/{car}/settings/hint", data={"target": "600"}, headers=HX).text

    assert "Lower than the balance: $200.00 goes back to Available." in hint
    assert "Lower than the balance" not in unchanged
    assert balance(client, "Car") == "$500.00"


def test_saving_a_target_below_the_balance_sends_the_extra_back_to_available(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="500")

    response = save(client, car, "Car", "300")

    assert toast(response)["message"] == "Saved Car. $200.00 went back to Available."
    assert (balance(client, "Car"), target(client, "Car")) == ("$300.00", "$300.00")
    assert (cards(client)["in-funds"], cards(client)["available"]) == ("$300.00", "$700.00")
    assert summary(client) == "$300.00 set aside in 1 fund · $700.00 Available"


def test_raising_the_target_again_later_does_not_bring_the_money_back(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="500")
    save(client, car, "Car", "300")

    save(client, car, "Car", "900")

    assert balance(client, "Car") == "$300.00"
    assert contribute(client, car, "600").status_code == 200
    assert balance(client, "Car") == "$900.00"


def test_without_javascript_a_refused_change_shows_the_page_with_settings_open(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "800", start="500")

    response = client.post(f"/funds/{car}/settings", data={"name": "Car", "target": "300", "monthly": "abc"})

    assert response.status_code == 422
    dialog = row(response.text, "fund-settings")
    assert dialog["error"] == "Enter a monthly amount, like 100, or leave it empty."
    assert dialog["hint"] == "Lower than the balance: $200.00 goes back to Available."
    assert balance(client, "Car") == "$500.00"
