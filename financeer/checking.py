"""The Checking balance: what the bank says is in the checking account.

Sync reads it on every successful sync (Plaid's free cached `available`
balance, the number the bank's own app shows) and stores it with the time it
was read. A failed sync stores nothing, so the last good balance and its
"as of" time stay. One checking account is assumed.
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from financeer.plaid_adapter import PlaidAccount


@dataclass(frozen=True)
class Balances:
    """The three cards at the top of the current month's Budget page."""
    checking_cents: int
    as_of: str  # ISO time the Checking balance was read
    in_funds_cents: int  # every Current fund balance added up

    @property
    def available_cents(self) -> int:
        return self.checking_cents - self.in_funds_cents


def checking_account(accounts: list[PlaidAccount]) -> PlaidAccount | None:
    """The checking account among the connection's accounts, if the bank reports one with a balance."""
    return next((a for a in accounts if a.subtype == "checking" and a.available_cents is not None), None)


def store(conn: sqlite3.Connection, account: PlaidAccount, now: datetime) -> None:
    """Record the account's balance as read at `now`. Call inside the sync's database transaction."""
    conn.execute(
        """
        INSERT INTO checking_balances (account_id, available_cents, as_of) VALUES (?, ?, ?)
        ON CONFLICT (account_id) DO UPDATE SET available_cents = excluded.available_cents, as_of = excluded.as_of
        """, (account.account_id, account.available_cents, now.isoformat(timespec="seconds")))


def balances(conn: sqlite3.Connection, in_funds_cents: int) -> Balances | None:
    """The latest Checking balance split by `in_funds_cents` (which the Funds module
    works out: call funds.balances); None until a balance has been read."""
    row = conn.execute("SELECT available_cents, as_of FROM checking_balances ORDER BY as_of DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return Balances(checking_cents=row["available_cents"], as_of=row["as_of"], in_funds_cents=in_funds_cents)
