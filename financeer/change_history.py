"""Change history: every category change on transactions, and its Undo.

A change is recorded right after it is made, with each affected transaction's
prior state (its category and whether that was set individually). A bulk
change ("Also apply to the N others like it") also records the saved
categorization it created, or the category that saved categorization had
before. Undo puts all of that back exactly and keeps the entry, marked undone.

History keeps category ids, so a category that history refers to can only be
archived, never deleted (see `referenced_categories`).
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from financeer.categorization import BulkChange, NotFound, PriorState

BULK, SINGLE = "bulk", "single"


@dataclass(frozen=True)
class Change:
    """One entry in the Recent changes list."""
    id: int
    kind: str  # BULK or SINGLE
    made_at: str  # ISO date and time
    category_name: str
    transactions: int  # how many transactions it changed
    matching_key: str | None  # bulk only
    transaction_name: str | None  # single only
    transaction_date: str | None  # single only
    undone: bool


def prior_state(conn: sqlite3.Connection, plaid_id: str) -> PriorState:
    """A transaction's category now, read before a single change."""
    tx = conn.execute("SELECT category_id, category_set_individually FROM transactions WHERE plaid_id = ?",
                      (plaid_id,)).fetchone()
    if not tx:
        raise NotFound(f"no transaction {plaid_id}")
    return PriorState(plaid_id, tx["category_id"], bool(tx["category_set_individually"]))


def record_single(conn: sqlite3.Connection, prior: PriorState, now: datetime) -> int:
    """Record a category set on one transaction (`prior` is from `prior_state`,
    read before the change). Returns the change's id."""
    tx = conn.execute("SELECT category_id, date, COALESCE(merchant_name, name) AS list_name "
                      "FROM transactions WHERE plaid_id = ?", (prior.plaid_id,)).fetchone()
    with conn:
        change_id = conn.execute(
            "INSERT INTO changes (kind, made_at, category_id, transaction_name, transaction_date) "
            "VALUES (?, ?, ?, ?, ?)",
            (SINGLE, _iso(now), tx["category_id"], tx["list_name"], tx["date"])).lastrowid
        _record_prior_states(conn, change_id, [prior])
    return change_id


def record_bulk(conn: sqlite3.Connection, change: BulkChange, now: datetime) -> int:
    """Record what an "Also apply" did. Returns the change's id."""
    with conn:
        change_id = conn.execute(
            "INSERT INTO changes (kind, made_at, category_id, matching_key, created_saved_categorization, "
            "previous_saved_category_id) VALUES (?, ?, ?, ?, ?, ?)",
            (BULK, _iso(now), change.category_id, change.matching_key,
             int(change.previous_saved_category_id is None), change.previous_saved_category_id)).lastrowid
        _record_prior_states(conn, change_id, change.changed)
    return change_id


def undo(conn: sqlite3.Connection, change_id: int, now: datetime) -> None:
    """Put back every affected transaction's prior state and the saved
    categorization, and mark the change undone. Undoing twice does nothing."""
    change = conn.execute("SELECT * FROM changes WHERE id = ?", (change_id,)).fetchone()
    if not change:
        raise NotFound(f"no change {change_id}")
    if change["undone_at"]:
        return
    with conn:
        # A pending transaction may have posted since: its posted row
        # (pending_plaid_id = the pending one's id) is restored too.
        conn.execute(
            """
            UPDATE transactions
            SET category_id = p.category_id, category_set_individually = p.category_set_individually
            FROM change_prior_states p
            WHERE p.change_id = ? AND (transactions.plaid_id = p.plaid_id OR transactions.pending_plaid_id = p.plaid_id)
            """,
            (change_id,))
        if change["kind"] == BULK and change["created_saved_categorization"]:
            conn.execute("DELETE FROM saved_categorizations WHERE matching_key = ?", (change["matching_key"],))
        elif change["kind"] == BULK:
            conn.execute(
                "INSERT INTO saved_categorizations (matching_key, category_id) VALUES (?, ?) "
                "ON CONFLICT (matching_key) DO UPDATE SET category_id = excluded.category_id",
                (change["matching_key"], change["previous_saved_category_id"]))
        conn.execute("UPDATE changes SET undone_at = ? WHERE id = ?", (_iso(now), change_id))


def recent_changes(conn: sqlite3.Connection, limit: int = 20) -> list[Change]:
    """The newest changes first, undone ones included."""
    rows = conn.execute(
        """
        SELECT ch.*, c.name AS category_name,
               (SELECT COUNT(*) FROM change_prior_states p WHERE p.change_id = ch.id) AS transactions
        FROM changes ch JOIN categories c ON c.id = ch.category_id
        ORDER BY ch.id DESC LIMIT ?
        """,
        (limit,)).fetchall()
    return [Change(r["id"], r["kind"], r["made_at"], r["category_name"], r["transactions"], r["matching_key"],
                   r["transaction_name"], r["transaction_date"], r["undone_at"] is not None) for r in rows]


def referenced_categories(conn: sqlite3.Connection) -> set[int]:
    """Ids of categories change history refers to. Deleting one would make an
    Undo restore a category that no longer exists, so they can only be archived."""
    return {r[0] for r in conn.execute(
        """
        SELECT category_id FROM changes
        UNION SELECT previous_saved_category_id FROM changes WHERE previous_saved_category_id IS NOT NULL
        UNION SELECT category_id FROM change_prior_states WHERE category_id IS NOT NULL
        """)}


def _record_prior_states(conn: sqlite3.Connection, change_id: int, states: list[PriorState]) -> None:
    conn.executemany(
        "INSERT INTO change_prior_states (change_id, plaid_id, category_id, category_set_individually) "
        "VALUES (?, ?, ?, ?)",
        [(change_id, s.plaid_id, s.category_id, int(s.category_set_individually)) for s in states])


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")
