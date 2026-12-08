"""Sync: bring the bank's transactions into the database.

Asks Plaid for everything added, modified and removed since the stored
cursor, then applies it all in one database transaction together with the
new cursor. If Plaid fails, nothing is written except the error message, so
existing data is never lost or half-updated.

A transaction's owner fields (category, set-individually flag, note) are
never overwritten by Plaid's data. When a pending transaction posts, Plaid
removes the pending one and adds a posted one that points back at it; the
posted one takes over the pending one's owner fields. A transaction still
without a category then gets the saved categorization for its matching key,
if there is one.
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime

import httpx

from financeer import categorization, connection
from financeer.matching import matching_key
from financeer.plaid_adapter import LOGIN_REQUIRED, PlaidAdapter, PlaidError, PlaidTransaction


@dataclass
class SyncResult:
    added: int = 0
    modified: int = 0
    removed: int = 0
    error: str | None = None


def sync(conn: sqlite3.Connection, plaid: PlaidAdapter, access_token: str, now: datetime) -> SyncResult:
    if not access_token:
        return _failed(conn, "No bank is connected yet, so there is nothing to sync.")
    cursor = conn.execute("SELECT sync_cursor FROM connection").fetchone()["sync_cursor"]
    try:
        changes = plaid.sync_transactions(access_token, cursor)
    except PlaidError as error:
        if error.error_code == LOGIN_REQUIRED:
            connection.mark_login_required(conn, True)  # shows the Reconnect banner
        return _failed(conn, plaid_error_message(error))
    except httpx.HTTPError:
        return _failed(conn, "Could not reach Plaid. Check the internet connection and try again.")

    with conn:  # one database transaction: all of it, or none of it
        for tx in changes.added + changes.modified:
            _upsert(conn, tx)
        for plaid_id in changes.removed:
            conn.execute("DELETE FROM transactions WHERE plaid_id = ?", (plaid_id,))
        conn.execute(
            "UPDATE connection SET sync_cursor = ?, last_synced_at = ?, last_sync_error = NULL, "
            "login_required = 0",
            # An empty cursor means Plaid isn't ready yet: keep the one we have.
            (changes.next_cursor or cursor, now.isoformat(timespec="seconds")),
        )
    return SyncResult(added=len(changes.added), modified=len(changes.modified),
                      removed=len(changes.removed))


def plaid_error_message(error: PlaidError) -> str:
    if error.error_code == LOGIN_REQUIRED:
        return "Your bank login has expired. Reconnect the bank in Settings, then sync again."
    if error.error_code in ("INSTITUTION_DOWN", "INSTITUTION_NOT_RESPONDING"):
        return "The bank is not responding right now. Try again later."
    return f"Plaid returned an error ({error.error_code or 'unknown'}). Try again later."


def _failed(conn: sqlite3.Connection, message: str) -> SyncResult:
    with conn:
        conn.execute("UPDATE connection SET last_sync_error = ?", (message,))
    return SyncResult(error=message)


def _upsert(conn: sqlite3.Connection, tx: PlaidTransaction) -> None:
    """Insert or update by Plaid id. Only Plaid's fields change on update."""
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
        f"INSERT INTO transactions ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT (plaid_id) DO UPDATE SET {updates}",
        plaid_fields,
    )
    if tx.pending_plaid_id:
        _carry_over_from_pending(conn, posted_id=tx.plaid_id, pending_id=tx.pending_plaid_id)
    # Still no category: a saved categorization for its matching key gives it one.
    categorization.apply_saved_categorization(conn, tx.plaid_id)


def _carry_over_from_pending(conn: sqlite3.Connection, posted_id: str, pending_id: str) -> None:
    """Give the posted transaction the owner fields of the pending one it replaces."""
    conn.execute(
        """
        UPDATE transactions
        SET category_id = pending.category_id,
            category_set_individually = pending.category_set_individually,
            note = pending.note
        FROM (SELECT category_id, category_set_individually, note
              FROM transactions WHERE plaid_id = ?) AS pending
        WHERE plaid_id = ? AND transactions.category_id IS NULL AND transactions.note = ''
        """,
        (pending_id, posted_id),
    )
