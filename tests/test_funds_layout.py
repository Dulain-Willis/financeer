"""The Funds layout setting (ticket #37).

"Funds layout: Table / Cards" lives on the Settings page and defaults to Table.
Cards switches both the Funds page and the Budget page's Funds section to cards.
(Everything else the Funds tests check runs in both layouts: see the
`funds_layout` fixture in conftest.py.)
"""
import re

import pytest

from tests.html import row, rows
from tests.test_fund_contributions import checking, contribute, new_fund


def layout_setting(client) -> str:
    return row(client.get("/settings").text, "funds-layout")["layout"]


def set_layout(client, layout: str, htmx: bool = False):
    return client.post("/settings/funds-layout", data={"layout": layout},
                       headers={"HX-Request": "true"} if htmx else {}, follow_redirects=False)


def shown_as(html: str, place: str) -> str:
    """Which layout `place` (funds-list, budget-funds) is drawn in: each layout's
    template marks its own container with data-layout."""
    found = set(re.findall(rf'data-layout="{place}-(\w+)"', html))
    assert len(found) == 1, f"{place} shown as {found}"
    return found.pop()


def test_the_setting_is_on_the_settings_page_and_defaults_to_table(client):
    assert layout_setting(client) == "table"


def test_choosing_cards_is_remembered(client):
    response = set_layout(client, "cards")

    assert response.status_code == 303
    assert response.headers["location"] == "/settings"
    assert layout_setting(client) == "cards"


def test_choosing_from_the_page_without_reloading_says_so_in_a_toast(client):
    response = set_layout(client, "cards", htmx=True)

    assert response.status_code == 204
    assert "Funds now show as cards" in response.headers["HX-Trigger"]
    set_layout(client, "table", htmx=True)
    assert layout_setting(client) == "table"


def test_an_unknown_layout_is_refused(client):
    response = set_layout(client, "list")

    assert response.status_code == 422
    assert layout_setting(client) == "table"


def test_table_is_the_default_on_both_pages(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    new_fund(client, "Car", "1000")

    assert shown_as(client.get("/funds").text, "funds-list") == "table"
    assert shown_as(client.get("/").text, "budget-funds") == "table"


def test_cards_switches_both_the_funds_page_and_the_budget_funds_section(client, fake_plaid):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")
    contribute(client, car, "250")

    set_layout(client, "cards")

    funds_page = client.get("/funds").text
    budget_page = client.get("/").text
    assert shown_as(funds_page, "funds-list") == "cards"
    assert shown_as(budget_page, "budget-funds") == "cards"
    assert row(funds_page, f"fund-{car}")["balance"] == "$250.00"
    assert row(budget_page, f"month-fund-{car}")["end"] == "$250.00"


@pytest.mark.parametrize("layout", ["table", "cards"])
def test_a_change_on_the_funds_page_answers_with_the_list_in_the_chosen_layout(client, fake_plaid, layout):
    checking(client, fake_plaid, "1000.00")
    car = new_fund(client, "Car", "1000")
    set_layout(client, layout)

    response = client.post(f"/funds/{car}/contribute", data={"amount": "100"}, headers={"HX-Request": "true"})

    assert shown_as(response.text, "funds-list") == layout
    assert [r["balance"] for r in rows(response.text) if r["id"] == f"fund-{car}"] == ["$100.00"]
