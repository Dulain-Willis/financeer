"""The only code that talks to Plaid.

The rest of the app depends on the `PlaidAdapter` interface below, never on
Plaid's HTTP API directly, so tests can pass in a fake (tests/fakes.py).
Each new method goes on the interface, the real adapter and the fake.

Plaid's own JSON is turned into `PlaidTransaction` here, in one place:
amounts become exact whole cents, and Plaid's sign (positive = money out of
the account) is flipped so that in the app positive = money in.
"""
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

import httpx

PLAID_HOSTS = {
    "production": "https://production.plaid.com",
    "sandbox": "https://sandbox.plaid.com",
}

# Plaid asks to restart the whole update when the data changed while paging.
MUTATION_DURING_PAGINATION = "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"


class PlaidError(Exception):
    """Plaid answered with an error, e.g. error_code ITEM_LOGIN_REQUIRED."""

    def __init__(self, error_code: str | None, error_type: str | None = None,
                 error_message: str | None = None, display_message: str | None = None):
        super().__init__(f"{error_type}: {error_code}: {error_message}")
        self.error_code = error_code
        self.error_type = error_type
        self.error_message = error_message
        self.display_message = display_message


@dataclass(frozen=True)
class PlaidTransaction:
    plaid_id: str
    date: str  # "YYYY-MM-DD": the posted date, or the pending date while pending
    authorized_date: str | None
    amount_cents: int  # positive = money in, negative = money out
    name: str
    original_description: str | None
    merchant_name: str | None
    suggested_category: str | None  # Plaid's personal_finance_category.primary
    suggested_category_detail: str | None  # ... .detailed
    payment_channel: str | None  # "online", "in store" or "other"
    pending: bool
    pending_plaid_id: str | None  # on a posted transaction: the pending one it replaces


@dataclass
class TransactionChanges:
    """Everything that changed since a cursor, all pages put together."""

    added: list[PlaidTransaction] = field(default_factory=list)
    modified: list[PlaidTransaction] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)  # Plaid transaction ids
    next_cursor: str = ""


class PlaidAdapter(Protocol):
    """What the app needs from Plaid."""

    def sync_transactions(self, access_token: str, cursor: str) -> TransactionChanges:
        """All transactions added, modified and removed since `cursor` ("" = all history).

        Raises PlaidError or httpx.HTTPError on failure.
        """


def decode_json(text: str) -> dict:
    """Parse Plaid's JSON with exact decimals: amounts never pass through float."""
    return json.loads(text, parse_float=Decimal)


def parse_transaction(raw: dict) -> PlaidTransaction:
    """Turn one Plaid transaction object into the app's PlaidTransaction."""
    category = raw.get("personal_finance_category") or {}
    return PlaidTransaction(
        plaid_id=raw["transaction_id"],
        date=raw["date"],
        authorized_date=raw.get("authorized_date"),
        amount_cents=-to_cents(raw["amount"]),
        name=raw.get("name") or "",
        original_description=raw.get("original_description"),
        merchant_name=raw.get("merchant_name"),
        suggested_category=category.get("primary"),
        suggested_category_detail=category.get("detailed"),
        payment_channel=raw.get("payment_channel"),
        pending=bool(raw.get("pending")),
        pending_plaid_id=raw.get("pending_transaction_id"),
    )


def to_cents(amount) -> int:
    """12.34 -> 1234, 45 -> 4500. Takes a Decimal or int, never a float."""
    if isinstance(amount, float):
        raise TypeError("amounts must be parsed as Decimal, not float")
    cents = Decimal(amount) * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"amount has more than 2 decimals: {amount}")
    return int(cents)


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
        response = httpx.post(self._base_url + path, json=payload, timeout=60)
        data = decode_json(response.text)
        if response.status_code != 200:
            raise PlaidError(data.get("error_code"), data.get("error_type"),
                             data.get("error_message"), data.get("display_message"))
        return data

    def sync_transactions(self, access_token: str, cursor: str) -> TransactionChanges:
        # Plaid's documented loop: page until has_more is false. If the data
        # changed mid-way, start the whole update again from `cursor`.
        for _attempt in range(3):
            try:
                return self._sync_pages(access_token, cursor)
            except PlaidError as error:
                if error.error_code != MUTATION_DURING_PAGINATION:
                    raise
        raise PlaidError(MUTATION_DURING_PAGINATION, "TRANSACTIONS_ERROR",
                         "Plaid's data kept changing during the sync; try again later.")

    def _sync_pages(self, access_token: str, cursor: str) -> TransactionChanges:
        changes = TransactionChanges(next_cursor=cursor)
        while True:
            page = self._post("/transactions/sync", {
                "access_token": access_token,
                "cursor": changes.next_cursor,
                "count": 500,
                "options": {"include_original_description": True},
            })
            changes.added += [parse_transaction(t) for t in page["added"]]
            changes.modified += [parse_transaction(t) for t in page["modified"]]
            changes.removed += [t["transaction_id"] for t in page["removed"]]
            changes.next_cursor = page["next_cursor"]
            if not page["has_more"]:
                return changes
