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
    fake_plaid.expire_login()        # every call fails with ITEM_LOGIN_REQUIRED ...
    fake_plaid.fix_login()           # ... until the owner signs in again (update mode)
    fake_plaid.new_connection_ids()  # a brand-new connection re-sends history under new ids
    fake_plaid.set_checking_balance("4210.55")  # the checking account's `available` balance
    fake_plaid.fail_next_balance()   # the next accounts (balance) call fails

Connecting: `next_public_token()` is what Plaid Link would hand the browser;
exchanging it issues a new fake access token (`issued_access_tokens`).

Amounts use Plaid's sign: positive = money out, negative = money in. Each
event is logged; a sync returns the events after the given cursor, as Plaid
does. Transactions travel as Plaid-shaped JSON text, so the app's own parsing
(exact decimals, sign) runs as it does against real Plaid.
"""
import json

from financeer.plaid_adapter import (LOGIN_REQUIRED, UNREACHABLE, PlaidAccount, PlaidError, PlaidItem,
                                     TransactionChanges, decode_json, parse_account, parse_transaction)

CHECKING_ACCOUNT_ID = "fake-checking"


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
        self.login_expired = False
        self.institution_name = "Fake Bank"
        self.link_token_calls: list[dict] = []  # {"access_token": ..., "redirect_uri": ...}
        self.public_tokens: list[str] = []  # handed out by (fake) Plaid Link, not yet exchanged
        self.issued_access_tokens: list[str] = []
        self.checking_balance: str | None = None  # None: the bank has no checking account to report
        self.balance_failure: Exception | None = None
        self.accounts_calls: list[str] = []  # access_token per call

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

    def new_connection_ids(self, prefix="new-") -> None:
        """The owner connects the same bank again as a brand-new connection:
        Plaid sends the whole history again, under new transaction ids
        (`prefix` + the old id)."""
        self.bank = {prefix + old_id: dict(tx, transaction_id=prefix + old_id) for old_id, tx in self.bank.items()}
        self.events = [("added", tx) for tx in self.bank.values()]

    def set_checking_balance(self, available: str | None) -> None:
        """What the bank says the checking account holds now (Plaid's `available`, dollars)."""
        self.checking_balance = available

    def fail_next_balance(self, error_code="INSTITUTION_NOT_RESPONDING") -> None:
        """The next accounts (balance) call fails, while transactions still sync."""
        self.balance_failure = (PlaidError(UNREACHABLE, error_message="fake: Plaid unreachable")
                                if error_code == "NETWORK" else PlaidError(error_code, "ITEM_ERROR", "fake failure"))

    def fail_next_sync(self, error_code="ITEM_LOGIN_REQUIRED") -> None:
        """The next sync fails: a Plaid error code, or "NETWORK" for an unreachable Plaid."""
        if error_code == "NETWORK":
            self.failure = PlaidError(UNREACHABLE, error_message="fake: Plaid unreachable")
        else:
            self.failure = PlaidError(error_code, "ITEM_ERROR", "fake failure")

    def expire_login(self) -> None:
        """The bank login expires: Plaid reports ITEM_LOGIN_REQUIRED until fixed."""
        self.login_expired = True

    def fix_login(self) -> None:
        """The owner signed in again through Plaid Link in update mode."""
        self.login_expired = False

    def next_public_token(self) -> str:
        """What Plaid Link gives the browser after the owner signs in to a bank."""
        token = f"public-fake-{len(self.public_tokens) + 1}"
        self.public_tokens.append(token)
        return token

    # --- the PlaidAdapter interface --------------------------------------

    def create_link_token(self, access_token: str | None = None, redirect_uri: str | None = None) -> str:
        self.link_token_calls.append({"access_token": access_token, "redirect_uri": redirect_uri})
        mode = "update" if access_token else "new"
        return f"link-fake-{mode}-{len(self.link_token_calls)}"

    def exchange_public_token(self, public_token: str) -> str:
        if public_token not in self.public_tokens:
            raise PlaidError("INVALID_PUBLIC_TOKEN", "INVALID_INPUT", "fake: unknown public token")
        self.public_tokens.remove(public_token)
        token = f"access-fake-issued-{len(self.issued_access_tokens) + 1}"
        self.issued_access_tokens.append(token)
        return token

    def get_item(self, access_token: str) -> PlaidItem:
        return PlaidItem(institution_name=self.institution_name,
                         error_code=LOGIN_REQUIRED if self.login_expired else None)

    def get_accounts(self, access_token: str) -> list[PlaidAccount]:
        self.accounts_calls.append(access_token)
        if self.login_expired:
            raise PlaidError(LOGIN_REQUIRED, "ITEM_ERROR", "fake: login expired")
        if self.balance_failure:
            failure, self.balance_failure = self.balance_failure, None
            raise failure
        if self.checking_balance is None:
            return []
        savings = {"account_id": "fake-savings", "type": "depository", "subtype": "savings",
                   "balances": {"available": 999999, "current": 999999}}
        checking = {"account_id": CHECKING_ACCOUNT_ID, "type": "depository", "subtype": "checking",
                    "balances": {"available": self.checking_balance, "current": "0"}}
        text = json.dumps({"accounts": [savings, checking]}).replace(
            f'"available": "{self.checking_balance}"', f'"available": {self.checking_balance}')
        return [parse_account(a) for a in decode_json(text)["accounts"]]

    def sync_transactions(self, access_token: str, cursor: str) -> TransactionChanges:
        self.sync_calls.append((access_token, cursor))
        if self.login_expired:
            raise PlaidError(LOGIN_REQUIRED, "ITEM_ERROR", "fake: login expired")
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
