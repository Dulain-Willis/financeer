"""The real adapter's requests, checked without the network (fake keys only).

Plaid's update mode must send the existing access token and no products:
that is what makes Reconnect use no new connection slot.
"""
import json as jsonlib

import httpx
import pytest

from financeer.plaid_adapter import HttpPlaidAdapter, PlaidError

FAKE_SECRET = "fake-secret-SENTINEL"


@pytest.fixture
def plaid_calls(monkeypatch):
    calls, replies = [], {}

    def fake_post(url, json, timeout):
        calls.append((url, json))
        status, body = replies[url.rsplit(".com", 1)[1]]
        return httpx.Response(status, text=jsonlib.dumps(body))

    monkeypatch.setattr(httpx, "post", fake_post)
    return calls, replies


def adapter():
    return HttpPlaidAdapter("fake-client", FAKE_SECRET, "sandbox")


def test_new_connection_link_token_asks_for_transactions_and_two_years(plaid_calls):
    calls, replies = plaid_calls
    replies["/link/token/create"] = (200, {"link_token": "link-fake"})

    assert adapter().create_link_token(redirect_uri="https://x.example/oauth-return") == "link-fake"

    url, body = calls[-1]
    assert url == "https://sandbox.plaid.com/link/token/create"
    assert body["products"] == ["transactions"]
    assert body["transactions"] == {"days_requested": 730}
    assert body["redirect_uri"] == "https://x.example/oauth-return"
    assert "access_token" not in body


def test_update_mode_link_token_sends_the_token_and_no_products(plaid_calls):
    calls, replies = plaid_calls
    replies["/link/token/create"] = (200, {"link_token": "link-fake-update"})

    adapter().create_link_token(access_token="access-fake")

    _, body = calls[-1]
    assert body["access_token"] == "access-fake"
    assert "products" not in body and "transactions" not in body and "redirect_uri" not in body


def test_exchange_and_item_status(plaid_calls):
    calls, replies = plaid_calls
    replies["/item/public_token/exchange"] = (200, {"access_token": "access-fake-new", "item_id": "i"})
    replies["/item/get"] = (200, {"item": {"institution_name": "Fake Bank",
                                           "error": {"error_code": "ITEM_LOGIN_REQUIRED"}}})

    assert adapter().exchange_public_token("public-fake") == "access-fake-new"
    item = adapter().get_item("access-fake-new")
    assert (item.institution_name, item.error_code) == ("Fake Bank", "ITEM_LOGIN_REQUIRED")


def test_plaid_errors_do_not_carry_the_keys(plaid_calls):
    _, replies = plaid_calls
    replies["/item/get"] = (400, {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED",
                                  "error_message": "the login details of this item have changed"})

    with pytest.raises(PlaidError) as raised:
        adapter().get_item("access-fake")
    assert raised.value.error_code == "ITEM_LOGIN_REQUIRED"
    assert FAKE_SECRET not in str(raised.value) and "access-fake" not in str(raised.value)


def test_an_unreachable_plaid_is_a_plaid_error_without_the_keys(monkeypatch):
    def unreachable(url, json, timeout):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", unreachable)

    with pytest.raises(PlaidError) as raised:
        adapter().sync_transactions("access-fake", "")
    assert raised.value.error_code == "PLAID_UNREACHABLE"
    assert FAKE_SECRET not in str(raised.value) and "access-fake" not in str(raised.value)


def test_accounts_come_from_the_free_cached_accounts_call_with_exact_available_balances(plaid_calls):
    calls, replies = plaid_calls
    replies["/accounts/get"] = (200, {"accounts": [
        {"account_id": "acc-chk", "type": "depository", "subtype": "checking",
         "balances": {"available": 4210.55, "current": 4500.10}},
        {"account_id": "acc-sav", "type": "depository", "subtype": "savings",
         "balances": {"available": None, "current": 10}},
    ]})

    checking, savings = adapter().get_accounts("access-fake")

    url, body = calls[-1]
    assert url == "https://sandbox.plaid.com/accounts/get"
    assert body["access_token"] == "access-fake"
    assert (checking.account_id, checking.subtype, checking.available_cents) == ("acc-chk", "checking", 421055)
    assert savings.available_cents is None
