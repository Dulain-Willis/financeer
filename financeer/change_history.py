"""Change history: every category change on transactions, and its Undo.

Each category change the owner makes goes through this module, which makes
the change and records it in one database transaction: either both happen
or neither does. The record holds each affected transaction's prior state
(its category, whether that was set individually, and when it was put in its
Fund and whether it drew from it, if it was in one). A bulk change ("Also
apply to the N others like it") also records the saved categorization it
created, or the category that saved categorization had before.

Undo puts that back and keeps the entry, marked undone. It never overwrites
a later edit: a transaction whose category changed again since is left as it
is, and Undo says how many were. Undoing a bulk change also reverts the
transactions its saved categorization categorized in later syncs.

History keeps category ids and names. A category that a change not yet
undone refers to can only be archived, never deleted
(categorization.categories_in_use / delete_category).
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from financeer import categorization, db, funds, transactions
from financeer.categorization import ALL, BulkChange, NotFound, PriorState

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


@dataclass(frozen=True)
class Made:
    """A category change just made and recorded."""
    change_id: int
    kind: str  # BULK or SINGLE
    category_name: str
    transactions: int  # how many transactions it changed
    transaction_name: str  # the list name of the transaction the owner changed


# --- making a change -----------------------------------------------------------

def choose_category(conn: sqlite3.Connection, plaid_id: str, category_id: int, scope: str,
                    now: datetime, overspend_ok: bool = False, past_target: str | None = None,
                    fund_answer: str | None = None) -> Made:
    """A category picked in a transaction's dropdown, for just this one or (scope ALL) for all like it.

    The Funds module previews the change first. When it would take a Fund below
    $0 it raises funds.Overspend, unless `overspend_ok` says the owner already
    said OK in the overspend popup. When it would take a Fund past its target it
    raises funds.ChangePastTarget, unless `past_target` (funds.FIT or
    funds.RAISE) answers that. When it puts charges from an earlier month in a
    Fund it raises funds.EarlierMonth instead of asking about overspending,
    unless `fund_answer` (funds.PAY or funds.LABEL) answers for all of them.
    Either way nothing changes until then; the change and what the owner
    confirmed are recorded together."""
    with db.transaction(conn):
        targets = categorization.matching_targets(conn, plaid_id) if scope == ALL else [plaid_id]
        confirm = _checked_funds(conn, {t: category_id for t in targets}, overspend_ok, past_target, now,
                                 fund_answer)
        if scope == ALL:
            made = _record_bulk(conn, plaid_id, categorization.apply_to_matching(conn, plaid_id, category_id, now,
                                                                                 fund_answer), now)
        else:
            prior = _prior_state(conn, plaid_id)
            categorization.set_category(conn, plaid_id, category_id, now, fund_answer)
            made = _record_single(conn, prior, now)
        confirm()
        return made


def add_and_choose_category(conn: sqlite3.Connection, plaid_id: str, name: str, type: str, group: str,
                            new_group_name: str, scope: str, now: datetime, past_target: str | None = None) -> Made:
    """"+ Add category" in a transaction's dropdown: add it and use it. A new
    category is never a Fund, but moving a charge out of one can take it past
    its target: asked as in `choose_category`."""
    with db.transaction(conn):
        targets = categorization.matching_targets(conn, plaid_id) if scope == ALL else [plaid_id]
        confirm = _checked_funds(conn, {t: None for t in targets}, None, past_target, now)
        if scope == ALL:
            change = categorization.apply_new_to_matching(conn, plaid_id, name, type, now, group, new_group_name)
            made = _record_bulk(conn, plaid_id, change, now)
        else:
            prior = _prior_state(conn, plaid_id)
            categorization.set_new_category(conn, plaid_id, name, type, now, group, new_group_name)
            made = _record_single(conn, prior, now)
        confirm()
        return made


def use_suggestion(conn: sqlite3.Connection, plaid_id: str, now: datetime, past_target: str | None = None) -> Made:
    """The one-click choice of Plaid's suggested category (never a Fund). Moving
    a charge out of a Fund can take it past its target: asked as in `choose_category`."""
    with db.transaction(conn):
        confirm = _checked_funds(conn, {plaid_id: None}, None, past_target, now)
        prior = _prior_state(conn, plaid_id)
        categorization.use_suggestion(conn, plaid_id, now)
        made = _record_single(conn, prior, now)
        confirm()
        return made


def _checked_funds(conn: sqlite3.Connection, moves: dict[str, int | None], overspend_ok: bool | None,
                   past_target: str | None, now: datetime, fund_answer: str | None = None) -> Callable[[], None]:
    """Ask the Funds module what moving these transactions ({plaid_id: category
    id, None when not a Fund}) would do. Raises funds.EarlierMonth (charges
    from an earlier month going into a Fund: pay from it, or just label?) or
    funds.Overspend, then funds.ChangePastTarget, while the owner has not
    answered. The earlier-month question shows what paying would overspend, so
    it replaces the overspend popup. `overspend_ok` None: this change does not
    ask about overspending (a refund moved out by "+ Add category" or the
    suggestion; #28's banner covers it). Returns what records the owner's
    answers; call it after making the change, in the same database transaction."""
    earlier = categorization.fund_answer_needed(conn, moves, now)
    if earlier and fund_answer not in (funds.PAY, funds.LABEL):
        raise funds.EarlierMonth(funds.earlier_month_question(conn, moves, earlier, now))
    proposed = funds.preview(conn, moves, now, {plaid_id: fund_answer for plaid_id in earlier})
    if proposed.overspent and overspend_ok is False and not earlier:
        raise funds.Overspend(proposed)
    past = funds.check_past_target(proposed, past_target)

    def confirm() -> None:
        if overspend_ok or earlier:
            funds.confirm_overspends(conn, proposed, now)
        funds.answer_past_target(conn, past, past_target, now)
    return confirm


# --- undo ------------------------------------------------------------------------

def undo(conn: sqlite3.Connection, change_id: int, now: datetime) -> int:
    """Put back every affected transaction's prior state and the saved
    categorization, and mark the change undone. Undoing twice does nothing.

    Only what still is as this change left it is put back: returns how many
    transactions were left alone because they changed since."""
    change = conn.execute("SELECT * FROM changes WHERE id = ?", (change_id,)).fetchone()
    if not change:
        raise NotFound(f"no change {change_id}")
    if change["undone_at"]:
        return 0
    # What this change set on each transaction.
    made = (change["category_id"], int(change["kind"] == SINGLE))
    skipped = 0
    with db.transaction(conn):
        priors = conn.execute("SELECT * FROM change_prior_states WHERE change_id = ?", (change_id,)).fetchall()
        for prior in priors:
            # A pending transaction may have posted since: its posted row
            # (pending_plaid_id = the pending one's id) is restored too.
            for tx in conn.execute(
                    "SELECT plaid_id, category_id, category_set_individually FROM transactions "
                    "WHERE plaid_id = ? OR pending_plaid_id = ?", (prior["plaid_id"], prior["plaid_id"])):
                if (tx["category_id"], tx["category_set_individually"]) != made:
                    skipped += 1
                    continue
                conn.execute("UPDATE transactions SET category_id = ?, category_set_individually = ?, "
                             "fund_assigned_at = ?, fund_answer = ? WHERE plaid_id = ?",
                             (prior["category_id"], prior["category_set_individually"],
                              prior["fund_assigned_at"], prior["fund_answer"], tx["plaid_id"]))
        if change["kind"] == BULK:
            _undo_saved_categorization(conn, change, now)
        conn.execute("UPDATE changes SET undone_at = ? WHERE id = ?", (_iso(now), change_id))
    return skipped


def _undo_saved_categorization(conn: sqlite3.Connection, change: sqlite3.Row, now: datetime) -> None:
    """Put the key's saved categorization back as it was, unless a later change
    replaced it, and revert what it categorized during later syncs (they get the
    earlier saved category `now`: they were never in it before)."""
    key, category_id = change["matching_key"], change["category_id"]
    previous = None if change["created_saved_categorization"] else change["previous_saved_category_id"]
    # Transactions with the key that the saved categorization categorized after
    # the change: not set individually, still in its category, and not part of
    # the change itself.
    synced_since = conn.execute(
        """
        SELECT plaid_id FROM transactions
        WHERE matching_key = ? AND category_set_individually = 0 AND category_id = ?
          AND plaid_id NOT IN (SELECT plaid_id FROM change_prior_states WHERE change_id = ?)
          AND (pending_plaid_id IS NULL
               OR pending_plaid_id NOT IN (SELECT plaid_id FROM change_prior_states WHERE change_id = ?))
        """, (key, category_id, change["id"], change["id"])).fetchall()
    categorization.set_categories(conn, [(r["plaid_id"], previous) for r in synced_since], now)
    if previous is None:
        conn.execute("DELETE FROM saved_categorizations WHERE matching_key = ? AND category_id = ?",
                     (key, category_id))
    else:
        conn.execute("UPDATE saved_categorizations SET category_id = ? WHERE matching_key = ? AND category_id = ?",
                     (previous, key, category_id))


# --- the Recent changes list -----------------------------------------------------

def recent_changes(conn: sqlite3.Connection, limit: int = 20) -> list[Change]:
    """The newest changes first, undone ones included."""
    rows = conn.execute(
        """
        SELECT ch.*, COALESCE(c.name, ch.category_name) AS shown_category,
               (SELECT COUNT(*) FROM change_prior_states p WHERE p.change_id = ch.id) AS transactions
        FROM changes ch LEFT JOIN categories c ON c.id = ch.category_id
        ORDER BY ch.id DESC LIMIT ?
        """,
        (limit,)).fetchall()
    return [Change(r["id"], r["kind"], r["made_at"], r["shown_category"], r["transactions"], r["matching_key"],
                   r["transaction_name"], r["transaction_date"], r["undone_at"] is not None) for r in rows]


# --- recording -------------------------------------------------------------------

def _prior_state(conn: sqlite3.Connection, plaid_id: str) -> PriorState:
    """A transaction's category now, read before a single change."""
    tx = conn.execute("SELECT category_id, category_set_individually, fund_assigned_at, fund_answer"
                      " FROM transactions WHERE plaid_id = ?", (plaid_id,)).fetchone()
    if not tx:
        raise NotFound(f"no transaction {plaid_id}")
    return PriorState(plaid_id, tx["category_id"], bool(tx["category_set_individually"]), tx["fund_assigned_at"],
                      tx["fund_answer"])


def _record_single(conn: sqlite3.Connection, prior: PriorState, now: datetime) -> Made:
    tx = conn.execute("SELECT t.category_id, c.name AS category_name, t.date FROM transactions t "
                      "JOIN categories c ON c.id = t.category_id WHERE t.plaid_id = ?",
                      (prior.plaid_id,)).fetchone()
    name = transactions.display_name(conn, prior.plaid_id)
    change_id = conn.execute(
        "INSERT INTO changes (kind, made_at, category_id, category_name, transaction_name, transaction_date) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (SINGLE, _iso(now), tx["category_id"], tx["category_name"], name, tx["date"])).lastrowid
    _record_prior_states(conn, change_id, [prior])
    return Made(change_id, SINGLE, tx["category_name"], 1, name)


def _record_bulk(conn: sqlite3.Connection, plaid_id: str, change: BulkChange, now: datetime) -> Made:
    change_id = conn.execute(
        "INSERT INTO changes (kind, made_at, category_id, category_name, matching_key, "
        "created_saved_categorization, previous_saved_category_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (BULK, _iso(now), change.category_id, change.category_name, change.matching_key,
         int(change.previous_saved_category_id is None), change.previous_saved_category_id)).lastrowid
    _record_prior_states(conn, change_id, change.changed)
    return Made(change_id, BULK, change.category_name, len(change.changed),
                transactions.display_name(conn, plaid_id))


def _record_prior_states(conn: sqlite3.Connection, change_id: int, states: list[PriorState]) -> None:
    conn.executemany(
        "INSERT INTO change_prior_states (change_id, plaid_id, category_id, category_set_individually, "
        "fund_assigned_at, fund_answer) VALUES (?, ?, ?, ?, ?, ?)",
        [(change_id, s.plaid_id, s.category_id, int(s.category_set_individually), s.fund_assigned_at,
          s.fund_answer) for s in states])


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")
