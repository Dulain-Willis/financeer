"""Connection: connecting a bank, which token is in effect, slots, and Reconnect.

Plaid Link itself runs in the browser; these tests play its part by posting
what Link hands back (a public token) to the app, as the page's script does.
"""
import re

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import NOW

ENV_TOKEN = "access-fake-env-token"


@pytest.fixture
def app(db_path, fake_plaid):
    """These tests start with no token in the environment: a new user."""
    return create_app(db_path=db_path, plaid=fake_plaid, access_token="", clock=lambda: NOW)


def connect(client, fake_plaid, mode="new", **extra):
    """Run the Connect flow: link token, Plaid Link (faked), token exchange."""
    response = client.post("/connect/link-token", json={"mode": mode, **extra})
    assert response.status_code == 200, response.text
    assert response.json()["link_token"]
    response = client.post("/connect/exchange", json={"public_token": fake_plaid.next_public_token()})
    assert response.status_code == 200, response.text


def refresh(client):
    assert client.post("/sync", follow_redirects=False).status_code == 303


def test_connect_stores_the_token_and_sync_uses_it(client, fake_plaid):
    connect(client, fake_plaid)

    refresh(client)

    assert fake_plaid.sync_calls[-1][0] == fake_plaid.issued_access_tokens[-1]
    assert fake_plaid.link_token_calls[-1] == {"access_token": None, "redirect_uri": None}


def test_environment_token_takes_priority_over_the_stored_one(db_path, fake_plaid):
    with TestClient(create_app(db_path, fake_plaid, access_token="", clock=lambda: NOW)) as client:
        connect(client, fake_plaid)
    stored = fake_plaid.issued_access_tokens[-1]

    with TestClient(create_app(db_path, fake_plaid, access_token=ENV_TOKEN, clock=lambda: NOW)) as client:
        refresh(client)
        assert fake_plaid.sync_calls[-1][0] == ENV_TOKEN
        assert client.post("/connect/link-token", json={"mode": "update"}).status_code == 200
        assert fake_plaid.link_token_calls[-1]["access_token"] == ENV_TOKEN
        assert stored not in [token for token, _ in fake_plaid.sync_calls]


def test_settings_offers_connect_only_when_not_connected(client, fake_plaid):
    page = client.get("/settings").text
    assert "Not connected" in page
    assert "Connect a bank" in page
    assert "Last synced" not in page

    connect(client, fake_plaid)
    refresh(client)

    page = client.get("/settings").text
    assert "Not connected" not in page
    assert "Connect a bank" not in page
    assert field(page, "status") == "Connected"
    assert field(page, "bank") == "Fake Bank"
    assert field(page, "last-synced") == "Last synced: Dec 15, 9:30 AM"
    assert "Refresh now" in page and "Reconnect" in page
    # A brand-new connection is tucked away behind the slot warning.
    assert "Connect a new bank" in page
    assert "Use up a Plaid slot?" in page
    assert "slots cannot be given back" in page


def test_a_new_connection_needs_the_slot_warning_confirmed(client, fake_plaid):
    connect(client, fake_plaid)
    calls = len(fake_plaid.link_token_calls)

    response = client.post("/connect/link-token", json={"mode": "new"})
    assert response.status_code == 409
    assert "slot" in response.json()["error"]
    assert len(fake_plaid.link_token_calls) == calls  # Plaid was never asked

    connect(client, fake_plaid, confirm_new_slot=True)
    refresh(client)
    assert fake_plaid.sync_calls[-1] == (fake_plaid.issued_access_tokens[-1], "")  # starts from scratch


def test_with_an_environment_token_no_new_connection_is_offered(db_path, fake_plaid):
    with TestClient(create_app(db_path, fake_plaid, access_token=ENV_TOKEN, clock=lambda: NOW)) as client:
        page = client.get("/settings").text
        assert field(page, "status") == "Connected"
        assert "from the environment" in page
        assert "Connect a bank" not in page and "Connect a new bank" not in page

        response = client.post("/connect/link-token", json={"mode": "new", "confirm_new_slot": True})
        assert response.status_code == 409
        assert fake_plaid.link_token_calls == []


def test_refresh_now_on_settings_syncs_and_says_how_many_arrived(client, fake_plaid):
    connect(client, fake_plaid)
    fake_plaid.add("tx-1", date="2026-12-03", amount="4.50", name="CORNER CAFE")
    fake_plaid.add("tx-2", date="2026-12-04", amount="9.99", name="STREAMING CO")

    response = client.post("/settings/refresh")

    assert response.url.path == "/settings"
    assert "Synced: 2 new transactions" in response.text
    assert field(response.text, "last-synced") == "Last synced: Dec 15, 9:30 AM"


def test_login_required_shows_the_reconnect_banner_and_reconnect_uses_update_mode(client, fake_plaid):
    connect(client, fake_plaid)
    refresh(client)
    assert "Reconnect your bank" not in client.get("/").text

    fake_plaid.expire_login()
    refresh(client)

    for path in ("/", "/transactions", "/categories", "/settings"):
        assert "Your bank login has expired" in banner(client.get(path).text), path

    response = client.post("/connect/link-token", json={"mode": "update"})
    assert response.status_code == 200
    assert fake_plaid.link_token_calls[-1]["access_token"] == fake_plaid.issued_access_tokens[-1]

    fake_plaid.fix_login()  # the owner signs in again in Plaid Link
    assert client.post("/connect/reconnected").json()["sync_error"] is None

    assert banner(client.get("/").text) == ""
    assert len(fake_plaid.issued_access_tokens) == 1  # no new connection, no new slot


def test_settings_notices_an_expired_login_without_a_sync(client, fake_plaid):
    connect(client, fake_plaid)
    fake_plaid.expire_login()

    assert "Your bank login has expired" in banner(client.get("/settings").text)


def test_redirect_uri_is_sent_to_plaid_when_configured(db_path, fake_plaid):
    app = create_app(db_path, fake_plaid, access_token="", clock=lambda: NOW,
                     plaid_redirect_uri="https://financeer.example.ts.net/oauth-return")
    with TestClient(app) as client:
        client.post("/connect/link-token", json={"mode": "new"})
        assert client.get("/oauth-return").status_code == 200
    assert fake_plaid.link_token_calls[-1]["redirect_uri"] == "https://financeer.example.ts.net/oauth-return"


def field(html: str, name: str) -> str:
    match = re.search(rf'data-field="{name}"[^>]*>(.*?)</', html, re.S)
    assert match, f"no {name} on the page"
    return " ".join(match.group(1).split())


def banner(html: str) -> str:
    """The text of the site-wide Reconnect banner, or "" when there is none."""
    match = re.search(r'<div[^>]*id="reconnect-banner"[^>]*>(.*?)</div>', html, re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", match.group(1)).split()) if match else ""


def test_a_brand_new_connection_does_not_import_the_history_twice(client, fake_plaid):
    from tests.actions import set_category, set_note
    from tests.html import rows

    connect(client, fake_plaid)
    fake_plaid.add("tx-cafe", date="2026-12-03", amount="4.50", name="CORNER CAFE 0042")
    fake_plaid.add("tx-shop", date="2026-12-04", amount="30", name="BOOKSHOP 123")
    fake_plaid.add("tx-twin-a", date="2026-12-05", amount="2", name="PARKING")  # two alike on one day
    fake_plaid.add("tx-twin-b", date="2026-12-05", amount="2", name="PARKING")
    refresh(client)
    set_category(client, "tx-cafe", "Dining out")
    set_note(client, "tx-shop", "for mum")

    fake_plaid.new_connection_ids()
    fake_plaid.add("tx-later", date="2026-12-10", amount="9", name="NEW SHOP")
    connect(client, fake_plaid, confirm_new_slot=True)
    refresh(client)

    listed = {r["id"]: r for r in rows(client.get("/transactions?month=2026-12").text)
              if not r["id"].startswith("change-")}
    assert sorted(listed) == ["new-tx-cafe", "new-tx-shop", "new-tx-twin-a", "new-tx-twin-b", "tx-later"]
    assert listed["new-tx-cafe"]["category"] == "Dining out"
    assert listed["new-tx-shop"]["note"] == "for mum"
