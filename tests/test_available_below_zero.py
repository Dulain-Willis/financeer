"""Available below $0 (ticket #31).

Available is the Checking balance minus every Current fund balance. It goes
below $0 when the bank's balance drops under what is set aside (money set aside
in funds was spent). A banner says so, with "Cover from a fund" (Fund
withdrawals from one or more Funds) and "Leave it" (no banner until Available
is back at or above $0). The Budget page's Available card stays red with a
"Cover from a fund" link while negative. The app never changes Funds on its own.
"""
import json
from datetime import datetime

from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import row, rows
from tests.test_daily import CHECK_EVERY, Clock
from tests.test_fund_contributions import HX, balance, cards, checking, contribute, new_fund, toast
from tests.test_fund_notices import PAGES, answer, banners
from tests.test_monthly_fund_contributions import synced


def set_aside(client, fake_plaid) -> tuple[int, int]:
    """Checking holds $4,000: $1,000 in Car and $3,000 in Emergency."""
    checking(client, fake_plaid, "4000.00")
    car = new_fund(client, "Car", "2000")
    contribute(client, car, "1000")
    emergency = new_fund(client, "Emergency", "5000")
    contribute(client, emergency, "3000")
    return car, emergency


def dip(client, fake_plaid, dollars: str = "3500.00"):
    """Rent posts: the bank now says checking holds `dollars` (default: Available -$500)."""
    checking(client, fake_plaid, dollars)


def negative_banners(client, page: str = "/funds") -> list[dict]:
    return [b for b in banners(client, page) if b["kind"] == "negative"]


def cover_dialog(client) -> dict:
    page = client.get("/funds/cover").text
    return {"dialog": row(page, "cover"), "after": row(page, "cover-after")["after"], "funds": [r for r in rows(page) if r["id"].startswith("cover-fund-")]}


def cover(client, amounts: dict[int, str], htmx: bool = True):
    return client.post("/funds/cover", data={f"fund-{fund}": amount for fund, amount in amounts.items()},
                       headers=HX if htmx else {})


def test_no_banner_while_available_is_at_or_above_zero(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid, "4000.00")

    assert negative_banners(client) == []


def test_the_banner_appears_on_every_page_when_available_goes_below_zero(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    for page in PAGES:
        [banner] = negative_banners(client, page)
        assert banner["title"] == "Available is -$500.00.", page
        assert banner["detail"] == "You have spent $500.00 that was set aside in funds."
        assert banner["cover"] == "Cover from a fund"
        assert banner["leave"] == "Leave it"


def test_the_app_never_changes_funds_on_its_own(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    assert balance(client, "Car") == "$1,000.00"
    assert balance(client, "Emergency") == "$3,000.00"
    assert cards(client)["available"] == "-$500.00"


def test_the_cover_dialog_lists_each_fund_with_money_and_says_what_is_available(client, fake_plaid):
    set_aside(client, fake_plaid)
    new_fund(client, "Empty", "100")
    dip(client, fake_plaid)

    shown = cover_dialog(client)

    assert shown["dialog"]["title"] == "Cover -$500.00 from a fund"
    assert shown["after"] == "Available after: -$500.00"
    assert [(f["name"], f["has"]) for f in shown["funds"]] == [("Car", "has $1,000.00"),
                                                               ("Emergency", "has $3,000.00")]


def test_the_hint_says_what_available_will_be_afterwards(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    hint = client.post("/funds/cover/hint", data={f"fund-{car}": "200", f"fund-{emergency}": "400"}).text

    assert row(hint, "cover-after")["after"] == "Available after: $100.00"


def test_covering_withdraws_from_the_chosen_funds_and_updates_available(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = cover(client, {car: "200", emergency: "300"})

    assert response.status_code == 200
    # Every number on the page changed: it reloads, then shows the toast.
    assert json.loads(response.headers["HX-Trigger"])["reloadWithToast"]["message"] == \
        "Withdrew $500.00 into Available."
    assert balance(client, "Car") == "$800.00"
    assert balance(client, "Emergency") == "$2,700.00"
    assert cards(client)["available"] == "$0.00"
    assert negative_banners(client) == []


def test_covering_from_one_fund_leaves_the_others_alone(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    cover(client, {car: "500", emergency: ""})

    assert balance(client, "Car") == "$500.00"
    assert balance(client, "Emergency") == "$3,000.00"
    assert cards(client)["available"] == "$0.00"


def test_covering_more_than_a_fund_has_is_refused_and_changes_nothing(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = cover(client, {car: "1200", emergency: "300"})

    assert response.status_code == 422
    assert row(response.text, "cover")["error"] == "Car only has $1,000.00."
    assert [f["amount"] for f in rows(response.text) if f["id"].startswith("cover-fund-")] == ["1200", "300"]
    assert balance(client, "Car") == "$1,000.00"
    assert balance(client, "Emergency") == "$3,000.00"


def test_covering_with_no_amount_is_refused(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = cover(client, {car: "", emergency: ""})

    assert response.status_code == 422
    assert row(response.text, "cover")["error"] == "Enter how much to take from at least one fund."


def test_covering_with_an_amount_that_is_not_one_is_refused(client, fake_plaid):
    car, emergency = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = cover(client, {car: "lots"})

    assert response.status_code == 422
    assert row(response.text, "cover")["error"] == "Enter an amount, like 50."


def test_covering_with_a_plain_post_goes_to_the_budget_page(client, fake_plaid):
    car, _ = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = cover(client, {car: "500"}, htmx=False)

    assert response.status_code == 200
    assert cards(client)["available"] == "$0.00"


def test_covering_only_part_counts_as_dealt_with_until_available_is_back(client, fake_plaid):
    car, _ = set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    cover(client, {car: "200"})

    assert cards(client)["available"] == "-$300.00"
    assert negative_banners(client) == []
    assert cards(client)["cover"] == "Cover from a fund"


def test_leave_it_hides_the_banner_and_changes_no_money(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    response = answer(client, negative_banners(client)[0], "leave")

    assert response.status_code == 200
    assert toast(response)["message"] == "Left Available at -$500.00."
    for page in PAGES:
        assert negative_banners(client, page) == []
    assert cards(client)["available"] == "-$500.00"
    assert balance(client, "Car") == "$1,000.00"


def test_after_leave_it_a_deeper_dip_stays_quiet(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)
    answer(client, negative_banners(client)[0], "leave")

    dip(client, fake_plaid, "3200.00")

    assert negative_banners(client) == []


def test_after_leave_it_a_new_dip_once_available_was_back_shows_the_banner_again(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)
    answer(client, negative_banners(client)[0], "leave")

    dip(client, fake_plaid, "4100.00")  # payday: Available back at $100
    assert negative_banners(client) == []
    dip(client, fake_plaid, "3900.00")

    [banner] = negative_banners(client)
    assert banner["title"] == "Available is -$100.00."


def test_leave_it_on_a_banner_that_changed_is_refused(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)
    seen = negative_banners(client)[0]
    dip(client, fake_plaid, "3400.00")

    response = answer(client, seen, "leave")

    assert response.status_code == 422
    assert [b["title"] for b in negative_banners(client)] == ["Available is -$600.00."]


def test_the_available_card_is_red_with_a_cover_link_while_negative(client, fake_plaid):
    set_aside(client, fake_plaid)
    dip(client, fake_plaid)

    page = client.get("/").text
    assert cards(client)["cover"] == "Cover from a fund"
    assert 'hx-get="/funds/cover"' in page
    assert "border-danger" in page


def test_the_available_card_has_no_cover_link_at_or_above_zero(client, fake_plaid):
    set_aside(client, fake_plaid)

    assert "cover" not in cards(client)


def test_available_back_during_the_nightly_sync_ends_leave_it_even_with_nobody_looking(
        db_path, fake_plaid):
    clock = Clock(datetime(2026, 12, 10, 9, 0))
    fake_plaid.set_checking_balance("1000.00")
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                     clock=clock, daily_jobs_every=CHECK_EVERY)
    with TestClient(app) as client:
        synced(fake_plaid, 1)
        contribute(client, new_fund(client, "Car", "2000"), "1000")
        fake_plaid.set_checking_balance("900.00")
        clock.now = datetime(2026, 12, 11, 0, 5)
        synced(fake_plaid, 2)
        answer(client, negative_banners(client)[0], "leave")

        fake_plaid.set_checking_balance("1100.00")  # payday, overnight
        clock.now = datetime(2026, 12, 12, 0, 5)
        synced(fake_plaid, 3)
        fake_plaid.set_checking_balance("950.00")  # and a charge the next night
        clock.now = datetime(2026, 12, 13, 0, 5)
        synced(fake_plaid, 4)

        assert [b["title"] for b in negative_banners(client)] == ["Available is -$50.00."]
