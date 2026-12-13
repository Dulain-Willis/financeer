"""Sync: bring the bank's transactions into the database.

Asks Plaid for everything added, modified and removed since the stored
cursor, and for the Checking balance, then applies it all in one database
transaction together with the new cursor. If Plaid fails, nothing is written except the error message, so
existing data is never lost or half-updated.

A transaction's owner fields (category, set-individually flag, note) are
never overwritten by Plaid's data. When a pending transaction posts, Plaid
removes the pending one and adds a posted one that points back at it; the
posted one takes over the pending one's owner fields. A transaction still
without a category then gets the saved categorization for its matching key,
if there is one.

A brand-new connection (Connect again after an existing one) re-sends the
whole history with new Plaid ids. On its first sync, each posted transaction
that matches one already here (same date, amount, name and original
description; one to one) takes over that row, keeping the owner's fields, so
nothing is imported twice. Anything that matches nothing is added.
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from financeer import categorization, checking, connection, db, funds
from financeer.matching import matching_key
from financeer.plaid_adapter import LOGIN_REQUIRED, UNREACHABLE, PlaidAdapter, PlaidError, PlaidTransaction


@dataclass
class SyncResult:
    added: int = 0
    modified: int = 0
    removed: int = 0
    error: str | None = None


def sync(conn: sqlite3.Connection, plaid: PlaidAdapter, access_token: str, now: datetime) -> SyncResult:
    if not access_token:
        return _failed(conn, "No bank is connected yet, so there is nothing to sync.")
    state = conn.execute("SELECT sync_cursor, new_connection FROM connection").fetchone()
    cursor = state["sync_cursor"]
    try:
        changes = plaid.sync_transactions(access_token, cursor)
        account = checking.checking_account(plaid.get_accounts(access_token))
    except PlaidError as error:
        if error.error_code == LOGIN_REQUIRED:
            connection.mark_login_required(conn, True)  # shows the Reconnect banner
        return _failed(conn, plaid_error_message(error))

    with db.transaction(conn):  # all of it, or none of it
        if state["new_connection"]:
            _take_over_existing_rows(conn, changes.added)
        for tx in changes.added + changes.modified:
            _upsert(conn, tx, now)
        for plaid_id in changes.removed:
            conn.execute("DELETE FROM transactions WHERE plaid_id = ?", (plaid_id,))
        if account:
            checking.store(conn, account, now)
        conn.execute(
            "UPDATE connection SET sync_cursor = ?, last_synced_at = ?, last_sync_error = NULL, "
            "login_required = 0, new_connection = 0",
            # An empty cursor means Plaid isn't ready yet: keep the one we have.
            (changes.next_cursor or cursor, now.isoformat(timespec="seconds")),
        )
    return SyncResult(added=len(changes.added), modified=len(changes.modified),
                      removed=len(changes.removed))


def plaid_error_message(error: PlaidError) -> str:
    if error.error_code == UNREACHABLE:
        return "Could not reach Plaid. Check the internet connection and try again."
    if error.error_code == LOGIN_REQUIRED:
        return "Your bank login has expired. Reconnect the bank in Settings, then sync again."
    if error.error_code in ("INSTITUTION_DOWN", "INSTITUTION_NOT_RESPONDING"):
        return "The bank is not responding right now. Try again later."
    return f"Plaid returned an error ({error.error_code or 'unknown'}). Try again later."


def _failed(conn: sqlite3.Connection, message: str) -> SyncResult:
    with db.transaction(conn):
        conn.execute("UPDATE connection SET last_sync_error = ?", (message,))
    return SyncResult(error=message)


def _take_over_existing_rows(conn: sqlite3.Connection, added: list[PlaidTransaction]) -> None:
    """First sync after a brand-new connection: give each added posted
    transaction that matches a row from the old connection that row, by
    moving the row to the new Plaid id. _upsert then updates Plaid's fields
    and leaves the owner's alone."""
    resent = {tx.plaid_id for tx in added}
    taken: set[int] = set()
    for tx in added:
        if tx.pending or conn.execute("SELECT 1 FROM transactions WHERE plaid_id = ?", (tx.plaid_id,)).fetchone():
            continue
        candidates = conn.execute(
            "SELECT id, plaid_id FROM transactions WHERE pending = 0 AND date = ? AND amount_cents = ? "
            "AND name = ? AND original_description IS ? ORDER BY id",
            (tx.date, tx.amount_cents, tx.name, tx.original_description)).fetchall()
        old = next((r for r in candidates if r["plaid_id"] not in resent and r["id"] not in taken), None)
        if old is None:
            continue
        taken.add(old["id"])
        conn.execute("UPDATE transactions SET plaid_id = ? WHERE id = ?", (tx.plaid_id, old["id"]))
        # Undo finds transactions by Plaid id.
        conn.execute("UPDATE change_prior_states SET plaid_id = ? WHERE plaid_id = ?", (tx.plaid_id, old["plaid_id"]))


def _upsert(conn: sqlite3.Connection, tx: PlaidTransaction, now: datetime) -> None:
    """Insert or update by Plaid id. Only Plaid's fields change on update.
    A new row records when the app first saw it (seen_at: the Funds walk places
    it no later than that, nor earlier than when it was put in its Fund)."""
    plaid_fields = {
        "plaid_id": tx.plaid_id,
        "date": tx.date,
        "authorized_date": tx.authorized_date,
        "amount_cents": tx.amount_cents,
        "name": tx.name,
        "original_description": tx.original_description,
        "merchant_name": tx.merchant_name,
        "suggested_category": tx.suggested_category,
        "suggested_category_detail": tx.suggested_category_detail,
        "payment_channel": tx.payment_channel,
        "pending": int(tx.pending),
        "pending_plaid_id": tx.pending_plaid_id,
        "matching_key": matching_key(tx.merchant_name, tx.name),
    }
    columns = ", ".join(plaid_fields)
    placeholders = ", ".join(f":{c}" for c in plaid_fields)
    updates = ", ".join(f"{c} = excluded.{c}" for c in plaid_fields if c != "plaid_id")
    conn.execute(
        f"INSERT INTO transactions ({columns}, seen_at) VALUES ({placeholders}, :seen_at) "
        f"ON CONFLICT (plaid_id) DO UPDATE SET {updates}",
        plaid_fields | {"seen_at": now.isoformat(timespec="microseconds")},
    )
    if tx.pending_plaid_id:
        _carry_over_from_pending(conn, posted_id=tx.plaid_id, pending_id=tx.pending_plaid_id)
    # Still no category: a saved categorization for its matching key gives it one.
    categorization.apply_saved_categorization(conn, tx.plaid_id, now)


def _carry_over_from_pending(conn: sqlite3.Connection, posted_id: str, pending_id: str) -> None:
    """Give the posted transaction the owner fields of the pending one it replaces
    (with when it was put in its Fund and whether it draws from it), and the
    moment the pending one was first seen: it keeps its place in a Fund's history."""
    conn.execute(
        """
        UPDATE transactions
        SET category_id = pending.category_id,
            category_set_individually = pending.category_set_individually,
            fund_assigned_at = pending.fund_assigned_at,
            fund_answer = pending.fund_answer,
            note = pending.note
        FROM (SELECT category_id, category_set_individually, fund_assigned_at, fund_answer, note
              FROM transactions WHERE plaid_id = ?) AS pending
        WHERE plaid_id = ? AND transactions.category_id IS NULL AND transactions.note = ''
        """,
        (pending_id, posted_id),
    )
    conn.execute(
        "UPDATE transactions SET seen_at = COALESCE((SELECT seen_at FROM transactions WHERE plaid_id = ?), seen_at)"
        " WHERE plaid_id = ?",
        (pending_id, posted_id),
    )
    funds.transaction_posted(conn, pending_id, posted_id)
