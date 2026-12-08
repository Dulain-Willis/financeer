"""The only code that talks to Plaid.

The rest of the app depends on the `PlaidAdapter` interface below, never on
Plaid's HTTP API directly, so tests can pass in a fake (tests/fakes.py).
Later work adds methods here: syncing transactions, link tokens, exchanging
public tokens and reading the connection's status. Each new method goes on
the interface, the real adapter and the fake.
"""
from typing import Protocol

import httpx

PLAID_HOSTS = {
    "production": "https://production.plaid.com",
    "sandbox": "https://sandbox.plaid.com",
}


class PlaidAdapter(Protocol):
    """What the app needs from Plaid."""


class HttpPlaidAdapter:
    """The real adapter: calls Plaid's HTTP API."""

    def __init__(self, client_id: str, secret: str, env: str = "production"):
        if env not in PLAID_HOSTS:
            raise ValueError(f"PLAID_ENV must be one of {sorted(PLAID_HOSTS)}, not {env!r}")
        self._client_id = client_id
        self._secret = secret
        self._base_url = PLAID_HOSTS[env]

    def _post(self, path: str, body: dict) -> dict:
        """POST to a Plaid endpoint with the app's keys and return the JSON reply."""
        payload = {"client_id": self._client_id, "secret": self._secret, **body}
        response = httpx.post(self._base_url + path, json=payload, timeout=30)
        response.raise_for_status()
        return response.json()
