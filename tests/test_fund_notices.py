"""Funds notices (ticket #28): banners under the navbar on every page.

Notices are worked out on each request from what the app knows, and each stays
until the owner answers it. The first kind: a Fund overspent by something the
owner didn't confirm in the overspend popup (a saved categorization during
sync, the bank changing an amount, an Undo).

The fake bank uses Plaid's sign: amount="40" is money out, amount="-40" is money in.
"""
from tests.html import rows
from tests.test_fund_contributions import HX, cards, toast
from tests.test_fund_overspend import a_fund_with, categorize

PAGES = ["/", "/transactions", "/funds", "/categories", "/settings"]


def banners(client, page: str = "/funds") -> list[dict]:
    return [r for r in rows(client.get(page).text) if r["id"].startswith("notice-")]


def answer(client, banner: dict, choice: str, htmx: bool = True):
    return client.post("/notices", data={"kind": banner["kind"], "key": banner["key"], "answer": choice},
                       headers=HX if htmx else {})


def overspend_during_sync(client, fake_plaid):
    """Car holds $100; a saved categorization puts a $70 charge into it on top of
    an earlier $60 one during sync, so $30 comes out of Available without the owner."""
    a_fund_with(client, fake_plaid, amount="100")
    fake_plaid.add("oil-1", date="2026-12-02", amount="60", name="JIFFY LUBE 1234", merchant_name="Jiffy Lube")
    client.post("/sync")
    categorize(client, "oil-1", "Car", scope="all")
    fake_plaid.add("oil-2", date="2026-12-13", amount="70", name="JIFFY LUBE 5678", merchant_name="Jiffy Lube")
    client.post("/sync")


def test_no_banners_when_nothing_needs_the_owner(client, fake_plaid):
    a_fund_with(client, fake_plaid)

    assert banners(client) == []


def test_an_overspend_during_sync_shows_a_banner_naming_the_fund_and_the_amount(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    [banner] = banners(client)
    assert banner["title"] == "Car was overspent by $30.00."
    assert banner["detail"] == ("A charge put into Car while you weren't here was more than it had, "
                                "so $30.00 came out of Available.")
    assert banner["acknowledge"] == "OK, got it"


def test_banners_show_on_every_page(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    for page in PAGES:
        assert [b["title"] for b in banners(client, page)] == ["Car was overspent by $30.00."], page


def test_acknowledging_the_banner_removes_it_everywhere(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    response = answer(client, banners(client)[0], "acknowledge")

    assert response.status_code == 200
    assert toast(response)["message"] == "Noted: $30.00 came out of Available for Car."
    assert [r for r in rows(response.text) if r["id"].startswith("notice-")] == []
    for page in PAGES:
        assert banners(client, page) == []
    # Acknowledging changes no money.
    assert cards(client)["available"] == "$4,000.00"


def test_acknowledging_with_a_plain_post_goes_back_to_the_page(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    response = client.post("/notices", data={"kind": banners(client)[0]["kind"], "key": banners(client)[0]["key"],
                                             "answer": "acknowledge"},
                           headers={"Referer": "http://testserver/transactions"}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/transactions"
    assert banners(client) == []


def test_the_banner_stays_until_answered(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    client.post("/sync")
    client.get("/")

    assert len(banners(client)) == 1


def test_an_overspend_confirmed_in_the_popup_shows_no_banner(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")

    categorize(client, "repair", "Car", ok=True)

    assert banners(client) == []


def test_the_bank_raising_a_confirmed_charge_shows_a_banner_for_the_extra(client, fake_plaid):
    a_fund_with(client, fake_plaid)
    fake_plaid.add("repair", date="2026-12-10", amount="800", name="FIRESTONE AUTO CARE")
    client.post("/sync")
    categorize(client, "repair", "Car", ok=True)

    fake_plaid.modify("repair", amount="900")
    client.post("/sync")

    assert [b["title"] for b in banners(client)] == ["Car was overspent by $100.00."]


def test_an_overspend_that_goes_away_takes_its_banner_with_it(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)

    categorize(client, "oil-2", "Shopping")

    assert banners(client) == []


def test_an_undo_that_overspends_a_fund_shows_a_banner(client, fake_plaid):
    a_fund_with(client, fake_plaid)  # Car holds $500
    fake_plaid.add("oil", date="2026-12-02", amount="400", name="JIFFY LUBE")
    fake_plaid.add("tires", date="2026-12-09", amount="300", name="DISCOUNT TIRE")
    client.post("/sync")
    categorize(client, "oil", "Car")
    moved_out = categorize(client, "oil", "Shopping")
    categorize(client, "tires", "Car")
    assert banners(client) == []

    client.post(toast(moved_out)["undo"], headers=HX)  # oil goes back into Car: $700 of charges

    assert [b["title"] for b in banners(client)] == ["Car was overspent by $200.00."]


def test_a_new_overspend_after_acknowledging_shows_a_new_banner(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)
    answer(client, banners(client)[0], "acknowledge")

    fake_plaid.add("oil-3", date="2026-12-14", amount="25", name="JIFFY LUBE 9", merchant_name="Jiffy Lube")
    client.post("/sync")

    assert [b["title"] for b in banners(client)] == ["Car was overspent by $25.00."]


def test_each_overspent_fund_gets_its_own_banner(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)
    a_fund_with(client, fake_plaid, "Travel", amount="50")
    fake_plaid.add("bag", date="2026-12-03", amount="10", name="DELTA BAG FEE", merchant_name="Delta")
    client.post("/sync")
    categorize(client, "bag", "Travel", scope="all")
    fake_plaid.add("seat", date="2026-12-14", amount="90", name="DELTA SEAT", merchant_name="Delta")
    client.post("/sync")

    assert [b["title"] for b in banners(client)] == ["Car was overspent by $30.00.",
                                                     "Travel was overspent by $50.00."]


def test_answering_a_banner_that_changed_meanwhile_is_refused_and_shows_it_again(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)
    seen = banners(client)[0]
    fake_plaid.add("oil-3", date="2026-12-14", amount="25", name="JIFFY LUBE 9", merchant_name="Jiffy Lube")
    client.post("/sync")

    response = answer(client, seen, "acknowledge")

    assert response.status_code == 422
    assert [b["title"] for b in banners(client)] == ["Car was overspent by $55.00."]


def test_answering_a_banner_that_is_gone_just_shows_the_banners(client, fake_plaid):
    overspend_during_sync(client, fake_plaid)
    seen = banners(client)[0]
    answer(client, seen, "acknowledge")

    response = answer(client, seen, "acknowledge")

    assert response.status_code == 422
    assert [r for r in rows(response.text) if r["id"].startswith("notice-")] == []
