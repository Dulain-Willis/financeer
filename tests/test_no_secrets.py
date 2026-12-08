"""Keys and tokens never appear in a rendered page or in the logs (fake values only)."""
import logging

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import NOW

ENV_TOKEN = "access-fake-env-SENTINEL-1"
PAGES = ["/", "/transactions", "/categories", "/settings", "/settings?synced=1", "/oauth-return"]


def rendered_everywhere(client) -> str:
    return "\n".join(client.get(path).text for path in PAGES)


def assert_nothing_leaks(text: str, secrets: list[str]) -> None:
    for secret in secrets:
        assert secret not in text


@pytest.mark.parametrize("login_expired", [False, True])
def test_stored_token_never_rendered_or_logged(db_path, fake_plaid, caplog, capfd, login_expired):
    caplog.set_level(logging.DEBUG)
    with TestClient(create_app(db_path, fake_plaid, access_token="", clock=lambda: NOW)) as client:
        before = rendered_everywhere(client)  # not connected
        client.post("/connect/link-token", json={"mode": "new"})
        client.post("/connect/exchange", json={"public_token": fake_plaid.next_public_token()})
        fake_plaid.add("tx-1", date="2026-12-03", amount="4.50", name="CORNER CAFE")
        client.post("/settings/refresh")
        if login_expired:
            fake_plaid.expire_login()
            client.post("/settings/refresh")
            client.post("/connect/link-token", json={"mode": "update"})
        after = rendered_everywhere(client)

    stored = fake_plaid.issued_access_tokens[-1]
    out, err = capfd.readouterr()
    assert_nothing_leaks(before + after + caplog.text + out + err, [stored])
    assert ("Reconnect your bank" in after) == login_expired  # the pages really were in that state


def test_environment_token_never_rendered_or_logged(db_path, fake_plaid, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    with TestClient(create_app(db_path, fake_plaid, access_token=ENV_TOKEN, clock=lambda: NOW)) as client:
        client.post("/settings/refresh")
        fake_plaid.fail_next_sync("INVALID_ACCESS_TOKEN")
        client.post("/sync")
        text = rendered_everywhere(client)
        assert "Using the access token from the environment" in text

    out, err = capfd.readouterr()
    assert_nothing_leaks(text + caplog.text + out + err, [ENV_TOKEN])
