"""A fake Plaid adapter: canned answers, no network.

It stands in for financeer.plaid_adapter.HttpPlaidAdapter. Add a method here
whenever one is added to the PlaidAdapter interface.

The fake plays the bank. A test arranges what happens at the bank, then
syncs through the app:

    fake_plaid.add("tx-1", date="2026-11-03", amount="12.34", name="CORNER CAFE 4411")
    fake_plaid.modify("tx-1", amount="13.00")
    fake_plaid.remove("tx-1")
    fake_plaid.add("tx-p", date=..., amount=..., name=..., pending=True)
    fake_plaid.post("tx-p", "tx-posted", amount=...)  # pending -> posted
    fake_plaid.fail_next_sync("ITEM_LOGIN_REQUIRED")

Amounts use Plaid's sign: positive = money out, negative = money in. Each
event is logged; a sync returns the events after the given cursor, as Plaid
does. Transactions travel as Plaid-shaped JSON text, so the app's own parsing
(exact decimals, sign) runs as it does against real Plaid.
"""
import json

import httpx

from financeer.plaid_adapter import PlaidError, TransactionChanges, decode_json, parse_transaction


def plaid_transaction(transaction_id, *, date, amount, name, merchant_name=None,
                      original_description=None, authorized_date=None, pending=False,
                      pending_transaction_id=None, category=None, category_detail=None,
                      payment_channel="other") -> dict:
    """A transaction object shaped like Plaid's /transactions/sync JSON."""
    return {
        "transaction_id": transaction_id,
        "account_id": "fake-account",
        "date": date,
        "authorized_date": authorized_date,
        "amount": amount,  # a string like "12.34", written into the JSON as a number
        "iso_currency_code": "USD",
        "name": name,
        "merchant_name": merchant_name,
        "original_description": original_description if original_description is not None else name,
        "pending": pending,
        "pending_transaction_id": pending_transaction_id,
        "payment_channel": payment_channel,
        "personal_finance_category": (
            {"primary": category, "detailed": category_detail or category,
             "confidence_level": "HIGH", "version": "v2"} if category else None),
    }


class FakePlaid:
    def __init__(self):
        self.bank: dict[str, dict] = {}  # what the bank holds now, by transaction id
        self.events: list[tuple[str, dict]] = []  # ("added" | "modified" | "removed", transaction)
        self.failure: Exception | None = None
        self.sync_calls: list[tuple[str, str]] = []  # (access_token, cursor) per call

    # --- arranging the bank ---------------------------------------------

    def add(self, transaction_id, **fields) -> None:
        tx = plaid_transaction(transaction_id, **fields)
        self.bank[transaction_id] = tx
        self.events.append(("added", tx))

    def modify(self, transaction_id, **changes) -> None:
        tx = dict(self.bank[transaction_id], **changes)
        self.bank[transaction_id] = tx
        self.events.append(("modified", tx))

    def remove(self, transaction_id) -> None:
        tx = self.bank.pop(transaction_id)
        self.events.append(("removed", tx))

    def post(self, pending_id, posted_id, **changes) -> None:
        """The pending transaction posts: Plaid removes it and adds a posted one linked to it."""
        pending = self.bank[pending_id]
        fields = {k: v for k, v in pending.items()
                  if k in ("date", "amount", "name", "merchant_name", "original_description",
                           "authorized_date", "payment_channel")}
        fields.update(changes)
        self.remove(pending_id)
        self.add(posted_id, pending=False, pending_transaction_id=pending_id, **fields)

    def fail_next_sync(self, error_code="ITEM_LOGIN_REQUIRED") -> None:
        """The next sync fails: a Plaid error code, or "NETWORK" for an unreachable Plaid."""
        if error_code == "NETWORK":
            self.failure = httpx.ConnectError("fake: Plaid unreachable")
        else:
            self.failure = PlaidError(error_code, "ITEM_ERROR", "fake failure")

    # --- the PlaidAdapter interface --------------------------------------

    def sync_transactions(self, access_token: str, cursor: str) -> TransactionChanges:
        self.sync_calls.append((access_token, cursor))
        if self.failure:
            failure, self.failure = self.failure, None
            raise failure
        start = int(cursor) if cursor else 0
        changes = TransactionChanges(next_cursor=str(len(self.events)))
        for kind, tx in self.events[start:]:
            if kind == "removed":
                changes.removed.append(tx["transaction_id"])
            else:
                getattr(changes, kind).append(parse_transaction(_as_plaid_json(tx)))
        return changes


def _as_plaid_json(tx: dict) -> dict:
    """Send a transaction through JSON text the way Plaid's reply arrives."""
    text = json.dumps(tx).replace(f'"amount": "{tx["amount"]}"', f'"amount": {tx["amount"]}')
    return decode_json(text)
