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

from financeer import money

PLAID_HOSTS = {
    "production": "https://production.plaid.com",
    "sandbox": "https://sandbox.plaid.com",
}

# The bank login expired or consent was revoked: fix it with Plaid Link in update mode.
LOGIN_REQUIRED = "ITEM_LOGIN_REQUIRED"

# Plaid asks to restart the whole update when the data changed while paging.
MUTATION_DURING_PAGINATION = "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"

# Not one of Plaid's codes: Plaid could not be reached (no network, timeout, ...).
UNREACHABLE = "PLAID_UNREACHABLE"


class PlaidError(Exception):
    """Plaid answered with an error, e.g. error_code ITEM_LOGIN_REQUIRED, or
    could not be reached (error_code UNREACHABLE). The only error the adapter raises."""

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


@dataclass(frozen=True)
class PlaidItem:
    """A bank connection as Plaid sees it (from /item/get)."""

    institution_name: str | None
    error_code: str | None  # e.g. ITEM_LOGIN_REQUIRED; None when healthy


@dataclass(frozen=True)
class PlaidAccount:
    """One account at the bank, with its cached balance (from /accounts/get)."""

    account_id: str
    type: str | None  # e.g. "depository"
    subtype: str | None  # e.g. "checking", "savings"
    available_cents: int | None  # what can be spent now, pending charges taken off; None if the bank won't say


@dataclass
class TransactionChanges:
    """Everything that changed since a cursor, all pages put together."""

    added: list[PlaidTransaction] = field(default_factory=list)
    modified: list[PlaidTransaction] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)  # Plaid transaction ids
    next_cursor: str = ""


class PlaidAdapter(Protocol):
    """What the app needs from Plaid. Methods raise PlaidError on any failure."""

    def create_link_token(self, access_token: str | None = None, redirect_uri: str | None = None) -> str:
        """A token that opens Plaid Link in the browser.

        Without `access_token` it starts a brand-new connection (uses a Plaid slot).
        With one it opens update mode: the owner signs in again to that same
        connection, which uses no new slot.
        """

    def exchange_public_token(self, public_token: str) -> str:
        """Swap the public token Plaid Link gave the browser for a lasting access token."""

    def get_item(self, access_token: str) -> PlaidItem:
        """The connection's bank name and current error, if any."""

    def get_accounts(self, access_token: str) -> list[PlaidAccount]:
        """The connection's accounts with their balances as Plaid last cached them.

        Free: never Plaid's paid real-time balance call."""
        ...

    def sync_transactions(self, access_token: str, cursor: str) -> TransactionChanges:
        """All transactions added, modified and removed since `cursor` ("" = all history).

        Raises PlaidError on failure.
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
        amount_cents=-money.to_cents(raw["amount"]),
        name=raw.get("name") or "",
        original_description=raw.get("original_description"),
        merchant_name=raw.get("merchant_name"),
        suggested_category=category.get("primary"),
        suggested_category_detail=category.get("detailed"),
        payment_channel=raw.get("payment_channel"),
        pending=bool(raw.get("pending")),
        pending_plaid_id=raw.get("pending_transaction_id"),
    )


def parse_account(raw: dict) -> PlaidAccount:
    """Turn one Plaid account object into the app's PlaidAccount."""
    available = (raw.get("balances") or {}).get("available")
    return PlaidAccount(account_id=raw["account_id"], type=raw.get("type"), subtype=raw.get("subtype"),
                        available_cents=None if available is None else money.to_cents(available))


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
        try:
            response = httpx.post(self._base_url + path, json=payload, timeout=60)
            data = decode_json(response.text)
        except (httpx.HTTPError, ValueError):
            # Unreachable, or an answer that isn't Plaid's JSON. The message
            # names neither the keys nor the token.
            raise PlaidError(UNREACHABLE, error_message=f"no usable answer from Plaid for {path}") from None
        if response.status_code != 200:
            raise PlaidError(data.get("error_code"), data.get("error_type"),
                             data.get("error_message"), data.get("display_message"))
        return data

    def create_link_token(self, access_token: str | None = None, redirect_uri: str | None = None) -> str:
        body = {
            "client_name": "financeer",
            "language": "en",
            "country_codes": ["US"],
            "user": {"client_user_id": "owner"},
        }
        if access_token:
            # Update mode: the same connection, so no products and no new slot.
            body["access_token"] = access_token
        else:
            # A new connection: ask for as much history as Plaid allows (2 years).
            body["products"] = ["transactions"]
            body["transactions"] = {"days_requested": 730}
        if redirect_uri:
            body["redirect_uri"] = redirect_uri  # needed by OAuth banks such as Truist
        return self._post("/link/token/create", body)["link_token"]

    def exchange_public_token(self, public_token: str) -> str:
        return self._post("/item/public_token/exchange", {"public_token": public_token})["access_token"]

    def get_item(self, access_token: str) -> PlaidItem:
        item = self._post("/item/get", {"access_token": access_token})["item"]
        error = item.get("error") or {}
        return PlaidItem(institution_name=item.get("institution_name"), error_code=error.get("error_code"))

    def get_accounts(self, access_token: str) -> list[PlaidAccount]:
        # /accounts/get returns cached balances at no cost; /accounts/balance/get is paid. Never use it.
        return [parse_account(a) for a in self._post("/accounts/get", {"access_token": access_token})["accounts"]]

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
