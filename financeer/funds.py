"""Funds: set-aside parts of the real Checking balance (see GLOSSARY.md and
docs/adr/0001-funds-are-part-of-the-checking-balance.md).

A Fund is a category of the third kind (categorization.FUND). It has a Fund
target and an optional Monthly fund contribution, kept on its category row; it
never belongs to a category group and never has a Category budget.

This module owns every Fund rule. Routes and templates only call it and show
what it returns; they never decide anything about a Fund themselves.

Its interface, as the spec grows it:
- reading: `funds` (each Fund with its Current fund balance), and later
  Available, per-month activity and the open notices;
- commands: `create`, and later contribute, withdraw, change settings,
  archive, restore, delete, answer a notice and undo. Each validates what the
  owner typed and raises FundError, whose message is shown to the owner.

The Current fund balance is never stored: it is always derived from the
Fund's history (ledger entries and the transactions in the Fund). Until the
ledger exists (ticket #23) every Fund's history is empty, so it is $0.00.
"""
import sqlite3
from dataclasses import dataclass

from financeer import categorization, db, money
from financeer.categorization import FUND, CategoryError


class FundError(CategoryError):
    """Something the owner asked of a Fund is refused. The message says why."""


@dataclass(frozen=True)
class Fund:
    id: int
    name: str
    target_cents: int
    monthly_cents: int | None  # None: no Monthly fund contribution
    balance_cents: int  # the Current fund balance, derived

    @property
    def full(self) -> bool:
        """It has reached its Fund target."""
        return self.balance_cents >= self.target_cents

    @property
    def percent(self) -> int:
        """Progress toward the target, 0-100."""
        return max(0, min(100, self.balance_cents * 100 // self.target_cents))


def funds(conn: sqlite3.Connection) -> list[Fund]:
    """Funds that are not archived, in the order they were created."""
    rows = conn.execute(
        "SELECT id, name, fund_target_cents, fund_monthly_cents FROM categories"
        " WHERE type = ? AND archived = 0 ORDER BY id", (FUND,)).fetchall()
    return [Fund(r["id"], r["name"], r["fund_target_cents"], r["fund_monthly_cents"], _balance(conn, r["id"]))
            for r in rows]


def create(conn: sqlite3.Connection, name: str, target: str, monthly: str = "") -> int:
    """New fund: `name`, `target` and `monthly` are what the owner typed
    ("1,000", "$12.50"; an empty `monthly` means none). Returns the Fund's id.
    Raises FundError, and creates nothing, for a missing name or target, a name
    any category already has, or an amount that is not one."""
    if not " ".join(name.split()):
        raise FundError("Enter a name for the fund.")
    target_cents = _amount(target, "Enter a target, like 1000.")
    if target_cents is None:
        raise FundError("Enter a target, like 1000.")
    monthly_cents = _amount(monthly, "Enter a monthly amount, like 100, or leave it empty.")
    with db.transaction(conn):
        name = categorization.checked_name(conn, name)
        return conn.execute(
            "INSERT INTO categories (name, type, fund_target_cents, fund_monthly_cents) VALUES (?, ?, ?, ?)",
            (name, FUND, target_cents, monthly_cents)).lastrowid


def _balance(conn: sqlite3.Connection, fund_id: int) -> int:
    """The Current fund balance: derived from the Fund's history, never stored."""
    return 0  # no history can exist yet: the ledger arrives with Fund contributions (#23)


def _amount(text: str, refusal: str) -> int | None:
    """Typed dollars as cents: "1,200.50" -> 120050; "" or 0 -> None. Raises FundError(refusal)
    for anything that is not a positive amount of whole cents."""
    text = text.strip().replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        cents = money.to_cents(text)
    except ValueError:
        raise FundError(refusal) from None
    if cents < 0:
        raise FundError(refusal)
    return cents or None
