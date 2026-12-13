"""Funds: set-aside parts of the real Checking balance (see GLOSSARY.md and
docs/adr/0001-funds-are-part-of-the-checking-balance.md).

A Fund is a category of the third kind (categorization.FUND). It has a Fund
target and an optional Monthly fund contribution, kept on its category row; it
never belongs to a category group and never has a Category budget.

This module owns every Fund rule. Routes and templates only call it and show
what it returns; they never decide anything about a Fund themselves.

Its interface, as the spec grows it:
- reading: `funds` (each Fund with its Current fund balance), `fund`,
  `in_funds`, `available`, `balances`, `history` (a Fund's last six months);
  later per-month activity and the open notices;
- previews for popups: `preview` (what a proposed category change would do to
  every Fund it touches: below $0 or past its target, and by how much),
  `Overspend` and `confirm_overspends` (#27), `check_past_target` and
  `answer_past_target` (#29), `EarlierMonth` and `earlier_month_question`
  (a charge from an earlier month put in a Fund: pay from it, or just label);
- notices: `notices` (the open banners), `answer_notice` and `answer_moves_money`,
  `earlier_notice_question` (the dialog of the notice for charges a sync put in a Fund),
  and for "Available is negative" `cover_choices`, `cover_preview`, `cover` and
  `watch_available`;
- commands: `create`, `contribute`, `withdraw`, `undo`, `change_settings`
  (with `target_preview` for its warning), `archive`, `restore`, `delete`
  (with `archived_funds` for the Archived section). Each validates what the owner
  typed and raises FundError, whose message is shown to the owner.

The Current fund balance is never stored. It is derived by `_walk`, which
replays every Fund's history in time order: the fund ledger (the fund_entries
table) and, from ticket #26, the transactions in the Fund that draw from it (all
but a charge from an earlier month the owner only labelled with the Fund, or has
not answered for yet). See "The walk" below.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from financeer import categorization, checking, db, money
from financeer.categorization import FUND, CategoryError, NotFound

# Ledger entry kinds (fund_entries.kind).
CONTRIBUTION = "contribution"  # a Fund contribution by hand, the starting amount too
MONTHLY = "monthly"  # a Monthly fund contribution (#32)
WITHDRAWAL = "withdrawal"  # a Fund withdrawal
TARGET = "target"  # the Fund target from this moment on (amount_cents is the target)
ARCHIVE = "archive"  # archived: from here on the Fund stays at $0 (amount_cents is 0) (#35)
RESTORE = "restore"  # restored: the Fund counts again, from $0 (amount_cents is 0) (#35)
# Not a ledger kind: a transaction categorized into the Fund, as the walk sees it.
TRANSACTION = "transaction"

# The owner's answers for a charge from an earlier month put in a Fund (EarlierMonth):
# "Pay from this month's <Fund> money" or "Just label it" (transactions.fund_answer).
PAY = categorization.FUND_PAY
LABEL = categorization.FUND_LABEL

# The owner's answers to the over-target question (PastTarget).
FIT = "fit"  # "Add only up to the target"
RAISE = "raise"  # "Raise the target"


class FundError(CategoryError):
    """Something the owner asked of a Fund is refused. The message says why."""


class PastTarget(Exception):
    """A Fund contribution would take the Fund past its Fund target: the owner
    is asked first ("Add only up to the target" or "Raise the target")."""

    def __init__(self, fund: "Fund", cents: int):
        super().__init__(f"{fund.name} has {money.unsigned(fund.balance_cents)} and its target is "
                         f"{money.unsigned(fund.target_cents)}. Adding {money.unsigned(cents)} would make it "
                         f"{money.unsigned(fund.balance_cents + cents)}.")
        self.fund = fund
        self.cents = cents  # what the owner asked to contribute

    @property
    def fit_cents(self) -> int:
        """What "Add only up to the target" adds ($0: the Fund is already full)."""
        return self.fund.room_cents

    @property
    def raised_target_cents(self) -> int:
        """The target "Raise the target" sets: just enough for the whole amount."""
        return self.fund.balance_cents + self.cents


@dataclass(frozen=True)
class Fund:
    id: int
    name: str
    target_cents: int
    monthly_cents: int | None  # None: no Monthly fund contribution
    balance_cents: int  # the Current fund balance, derived
    deletable: bool = False  # no transaction, saved categorization or recent change uses it (#35)

    @property
    def full(self) -> bool:
        """It has reached its Fund target."""
        return self.balance_cents >= self.target_cents

    @property
    def percent(self) -> int:
        """Progress toward the target, 0-100."""
        return max(0, min(100, self.balance_cents * 100 // self.target_cents))

    @property
    def room_cents(self) -> int:
        """How much more fits before the Fund target."""
        return max(0, self.target_cents - self.balance_cents)


@dataclass(frozen=True)
class FundEntry:
    """A Fund contribution or Fund withdrawal that was made: what the toast says, and what its Undo undoes."""
    entry_id: int
    message: str


# ---- reading -------------------------------------------------------------------

def funds(conn: sqlite3.Connection) -> list[Fund]:
    """Funds that are not archived, in the order they were created."""
    walked = _walk(conn)
    in_use = categorization.categories_in_use(conn)
    rows = conn.execute(
        "SELECT id, name, fund_monthly_cents FROM categories"
        " WHERE type = ? AND archived = 0 ORDER BY id", (FUND,)).fetchall()
    # The target in effect comes from the walk too: a "raise the target" answer (#29) raises it.
    return [Fund(r["id"], r["name"], walked[r["id"]].target_cents, r["fund_monthly_cents"],
                 walked[r["id"]].balance_cents, r["id"] not in in_use)
            for r in rows]


@dataclass(frozen=True)
class ArchivedFund:
    """A Fund in the Funds page's Archived section. It holds $0 and keeps its settings for a Restore."""
    id: int
    name: str
    target_cents: int
    monthly_cents: int | None
    balance_cents: int  # always $0: everything since the archive passed through to Available
    archived_at: datetime | None  # when it was last archived
    deletable: bool  # no transaction, saved categorization or recent change uses it


def archived_funds(conn: sqlite3.Connection) -> list[ArchivedFund]:
    """Archived Funds, the most recently archived first."""
    walked = _walk(conn)
    in_use = categorization.categories_in_use(conn)
    rows = conn.execute(
        "SELECT c.id, c.name, c.fund_target_cents, c.fund_monthly_cents,"
        " (SELECT MAX(at) FROM fund_entries e WHERE e.fund_id = c.id AND e.kind = ?) AS archived_at"
        " FROM categories c WHERE c.type = ? AND c.archived = 1 ORDER BY archived_at DESC, c.id DESC",
        (ARCHIVE, FUND)).fetchall()
    return [ArchivedFund(r["id"], r["name"], walked[r["id"]].target_cents, r["fund_monthly_cents"],
                         walked[r["id"]].balance_cents,
                         datetime.fromisoformat(r["archived_at"]) if r["archived_at"] else None,
                         r["id"] not in in_use)
            for r in rows]


def fund(conn: sqlite3.Connection, fund_id: int) -> Fund:
    """One Fund that is not archived. Raises NotFound."""
    found = next((f for f in funds(conn) if f.id == fund_id), None)
    if found is None:
        raise NotFound(fund_id)
    return found


def in_funds(conn: sqlite3.Connection) -> int:
    """Every Current fund balance added up (archived Funds hold $0)."""
    return sum(state.balance_cents for state in _walk(conn).values())


def balances(conn: sqlite3.Connection) -> checking.Balances | None:
    """Checking, In funds and Available; None until a Checking balance has been read."""
    return checking.balances(conn, in_funds(conn))


def available(conn: sqlite3.Connection) -> int | None:
    """Available: the Checking balance minus every Current fund balance.
    None until a Checking balance has been read."""
    split = balances(conn)
    return None if split is None else split.available_cents


# ---- per-month activity ------------------------------------------------------------
#
# The Budget page's Funds section: what each Fund did in one calendar month,
# read from the walk at the month's two edges plus the events in between.

_END_OF_DAY = "T23:59:59.999999"  # a day's last moment (where `_history` counts a transaction at the latest)

@dataclass(frozen=True)
class FundMonth:
    """One Fund's activity in one month."""
    id: int
    name: str
    archived: bool  # archived as of the month's end
    target_cents: int  # the Fund target in effect at the end of the month
    start_cents: int  # the balance when the month began
    added_cents: int  # contributions and monthly contributions minus withdrawals and what a lowered
    #                   target sent back to Available (negative: more taken out)
    spent_cents: int  # transactions in the Fund, net of refunds (negative: more refunded than spent)
    end_cents: int  # the balance at the end of the month (now, for the current month)
    overspent_cents: int  # how much of the month's spending the Fund couldn't cover: it came out of Available
    # How much of the month's refunds (or other money in) stayed in Available because the Fund
    # was at its target (#29). start + added - spent + overspent - held_at_target = end.
    held_at_target_cents: int = 0

    @property
    def full(self) -> bool:
        return self.end_cents >= self.target_cents

    @property
    def percent(self) -> int:
        """Progress toward the target at the end of the month, 0-100."""
        return max(0, min(100, self.end_cents * 100 // self.target_cents))


def month_activity(conn: sqlite3.Connection, month: str) -> list[FundMonth]:
    """Each Fund's activity in `month` ("YYYY-MM"), in creation order: every
    Fund that existed by the month's end and was not archived at its end, plus
    one archived by then that had activity that month (#35). A transaction in a
    Fund while it was archived went to or came from Available, so it is not
    activity of the Fund."""
    first = date.fromisoformat(month + "-01")
    next_first = (first + timedelta(days=32)).replace(day=1)
    until = (next_first - timedelta(days=1)).isoformat() + _END_OF_DAY  # the month's last moment
    steps: list[_Step] = []
    end = _walk(conn, until, steps=steps)
    seen: dict[int, dict] = {}  # fund id -> what its steps add up to
    for step in steps:
        event = step.event
        fund = seen.setdefault(event.fund_id, {"start": 0, "added": 0, "spent": 0, "over": 0, "held": 0,
                                                     "active": False})
        if event.at < first.isoformat():
            fund["start"] = step.balance_after_cents
            continue
        if event.kind == TRANSACTION and step.archived:
            continue  # passed straight through to Available (#35)
        fund["active"] = fund["active"] or event.kind != TARGET
        if event.kind in (CONTRIBUTION, MONTHLY):
            fund["added"] += event.cents
        elif event.kind == WITHDRAWAL:
            fund["added"] -= event.cents
        elif event.kind == TARGET:  # a target below the balance sent the rest back to Available
            fund["added"] += step.balance_after_cents - step.balance_before_cents
        elif event.kind == TRANSACTION:
            fund["spent"] -= event.cents
        fund["over"] += step.below_zero_cents
        fund["held"] += step.past_target_cents
    shown = []
    for r in conn.execute("SELECT id, name FROM categories WHERE type = ? ORDER BY id", (FUND,)):
        fund = seen.get(r["id"])
        state = end[r["id"]]  # archived or not as of the month's end
        if fund is None or (state.archived and not fund["active"]):
            continue
        shown.append(FundMonth(r["id"], r["name"], state.archived, state.target_cents, fund["start"],
                               fund["added"], fund["spent"], state.balance_cents, fund["over"], fund["held"]))
    return shown


# ---- history ---------------------------------------------------------------------

HISTORY_MONTHS = 6  # History shows this month and the five before it


@dataclass(frozen=True)
class HistoryLine:
    """One line of a Fund's History."""
    day: str  # ISO date it counted in the Fund
    what: str
    cents: int | None  # what it did to the Fund (signed); None: nothing (a target change, a note)
    pending: bool = False  # a pending transaction
    note: bool = False  # a note about the line above it (how much of an overspend came out of Available)


def history(conn: sqlite3.Connection, fund_id: int, now: datetime) -> list[HistoryLine]:
    """A Fund's last HISTORY_MONTHS months (from the 1st), newest first: Fund contributions,
    Monthly fund contributions, Fund withdrawals, target changes and the transactions in it,
    each overspend followed by a note saying how much came out of Available. A charge from an
    earlier month that only has the Fund as its label (or waits for the owner's answer) is
    listed on the day it was put in, with no amount and a note saying so. Raises NotFound."""
    name = fund(conn, fund_id).name
    steps: list[_Step] = []
    _walk(conn, steps=steps)
    steps = [s for s in steps if s.event.fund_id == fund_id]
    month = now.year * 12 + now.month - 1 - (HISTORY_MONTHS - 1)
    since = f"{month // 12:04d}-{month % 12 + 1:02d}-01"
    created = steps[0].event.at if steps else ""
    first_target = next((s.event.seq for s in steps if s.event.kind == TARGET), None)
    transactions = {r["id"]: r for r in conn.execute(
        "SELECT t.id, t.pending, t.date, t.amount_cents, t.fund_answer, t.fund_assigned_at,"
        " COALESCE(d.name, t.merchant_name, t.name) AS shown FROM transactions t"
        " LEFT JOIN display_names d ON d.matching_key = t.matching_key WHERE t.category_id = ?", (fund_id,))}
    timed = []  # (when, line): a line and its notes share their time
    for tx in transactions.values():
        if tx["fund_answer"] == PAY:
            continue  # in the walk
        at = tx["fund_assigned_at"] or tx["date"] + _END_OF_DAY
        if at[:10] < since:
            continue
        cents = money.unsigned(-tx["amount_cents"])
        note = (f"Labelled only: {cents} stays {_month_name(tx['date'][:7])} spending, not paid from {name}"
                if tx["fund_answer"] == LABEL else f"Waiting for your answer: {cents} not paid from {name} yet")
        timed += [(at, HistoryLine(at[:10], tx["shown"], None, bool(tx["pending"]))),
                  (at, HistoryLine(at[:10], note, None, note=True))]
    for step in steps:
        event, day = step.event, step.event.at[:10]
        if day < since or (event.kind == TARGET and event.seq == first_target):
            continue
        moved = step.balance_after_cents - step.balance_before_cents
        lines = []  # this step's line and its notes
        if event.kind == TRANSACTION:
            tx = transactions[event.seq]
            lines.append(HistoryLine(day, tx["shown"], event.cents, bool(tx["pending"])))
            if step.archived:
                lines.append(HistoryLine(day, f"{name} was archived, so it went to Available instead",
                                         None, note=True))
        elif event.kind in (ARCHIVE, RESTORE):
            lines.append(HistoryLine(day, "Archived" if event.kind == ARCHIVE else "Restored at $0.00",
                                     moved or None))
        elif event.kind == TARGET:
            back = f": {money.unsigned(-moved)} went back to Available" if moved else ""
            lines.append(HistoryLine(day, f"Target changed to {money.unsigned(event.cents)}{back}", moved or None))
        elif event.kind == CONTRIBUTION and event.at == created:
            lines.append(HistoryLine(day, "Starting amount", moved))
        else:
            lines.append(HistoryLine(day, _HISTORY_WHAT.get(event.kind, event.kind.capitalize()), moved))
        if step.below_zero_cents:
            lines.append(HistoryLine(day, f"{name} only had {money.unsigned(step.balance_before_cents)}, so "
                                          f"{money.unsigned(step.below_zero_cents)} came out of Available", None, note=True))
        if step.past_target_cents:
            lines.append(HistoryLine(day, f"{name} was at its target, so {money.unsigned(step.past_target_cents)} "
                                          "stayed in Available", None, note=True))
        timed += [(event.at, line) for line in lines]
    # Newest first; a note stays under its line (sorting keeps a line's notes after it).
    grouped = []
    for _, line in sorted(timed, key=lambda pair: pair[0]):
        if line.note:
            grouped[-1].append(line)
        else:
            grouped.append([line])
    return [line for group in reversed(grouped) for line in group]


_HISTORY_WHAT = {CONTRIBUTION: "Contribution", MONTHLY: "Monthly contribution", WITHDRAWAL: "Withdrawal"}


# ---- commands --------------------------------------------------------------------

def create(conn: sqlite3.Connection, name: str, target: str, monthly: str = "", start: str = "",
           now: datetime | None = None) -> int:
    """New fund: `name`, `target`, `monthly` and `start` are what the owner typed
    ("1,000", "$12.50"; an empty `monthly` means none, an empty `start` means $0).
    The starting amount is a Fund contribution made at `now`. Returns the Fund's id.
    Raises FundError, and creates nothing, for a missing name or target, a name
    any category already has, an amount that is not one, or a starting amount
    above Available or above the target."""
    if not " ".join(name.split()):
        raise FundError("Enter a name for the fund.")
    target_cents = _amount(target, "Enter a target, like 1000.")
    if target_cents is None:
        raise FundError("Enter a target, like 1000.")
    monthly_cents = _amount(monthly, "Enter a monthly amount, like 100, or leave it empty.")
    start_cents = _amount(start, "Enter a starting amount, like 200, or leave it empty.")
    now = now or datetime.now()
    with db.transaction(conn):
        name = categorization.checked_name(conn, name)
        if start_cents:
            _check_available(conn, start_cents)
            if start_cents > target_cents:
                raise FundError("The starting amount is more than the target. Raise the target, or start with less.")
        fund_id = conn.execute(
            "INSERT INTO categories (name, type, fund_target_cents, fund_monthly_cents) VALUES (?, ?, ?, ?)",
            (name, FUND, target_cents, monthly_cents)).lastrowid
        _record(conn, fund_id, TARGET, target_cents, now)
        if start_cents:
            _record(conn, fund_id, CONTRIBUTION, start_cents, now)
        return fund_id


def contribute(conn: sqlite3.Connection, fund_id: int, amount: str, now: datetime,
               past_target: str | None = None) -> FundEntry:
    """A Fund contribution of `amount` (as typed) from Available. Raises FundError
    above Available. Past the Fund target it raises PastTarget, changing nothing,
    unless `past_target` already answers that question: FIT adds only what fits,
    RAISE raises the target (recorded at `now`) to take the whole amount."""
    cents = _amount(amount, "Enter an amount, like 50.")
    if cents is None:
        raise FundError("Enter an amount, like 50.")
    raised = None  # the new target, when the answer raised it
    with db.transaction(conn):
        target = fund(conn, fund_id)
        _check_available(conn, cents)
        if cents > target.room_cents:
            question = PastTarget(target, cents)
            if past_target == FIT and question.fit_cents:
                cents = question.fit_cents
            elif past_target == RAISE:
                raised = _set_fund_target(conn, fund_id, question.raised_target_cents, now)
            else:
                raise question
        entry_id = _record(conn, fund_id, CONTRIBUTION, cents, now)
    message = f"Contributed {money.unsigned(cents)} to {target.name}."
    if raised:
        message += f" Its target is now {money.unsigned(raised)}."
    return FundEntry(entry_id, message)


def withdraw(conn: sqlite3.Connection, fund_id: int, amount: str, now: datetime) -> FundEntry:
    """A Fund withdrawal of `amount` (as typed) back into Available. Raises FundError above the balance."""
    cents = _amount(amount, "Enter an amount, like 50.")
    if cents is None:
        raise FundError("Enter an amount, like 50.")
    with db.transaction(conn):
        source = fund(conn, fund_id)
        if cents > source.balance_cents:
            raise FundError(f"{source.name} only has {money.unsigned(source.balance_cents)}.")
        entry_id = _record(conn, fund_id, WITHDRAWAL, cents, now)
    return FundEntry(entry_id, f"Withdrew {money.unsigned(cents)} from {source.name} into Available.")


def change_settings(conn: sqlite3.Connection, fund_id: int, name: str, target: str, monthly: str,
                    now: datetime) -> str:
    """The Fund's Settings dialog: its name, Fund target and Monthly fund
    contribution, as typed (an empty `monthly` clears it). A target below the
    Current fund balance sends the difference back to Available from `now` on.
    Returns the toast's message. Raises FundError (or CategoryError for a name
    any other category has), changing nothing."""
    if not " ".join(name.split()):
        raise FundError("Enter a name for the fund.")
    target_cents = _amount(target, "Enter a target, like 1000.")
    if target_cents is None:
        raise FundError("Enter a target, like 1000.")
    monthly_cents = _amount(monthly, "Enter a monthly amount, like 100, or leave it empty.")
    with db.transaction(conn):
        before = fund(conn, fund_id)
        name = categorization.checked_name(conn, name, ignore_id=fund_id)
        conn.execute("UPDATE categories SET name = ?, fund_monthly_cents = ? WHERE id = ?",
                     (name, monthly_cents, fund_id))
        if target_cents != before.target_cents:
            _set_fund_target(conn, fund_id, target_cents, now)
    message = f"Saved {name}."
    back = _returned_by_target(before, target_cents)
    if back:
        message += f" {money.unsigned(back)} went back to Available."
    return message


def archive(conn: sqlite3.Connection, fund_id: int, now: datetime) -> str:
    """Archive a Fund (from its Settings): its whole balance goes back to
    Available with a Fund withdrawal, and from `now` on the Fund stays at $0 —
    anything still categorized into it later goes in or out of Available. It
    leaves the picker and the Funds list for the Archived section. Returns the
    toast's message. Raises NotFound for a Fund that is archived or missing."""
    with db.transaction(conn):
        done = fund(conn, fund_id)
        # The withdrawal is the balance at this moment in the history; transactions
        # dated later today (or after) come after the archive and pass through.
        held = _walk(conn, until=_iso(now))[fund_id].balance_cents
        if held > 0:
            _record(conn, fund_id, WITHDRAWAL, held, now)
        _record(conn, fund_id, ARCHIVE, 0, now)
        conn.execute("UPDATE categories SET archived = 1, archived_from = ? WHERE id = ?",
                     (f"{now:%Y-%m}", fund_id))
    return f"Archived {done.name}. {money.unsigned(done.balance_cents)} went back to Available."


def restore(conn: sqlite3.Connection, fund_id: int, now: datetime) -> str:
    """Bring an archived Fund back at $0, with its target and Monthly fund
    contribution as they were. Returns the toast's message. Raises NotFound
    for anything that is not an archived Fund."""
    with db.transaction(conn):
        found = conn.execute("SELECT name FROM categories WHERE id = ? AND type = ? AND archived = 1",
                             (fund_id, FUND)).fetchone()
        if found is None:
            raise NotFound(fund_id)
        _record(conn, fund_id, RESTORE, 0, now)
        conn.execute("UPDATE categories SET archived = 0, archived_from = NULL WHERE id = ?", (fund_id,))
    return f"Restored {found['name']} at $0.00. Contribute to put money back in."


def delete(conn: sqlite3.Connection, fund_id: int) -> str:
    """Delete a Fund (archived or not) that no transaction, saved categorization
    or recent change uses: its whole history goes, so any balance goes back to
    Available. Returns the toast's message. Raises FundError when something
    uses it (archive it instead), NotFound for anything that is not a Fund."""
    with db.transaction(conn):
        found = conn.execute("SELECT name FROM categories WHERE id = ? AND type = ?", (fund_id, FUND)).fetchone()
        if found is None:
            raise NotFound(fund_id)
        name = found["name"]
        if conn.execute("SELECT 1 FROM transactions WHERE category_id = ?", (fund_id,)).fetchone():
            raise FundError(f"{name} has transactions. Archive it instead.")
        if conn.execute("SELECT 1 FROM saved_categorizations WHERE category_id = ?", (fund_id,)).fetchone():
            raise FundError(f"A saved categorization uses {name}. Archive it instead.")
        if fund_id in categorization.categories_in_use(conn):
            raise FundError(f"Recent changes refers to {name}. Archive it instead.")
        held = _walk(conn)[fund_id].balance_cents
        conn.execute("DELETE FROM categories WHERE id = ?", (fund_id,))  # its ledger goes with it
    message = f"Deleted {name}."
    if held:
        message += f" {money.unsigned(held)} went back to Available."
    return message


def _returned_by_target(target_fund: Fund, target_cents: int | None) -> int:
    """What a Fund target of `target_cents` would send back to Available: the
    part of the Current fund balance above it ($0 when it is not lower)."""
    return 0 if target_cents is None else max(0, target_fund.balance_cents - target_cents)


def target_preview(conn: sqlite3.Connection, fund_id: int, target: str) -> int:
    """The Settings dialog's warning while the owner types a target: what saving
    it would send back to Available ($0 for a higher target or one not yet valid)."""
    try:
        cents = _amount(target, "")
    except FundError:
        return 0
    return _returned_by_target(fund(conn, fund_id), cents)


def undo(conn: sqlite3.Connection, entry_id: int) -> str:
    """Undo a Fund contribution or Fund withdrawal right after it (the toast's Undo):
    its entry leaves the history, so every balance is as if it never happened.
    Returns the toast's message. Raises NotFound for anything else; FundError when
    the Fund has a later ledger entry (Undo is only for the latest one: older history
    is never deleted), or when Available can no longer cover a withdrawal's money
    going back into the Fund."""
    with db.transaction(conn):
        entry = conn.execute("SELECT fund_id, kind, amount_cents, at FROM fund_entries WHERE id = ? AND kind IN (?, ?)",
                             (entry_id, CONTRIBUTION, WITHDRAWAL)).fetchone()
        if entry is None:
            raise NotFound(entry_id)
        if conn.execute("SELECT 1 FROM fund_entries WHERE fund_id = ? AND (at > ? OR (at = ? AND id > ?))",
                        (entry["fund_id"], entry["at"], entry["at"], entry_id)).fetchone():
            name = conn.execute("SELECT name FROM categories WHERE id = ?", (entry["fund_id"],)).fetchone()["name"]
            raise FundError(f"Too late to undo: {name} changed since.")
        if entry["kind"] == WITHDRAWAL:
            _check_available(conn, entry["amount_cents"])
        conn.execute("DELETE FROM fund_entries WHERE id = ?", (entry_id,))
        if entry["kind"] == CONTRIBUTION:
            _undo_raised_target(conn, entry["fund_id"], entry["at"])
    return "Contribution undone" if entry["kind"] == CONTRIBUTION else "Withdrawal undone"


# ---- previews for popups ------------------------------------------------------------
#
# Before a category change on transactions (single or "Also apply to N"), the
# categorization and change-history modules ask `preview` what it would do to
# every Fund it touches: would one go below $0 (the overspend popup, #27) or
# past its target (the over-target popup, #29), and by how much. They stay the
# owners of category changes; this module only answers and records what the
# owner confirmed.

@dataclass(frozen=True)
class FundEffect:
    """What a proposed category change would do to one Fund."""
    fund_id: int
    name: str
    balance_before_cents: int  # the Current fund balance now
    balance_after_cents: int  # ... after the change
    moved_cents: int  # the moved transactions' net amount into this Fund (negative: charges into it,
    #                   or refunds out of it)
    transactions: int  # how many of the moved transactions end up in this Fund
    below_zero_cents: int  # more money the Fund can't cover, so it comes out of Available instead
    past_target_cents: int  # more money that would take the Fund past its target with no answer (#29)
    # For the over-target question (#29), when past_target_cents > 0:
    target_cents: int = 0  # the Fund target now
    raised_target_cents: int = 0  # the target "Raise the target" ends at
    raised_balance_cents: int = 0  # the balance with the target raised: "This would make it $X"
    # (event key, cents past the target) for each overflowing event an answer covers:
    fit_events: tuple[tuple[str, int], ...] = ()  # "keep it at the target"
    raise_events: tuple[tuple[str, int], ...] = ()  # "raise the target"

    def __str__(self) -> str:
        return (f"{self.name} has {money.unsigned(self.balance_before_cents)} and its target is "
                f"{money.unsigned(self.target_cents)}. This would make it "
                f"{money.unsigned(self.raised_balance_cents)}.")


@dataclass(frozen=True)
class Preview:
    """What a proposed category change would do to the Funds and to Available."""
    effects: list[FundEffect]  # every Fund whose history the change touches, in creation order
    # The popup's "Available goes from ... to ...": Available as if the moved transactions had never
    # happened, and Available with them in their new categories (the change's whole effect on it).
    available_before_cents: int | None  # None until a Checking balance has been read
    available_after_cents: int | None
    # [(plaid_id, fund_id, cents)]: each transaction that would push its Fund below $0, and by how much
    overflows: list[tuple[str, int, int]]

    @property
    def overspent(self) -> list[FundEffect]:
        """Funds the change would take below $0 (the overspend popup)."""
        return [e for e in self.effects if e.below_zero_cents > 0]

    @property
    def past_target(self) -> list[FundEffect]:
        """Funds the change would take past their target (the over-target popup, #29)."""
        return [e for e in self.effects if e.past_target_cents > 0]


class Overspend(Exception):
    """A category change would take a Fund below $0: the owner is asked first
    (the overspend popup) and nothing changes until they say OK."""

    def __init__(self, preview: Preview):
        super().__init__("; ".join(f"{e.name} only has {money.unsigned(e.balance_before_cents)}"
                                   for e in preview.overspent))
        self.preview = preview


def preview(conn: sqlite3.Connection, moves: Mapping[str, int | None], now: datetime,
            fund_answers: Mapping[str, str | None] | None = None) -> Preview:
    """What giving each transaction in `moves` ({plaid_id: category id, or None
    for no category or one that is not a Fund}) its new category `now` would do
    to every Fund it touches and to Available, with the owner's answers in
    `fund_answers` ({plaid_id: PAY, LABEL or None} for charges from an earlier
    month; any other moved into a Fund draws from it). Changes nothing."""
    moved_at, fund_answers = _iso(now), fund_answers or {}
    before = _walk(conn)
    after = _walk(conn, moves=moves, moved_at=moved_at, fund_answers=fund_answers)
    changed = list(dict.fromkeys([*moves, *fund_answers]))
    fund_ids = categorization.fund_ids(conn)
    old = {r["plaid_id"]: (r["id"], _counted_in(r, fund_ids, {}, {}), r["amount_cents"],
                           _counted_in(r, fund_ids, moves, fund_answers)) for r in conn.execute(
        f"SELECT id, plaid_id, category_id, amount_cents, fund_answer FROM transactions"
        f" WHERE plaid_id IN ({','.join('?' * len(changed))})", changed)}
    moved, counts = {}, {}
    for plaid_id, (_, was, cents, now_in) in old.items():
        if was == now_in:
            continue
        moved[was] = moved.get(was, 0) - cents
        moved[now_in] = moved.get(now_in, 0) + cents
        counts[now_in] = counts.get(now_in, 0) + 1
    rows = conn.execute("SELECT id, name FROM categories WHERE type = ? ORDER BY id", (FUND,)).fetchall()
    effects = [FundEffect(r["id"], r["name"], before[r["id"]].balance_cents, after[r["id"]].balance_cents,
                          moved.get(r["id"], 0), counts.get(r["id"], 0),
                          max(0, after[r["id"]].below_zero_cents - before[r["id"]].below_zero_cents),
                          _new_past_target(before[r["id"]], after[r["id"]]))
               for r in rows if r["id"] in moved or before[r["id"]] != after[r["id"]]]
    effects = [_with_raise(conn, moves, moved_at, fund_answers, effect, before[effect.fund_id],
                           after[effect.fund_id])
               if effect.past_target_cents else effect for effect in effects]
    plaid_ids = {row_id: plaid_id for plaid_id, (row_id, _, _, _) in old.items()}
    overflows = [(plaid_ids[row_id], fund_id, cents) for fund_id, state in after.items()
                 for row_id, cents in state.overflows.items()
                 if row_id in plaid_ids and cents > before[fund_id].overflows.get(row_id, 0)]
    split = checking.balances(conn, 0)
    if split is None:
        return Preview(effects, None, None, overflows)
    without = _walk(conn, moves={plaid_id: None for plaid_id in changed})  # in no Fund...
    never_happened = split.checking_cents - sum(cents for _, _, cents, _ in old.values())  # ... nor in Checking
    return Preview(effects, never_happened - sum(s.balance_cents for s in without.values()),
                   split.checking_cents - sum(s.balance_cents for s in after.values()), overflows)


def _new_past_target(before: _State, after: _State) -> int:
    """How much more goes past the target with no answer: per event, only what the change adds."""
    return sum(cents - before.past_target.get(key, 0) for key, cents in after.past_target.items()
               if cents > before.past_target.get(key, 0))


_ALL = 1 << 62  # an answer that covers any amount (while previewing "raise the target")


def _with_raise(conn: sqlite3.Connection, moves: Mapping[str, int | None], moved_at: str,
                fund_answers: Mapping[str, str | None], effect: FundEffect, before: _State, after: _State
                ) -> FundEffect:
    """`effect` with what the over-target question needs: the overflowing events
    each answer would cover, and where "Raise the target" would leave the Fund."""
    fit_events, raise_events, raised = _answer_events(conn, effect.fund_id, after, before.past_target, moves,
                                                      moved_at, fund_answers)
    return replace(effect, target_cents=before.target_cents, raised_target_cents=raised.target_cents,
                   raised_balance_cents=raised.balance_cents, fit_events=fit_events, raise_events=raise_events)


def _answer_events(conn: sqlite3.Connection, fund_id: int, after: _State, before: Mapping[str, int],
                   moves: Mapping[str, int | None] | None = None, moved_at: str = "",
                   fund_answers: Mapping[str, str | None] | None = None
                   ) -> tuple[tuple[tuple[str, int], ...], tuple[tuple[str, int], ...], _State]:
    """For the events that take a Fund past its target with no answer in `after`
    (beyond what `before` already had unanswered): the (event key, cents) rows
    "keep it at the target" and "raise the target" would record, and the Fund's
    state with the target raised. Raising is replayed one round at a time, as a
    raised target can let a later event go past it too."""
    new = tuple(k for k, cents in after.past_target.items() if cents > before.get(k, 0))
    answers = _answers(conn)
    raised, raise_events = after, ()
    while True:
        more = tuple(k for k, cents in raised.past_target.items()
                     if cents > before.get(k, 0) and k not in raise_events)
        if not more:
            break
        raise_events += more
        raised = _walk(conn, moves=moves, moved_at=moved_at, fund_answers=fund_answers,
                       answers=answers | {(fund_id, k): (RAISE, _ALL) for k in raise_events})[fund_id]
    return (tuple((k, after.over_target[k]) for k in new),
            tuple((k, raised.over_target[k]) for k in raise_events), raised)


class ChangePastTarget(Exception):
    """A category change would take one or more Funds past their target: the
    owner is asked first ("Keep it at the target" or "Raise the target"), and
    nothing changes until they answer."""

    def __init__(self, effects: list[FundEffect]):
        super().__init__(" ".join(str(e) for e in effects))
        self.effects = effects  # only the Funds that would go past their target

    @property
    def kept_out_cents(self) -> int:
        """What "keep it at the target" leaves in Available, all Funds together."""
        return sum(e.past_target_cents for e in self.effects)


def check_past_target(proposed: Preview, answer: str | None) -> list[FundEffect]:
    """The Funds a previewed change takes past their target. Raises
    ChangePastTarget for them unless `answer` (FIT or RAISE) already answers."""
    past = proposed.past_target
    if past and answer not in (FIT, RAISE):
        raise ChangePastTarget(past)
    return past


def answer_past_target(conn: sqlite3.Connection, effects: list[FundEffect], answer: str | None,
                       now: datetime) -> None:
    """Record the owner's answer for each Fund a change takes past its target
    (from `check_past_target`). Runs inside the caller's database transaction,
    together with the change itself."""
    for e in effects:
        _record_answers(conn, e.fund_id, e.raise_events if answer == RAISE else e.fit_events, answer, now)


def _record_answers(conn: sqlite3.Connection, fund_id: int, events: tuple[tuple[str, int], ...], answer: str,
                    now: datetime) -> None:
    """Record `answer` (FIT or RAISE) for each (event key, cents past the target) of a Fund."""
    conn.executemany("INSERT INTO fund_answers (fund_id, event, answer, cents, answered_at) VALUES (?, ?, ?, ?, ?)"
                     " ON CONFLICT (fund_id, event) DO UPDATE SET answer = excluded.answer,"
                     " cents = excluded.cents, answered_at = excluded.answered_at",
                     [(fund_id, event, answer, cents, _iso(now)) for event, cents in events])


# A charge from an earlier month put in a Fund (the popup before the change, and
# the "earlier" notice after a sync put one there): the owner chooses whether it
# draws from the Fund's money now (PAY) or is just labelled (LABEL). Paying shows
# what the Fund can't cover inside the question, so it replaces the overspend popup.

@dataclass(frozen=True)
class EarlierCharge:
    """One charge from an earlier month in the question's list."""
    plaid_id: str
    day: str  # ISO date
    name: str  # as the Transactions list shows it
    cents: int  # signed, as the bank has it (negative: a charge)


@dataclass(frozen=True)
class EarlierQuestion:
    """"Pay from this month's <Fund> money" or "Just label it", for the charges
    from earlier months a change (or a sync) puts in one Fund."""
    fund_name: str
    balance_cents: int  # the Current fund balance now
    charges: tuple[EarlierCharge, ...]  # oldest first
    this_month: str  # the current month's name, like "December"
    usual: int  # how many of the same change are from this month: they draw from the Fund as usual
    usual_from_available_cents: int  # what of those the Fund can't cover (comes out of Available)
    pay_from_fund_cents: int  # what paying takes from the Fund for the earlier charges ...
    pay_from_available_cents: int  # ... and what it can't cover, out of Available
    key: str = ""  # the notice it answers ("" for the popup before a change)

    @property
    def total_cents(self) -> int:
        """The earlier charges together, as money out (negative: more refunded)."""
        return -sum(c.cents for c in self.charges)

    @property
    def months(self) -> str:
        """The earlier charges' months: "October", "October and November"."""
        return _months_of([c.day for c in self.charges])


def _months_of(days: list[str]) -> str:
    """The months of ISO `days`, in order, as words: "October", "October and November"."""
    names = list(dict.fromkeys(_month_name(day[:7]) for day in days))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class EarlierMonth(Exception):
    """A category change would put charges from earlier months in a Fund: the
    owner is asked first, and nothing changes until they answer."""

    def __init__(self, question: EarlierQuestion):
        super().__init__(f"{len(question.charges)} charge(s) from {question.months} going into {question.fund_name}")
        self.question = question


def earlier_month_question(conn: sqlite3.Connection, moves: Mapping[str, int | None], earlier: list[str],
                           now: datetime, fund_id: int | None = None) -> EarlierQuestion:
    """The question for the charges `earlier` (plaid ids: from earlier months,
    see categorization.fund_answer_needed) that the change `moves` (as in
    `preview`) puts in one Fund, `fund_id` (default: where `moves` puts them).
    Its numbers are what paying would take from the Fund and from Available,
    beyond what the change's charges from this month take as usual."""
    fund_id = fund_id if fund_id is not None else moves[earlier[0]]
    label = preview(conn, moves, now, {plaid_id: LABEL for plaid_id in earlier})
    pay = preview(conn, moves, now, {plaid_id: PAY for plaid_id in earlier})
    as_labelled = next((e for e in label.effects if e.fund_id == fund_id), None)
    as_paid = next((e for e in pay.effects if e.fund_id == fund_id), None)
    usual_short = as_labelled.below_zero_cents if as_labelled else 0
    pay_short = (as_paid.below_zero_cents if as_paid else 0) - usual_short
    charges = tuple(EarlierCharge(r["plaid_id"], r["date"], r["shown"], r["amount_cents"]) for r in conn.execute(
        f"SELECT t.plaid_id, t.date, t.amount_cents, COALESCE(d.name, t.merchant_name, t.name) AS shown"
        f" FROM transactions t LEFT JOIN display_names d ON d.matching_key = t.matching_key"
        f" WHERE t.plaid_id IN ({','.join('?' * len(earlier))}) ORDER BY t.date, t.id", earlier))
    total = -sum(c.cents for c in charges)
    name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
    return EarlierQuestion(name, _walk(conn)[fund_id].balance_cents, charges, f"{now:%B}",
                           as_labelled.transactions if as_labelled else 0, usual_short,
                           max(0, total - pay_short), pay_short)


def transaction_posted(conn: sqlite3.Connection, pending_id: str, posted_id: str) -> None:
    """For sync: a pending transaction posted as a new row. Over-target answers
    given for the pending one now hold for the posted one."""
    ids = {r["plaid_id"]: r["id"] for r in conn.execute(
        "SELECT id, plaid_id FROM transactions WHERE plaid_id IN (?, ?)", (pending_id, posted_id))}
    if pending_id in ids and posted_id in ids:
        conn.execute("UPDATE OR IGNORE fund_answers SET event = ? WHERE event = ?",
                     (f"t{ids[posted_id]}", f"t{ids[pending_id]}"))


def confirm_overspends(conn: sqlite3.Connection, confirmed: Preview, now: datetime) -> None:
    """The owner said OK in the overspend popup: remember each overspend they
    confirmed (transaction, Fund, how much), so the "overspent without you"
    notice (#28) leaves those out. Runs inside the caller's database transaction,
    together with the change itself."""
    conn.executemany("INSERT INTO overspend_confirmations (plaid_id, fund_id, cents, at) VALUES (?, ?, ?, ?)",
                     [(plaid_id, fund_id, cents, _iso(now))
                      for plaid_id, fund_id, cents in confirmed.overflows])


@dataclass(frozen=True)
class _Overspend:
    """A transaction the walk found taking its Fund below $0 (for the "overspent without you" notice)."""
    plaid_id: str
    fund_id: int
    cents: int  # how much of it came out of Available
    confirmed_cents: int  # the most the owner confirmed (popup) or acknowledged (banner) for it (0: never)

    @property
    def confirmed(self) -> bool:
        return self.confirmed_cents >= self.cents


def _overspends(conn: sqlite3.Connection) -> list[_Overspend]:
    """Every overspend in the history now, each with what the owner confirmed
    for it. A confirmation made while the transaction was pending still counts
    after it posts. The "overspent without you" notice comes from the unconfirmed ones."""
    found = []
    for fund_id, state in _walk(conn).items():
        for row_id, cents in state.overflows.items():
            tx = conn.execute("SELECT plaid_id, pending_plaid_id FROM transactions WHERE id = ?",
                              (row_id,)).fetchone()
            confirmed = conn.execute(
                "SELECT COALESCE(MAX(cents), 0) FROM overspend_confirmations"
                " WHERE fund_id = ? AND plaid_id IN (?, ?)",
                (fund_id, tx["plaid_id"], tx["pending_plaid_id"] or tx["plaid_id"])).fetchone()[0]
            found.append(_Overspend(tx["plaid_id"], fund_id, cents, confirmed))
    return found


# ---- notices ------------------------------------------------------------------------
#
# Anything that needs the owner's decision while they weren't there shows as a
# banner under the navbar on every page (the base template), until answered.
# Notices are derived on each request from what the app already knows; only the
# owner's answers are stored. Each kind of notice is a `_NoticeKind` in
# `_NOTICE_KINDS` (banner order): `find` derives its open notices, `answer`
# records the owner's answer (inside a database transaction) and returns the
# toast's message. A notice's `key` names exactly what the owner saw (here: the
# Fund and the amount), so an answer to a notice that changed meanwhile is
# refused rather than applied to something the owner never saw.


@dataclass(frozen=True)
class NoticeAnswer:
    """One button on a banner."""
    value: str  # what the button posts as `answer`
    label: str
    style: str  # Bootstrap button classes, like "btn-warning"
    # A button that opens a dialog instead of answering: the dialog's HTML comes
    # from this URL (into the base page's #dialog), and the dialog's form
    # posts the real answer (one of Notice.dialog_answers) to POST /notices.
    dialog_url: str | None = None


@dataclass(frozen=True)
class Notice:
    """One open notice, shown as a banner."""
    kind: str  # a key of _NOTICE_KINDS
    key: str  # which one, and exactly what it says (see above)
    tone: str  # the banner's Bootstrap colour: "warning", "danger", "info"
    icon: str  # a Bootstrap icon, like "bi-exclamation-triangle"
    title: str  # the bold first sentence
    detail: str
    answers: tuple[NoticeAnswer, ...]
    dialog_answers: tuple[str, ...] = ()  # answers posted by a dialog (see NoticeAnswer.dialog_url)

    @property
    def id(self) -> str:
        return f"{self.kind}-{self.key}"


class NoticeChanged(FundError):
    """The owner answered a notice that has changed or gone since they saw it."""


@dataclass(frozen=True)
class _NoticeKind:
    find: Callable[[sqlite3.Connection], list[Notice]]
    answer: Callable[..., str]  # (conn, notice, answer, now), plus `fields` when takes_fields
    takes_fields: bool = False  # a dialog posts more than the answer: the rest of its form goes to `answer`
    moves_money: frozenset[str] = frozenset()  # answers that move money: the page reloads for its numbers


def notices(conn: sqlite3.Connection) -> list[Notice]:
    """Every open notice, in banner order."""
    return [notice for kind in _NOTICE_KINDS.values() for notice in kind.find(conn)]


def answer_moves_money(kind: str, answer: str) -> bool:
    """Whether that answer moves money (so every number on the page changes), not just the banners."""
    found = _NOTICE_KINDS.get(kind)
    return bool(found) and answer in found.moves_money


def answer_notice(conn: sqlite3.Connection, kind: str, key: str, answer: str, now: datetime,
                  fields: Mapping[str, str] | None = None) -> str:
    """The owner clicked `answer` on the banner (`kind`, `key`), or in its dialog
    (whose other form fields are `fields`). Returns the toast's message. Raises
    NoticeChanged, changing nothing, when that notice is no longer open as the
    owner saw it, or does not offer that answer; a kind's own FundError (a
    dialog's refused input) changes nothing either."""
    with db.transaction(conn):
        found = _NOTICE_KINDS.get(kind)
        notice = next((n for n in found.find(conn) if n.key == key), None) if found else None
        offered = {a.value for a in notice.answers if not a.dialog_url} | set(notice.dialog_answers) if notice else set()
        if answer not in offered:
            raise NoticeChanged("That notice changed since you saw it. Here it is as it is now.")
        if found.takes_fields:
            return found.answer(conn, notice, answer, now, fields or {})
        return found.answer(conn, notice, answer, now)


# "Overspent without you": a transaction took a Fund below $0, and the owner
# didn't confirm it in the overspend popup (a saved categorization during sync,
# the bank changing an amount, an Undo). One banner per Fund, for the money
# that came out of Available beyond what the owner confirmed. Acknowledging it
# records a confirmation for each such overspend, exactly as the popup does.
OVERSPENT = "overspent"
ACKNOWLEDGE = "acknowledge"


def _overspent_notices(conn: sqlite3.Connection) -> list[Notice]:
    extra = {}
    for overspend in _overspends(conn):
        if not overspend.confirmed:
            extra[overspend.fund_id] = extra.get(overspend.fund_id, 0) + overspend.cents - overspend.confirmed_cents
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM categories WHERE type = ?", (FUND,))}
    return [Notice(OVERSPENT, f"{fund_id}-{cents}", "warning", "bi-exclamation-triangle",
                   f"{names[fund_id]} was overspent by {money.unsigned(cents)}.",
                   f"A charge put into {names[fund_id]} while you weren't here was more than it had, "
                   f"so {money.unsigned(cents)} came out of Available.",
                   (NoticeAnswer(ACKNOWLEDGE, "OK, got it", "btn-warning"),))
            for fund_id, cents in sorted(extra.items())]


def _acknowledge_overspent(conn: sqlite3.Connection, notice: Notice, answer: str, now: datetime) -> str:
    fund_id, cents = (int(part) for part in notice.key.split("-"))
    conn.executemany("INSERT INTO overspend_confirmations (plaid_id, fund_id, cents, at) VALUES (?, ?, ?, ?)",
                     [(o.plaid_id, fund_id, o.cents, _iso(now))
                      for o in _overspends(conn) if o.fund_id == fund_id and not o.confirmed])
    name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
    return f"Noted: {money.unsigned(cents)} came out of Available for {name}."


# "Short on the 1st" (#33): this month's Monthly fund contributions didn't go
# through because Available couldn't cover them all (a "waiting" monthly run).
# One banner per waiting month, saying what the record says (what was due and
# Available on the 1st), so its key is the month. Decide opens a dialog: skip
# the month, or set each Fund's amount (see `short_split`).
SHORT = "short"
DECIDE = "decide"  # the banner's button: opens the dialog
SKIP = "skip"  # the dialog's answers
SPLIT = "split"


@dataclass(frozen=True)
class SplitLine:
    """One Fund in the short-on-the-1st dialog."""
    fund: Fund
    usual_cents: int  # its Monthly fund contribution
    prefill_cents: int  # what the 1st would have set aside: the monthly amount, up to the target
    typed: str | None = None  # what the owner typed (a refused split shown again)


@dataclass(frozen=True)
class ShortSplit:
    """The short-on-the-1st dialog for one waiting month."""
    month: str  # "YYYY-MM", the notice's key
    month_name: str
    available_cents: int  # Available now: the split can't be more
    lines: tuple[SplitLine, ...]


def _month_name(month: str) -> str:
    return date.fromisoformat(f"{month}-01").strftime("%B")


def _short_notices(conn: sqlite3.Connection) -> list[Notice]:
    return [Notice(SHORT, r["month"], "warning", "bi-calendar-x",
                   f"{_month_name(r['month'])}'s monthly fund contributions didn't go through.",
                   f"{money.unsigned(r['due_cents'])} was due but only {money.unsigned(r['available_cents'])}"
                   " is Available, so nothing was set aside.",
                   (NoticeAnswer(DECIDE, "Decide", "btn-warning", dialog_url=f"/notices/short/{r['month']}"),),
                   dialog_answers=(SKIP, SPLIT))
            for r in conn.execute("SELECT month, due_cents, available_cents FROM monthly_runs"
                                  " WHERE status = ? ORDER BY month", (RUN_WAITING,))]


def short_split(conn: sqlite3.Connection, month: str, typed: Mapping[str, str] | None = None) -> ShortSplit:
    """The Decide dialog for a waiting `month`: each Fund that was due on its 1st
    and still has room, prefilled with its usual amount (up to its target).
    Raises NoticeChanged when that month isn't waiting for a decision."""
    if not any(n.key == month for n in _short_notices(conn)):
        raise NoticeChanged("That month was already decided.")
    by_id = {f.id: f for f in funds(conn)}
    lines = tuple(SplitLine(by_id[fund_id], by_id[fund_id].monthly_cents, cents,
                            None if typed is None else typed.get(f"amount-{fund_id}", ""))
                  for fund_id, cents in _monthly_due(conn, f"{month}-01T00:00:00").items())
    return ShortSplit(month, _month_name(month), available(conn) or 0, lines)


def _answer_short(conn: sqlite3.Connection, notice: Notice, answer: str, now: datetime,
                  fields: Mapping[str, str]) -> str:
    month, name = notice.key, _month_name(notice.key)
    if answer == SKIP:
        conn.execute("UPDATE monthly_runs SET status = ? WHERE month = ?", (RUN_SKIPPED, month))
        return f"Skipped {name}'s fund contributions."
    split = short_split(conn, month)
    amounts = {}
    for line in split.lines:
        cents = _amount(fields.get(f"amount-{line.fund.id}", ""),
                        f"Enter an amount for {line.fund.name}, like 50.00, or leave it empty.") or 0
        if cents > line.fund.room_cents:
            raise FundError(f"{line.fund.name} has room for only {money.unsigned(line.fund.room_cents)}"
                            " before its target.")
        amounts[line.fund.id] = cents
    total = sum(amounts.values())
    free = available(conn)
    if free is None or total > free:
        raise FundError(f"That's {money.unsigned(total)}, but only {money.unsigned(max(free or 0, 0))}"
                        " is Available: lower some amounts.")
    for fund_id, cents in amounts.items():
        if cents:
            _record(conn, fund_id, MONTHLY, cents, now)
    conn.execute("UPDATE monthly_runs SET status = ? WHERE month = ?", (RUN_DONE, month))
    if not total:
        return f"Nothing set aside for {name}."
    return f"Set aside {money.unsigned(total)} in funds for {name}."


# "Over a target without you" (#30): something the owner wasn't there for (a
# saved categorization during sync, the bank removing a charge, an Undo) took
# a Fund past its target. The walk held it at the target and left the rest in
# Available, with no recorded answer (`_State.past_target`). One banner per
# Fund, for all its unanswered money; its key is the Fund, the amount and the
# target, so the "Raise target to $Y" it shows is exactly what gets recorded.
# The answers are the over-target question's (fund_answers rows, as #29's popup).
OVER_TARGET = "target"
KEEP = "keep"  # "Keep it in Available": recorded as FIT


def _target_notices(conn: sqlite3.Connection) -> list[Notice]:
    walked = _walk(conn)
    found = []
    for r in conn.execute("SELECT id, name FROM categories WHERE type = ? AND archived = 0 ORDER BY id", (FUND,)):
        state = walked[r["id"]]
        if not state.past_target_cents:
            continue
        name, cents, target = r["name"], state.past_target_cents, state.target_cents
        raised = _answer_events(conn, r["id"], state, {})[2].target_cents
        title = f"{name} went {money.unsigned(cents)} past its {money.unsigned(target)} target while you weren't here."
        [event_key] = state.past_target if len(state.past_target) == 1 else [None]
        refund = _refund_cents(conn, event_key)
        if refund == cents:
            title = (f"A {money.unsigned(cents)} refund went into {name}, which was already at its "
                     f"{money.unsigned(target)} target.")
        found.append(Notice(OVER_TARGET, f"{r['id']}-{cents}-{target}", "info", "bi-arrow-up-circle", title,
                            f"{name} is kept at {money.unsigned(target)} and the {money.unsigned(cents)} "
                            "is in Available until you choose.",
                            (NoticeAnswer(KEEP, "Keep it in Available", "btn-outline-dark"),
                             NoticeAnswer(RAISE, f"Raise target to {money.unsigned(raised)}", "btn-dark"))))
    return found


def _refund_cents(conn: sqlite3.Connection, event_key: str | None) -> int | None:
    """The amount of the refund an event key names (None: not a refund)."""
    if not event_key or not event_key.startswith("t"):
        return None
    row = conn.execute("SELECT amount_cents FROM transactions WHERE id = ?", (int(event_key[1:]),)).fetchone()
    return row["amount_cents"] if row and row["amount_cents"] > 0 else None


def _answer_target(conn: sqlite3.Connection, notice: Notice, answer: str, now: datetime) -> str:
    fund_id = int(notice.key.split("-")[0])
    state = _walk(conn)[fund_id]
    fit_events, raise_events, raised = _answer_events(conn, fund_id, state, {})
    name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
    if answer == RAISE:
        _record_answers(conn, fund_id, raise_events, RAISE, now)
        return f"{name}’s target is now {money.unsigned(raised.target_cents)}."
    _record_answers(conn, fund_id, fit_events, FIT, now)
    return (f"Kept {name} at {money.unsigned(state.target_cents)}; the {money.unsigned(state.past_target_cents)}"
            " stays in Available.")


# "Available is negative": Available is below $0 (money set aside in funds was
# spent). "Cover from a fund" opens the cover dialog (`cover`); "Leave it"
# hides the banner for this dip: a negative_available_left row, deleted by
# `watch_available` as soon as Available is seen at or above $0, so a later
# dip shows the banner again. The app never changes a Fund on its own.
NEGATIVE = "negative"
COVER = "cover"
LEAVE = "leave"


def watch_available(conn: sqlite3.Connection) -> None:
    """Forget a "Leave it" once Available is at or above $0. Called wherever Available
    is looked at: before the banners are shown (each page) and by the daily jobs'
    every-minute check, so a dip between visits still counts. `notices` itself only reads."""
    free = available(conn)
    # Write only when there is something to forget: this runs on every page and every minute.
    if free is not None and free >= 0 and conn.execute("SELECT 1 FROM negative_available_left").fetchone():
        with db.transaction(conn):
            conn.execute("DELETE FROM negative_available_left")


def _negative_notices(conn: sqlite3.Connection) -> list[Notice]:
    free = available(conn)
    if free is None or free >= 0 or conn.execute("SELECT 1 FROM negative_available_left").fetchone():
        return []
    return [Notice(NEGATIVE, str(free), "danger", "bi-exclamation-octagon", f"Available is {money.unsigned(free)}.",
                   f"You have spent {money.unsigned(-free)} that was set aside in funds.",
                   (NoticeAnswer(COVER, "Cover from a fund", "btn-danger", dialog_url="/funds/cover"),
                    NoticeAnswer(LEAVE, "Leave it", "btn-outline-danger")))]


def _leave_negative(conn: sqlite3.Connection, notice: Notice, answer: str, now: datetime) -> str:
    _leave_dip(conn, int(notice.key), now)
    return f"Left Available at {money.unsigned(int(notice.key))}."


def _leave_dip(conn: sqlite3.Connection, available_cents: int, now: datetime) -> None:
    conn.execute("INSERT OR REPLACE INTO negative_available_left (id, available_cents, at) VALUES (1, ?, ?)",
                 (available_cents, _iso(now)))


@dataclass(frozen=True)
class Cover:
    """The cover dialog: Available now and each Fund that has money to withdraw."""
    available_cents: int
    funds: list[Fund]


def cover_choices(conn: sqlite3.Connection) -> Cover:
    """What the cover dialog offers. Raises FundError before a Checking balance is known."""
    free = available(conn)
    if free is None:
        raise FundError("Available isn't known yet: refresh to read your Checking balance first.")
    return Cover(free, [f for f in funds(conn) if f.balance_cents > 0])


def cover_preview(conn: sqlite3.Connection, amounts: Mapping[int, str]) -> int:
    """Available after withdrawing `amounts` (Fund id -> as typed); amounts not yet valid count as $0."""
    total = 0
    for text in amounts.values():
        try:
            total += _amount(text, "") or 0
        except FundError:
            pass
    return (available(conn) or 0) + total


def cover(conn: sqlite3.Connection, amounts: Mapping[int, str], now: datetime) -> str:
    """"Cover from a fund": a Fund withdrawal from each Fund given an amount
    (Fund id -> as typed; empty means none), all or nothing. If Available is
    still below $0 afterwards, the owner has dealt with this dip: its banner
    stays hidden as with "Leave it". Returns the toast's message. Raises FundError."""
    with db.transaction(conn):
        wanted = {fund_id: _amount(text, "Enter an amount, like 50.") for fund_id, text in amounts.items()}
        wanted = {fund_id: cents for fund_id, cents in wanted.items() if cents}
        if not wanted:
            raise FundError("Enter how much to take from at least one fund.")
        for fund_id, cents in wanted.items():
            source = fund(conn, fund_id)
            if cents > source.balance_cents:
                raise FundError(f"{source.name} only has {money.unsigned(source.balance_cents)}.")
        for fund_id, cents in wanted.items():
            _record(conn, fund_id, WITHDRAWAL, cents, now)
        free = available(conn)
        if free is not None and free < 0:
            _leave_dip(conn, free, now)
    return f"Withdrew {money.unsigned(sum(wanted.values()))} into Available."


# "Earlier-month charges in a Fund" : a sync put charges from an earlier month in
# a Fund (a saved categorization; a Nov 30 charge synced Dec 1). They have the
# Fund as their category but don't draw from it until the owner answers the
# question a change asks (`EarlierQuestion`), in a dialog: pay from the Fund, or
# just label them. One banner per Fund; its key is the Fund and the transactions.
EARLIER = "earlier"


def _unanswered(conn: sqlite3.Connection) -> dict[int, list[sqlite3.Row]]:
    """{fund id: its transactions waiting for the owner's answer, oldest first} (Funds not archived)."""
    found: dict[int, list[sqlite3.Row]] = {}
    for r in conn.execute("SELECT t.id, t.plaid_id, t.date, t.category_id FROM transactions t"
                          " JOIN categories c ON c.id = t.category_id"
                          " WHERE c.type = ? AND c.archived = 0 AND t.fund_answer IS NULL ORDER BY t.date, t.id",
                          (FUND,)):
        found.setdefault(r["category_id"], []).append(r)
    return found


def _earlier_notices(conn: sqlite3.Connection) -> list[Notice]:
    found = []
    for fund_id, rows in sorted(_unanswered(conn).items()):
        name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
        key = f"{fund_id}-" + ".".join(str(r["id"]) for r in rows)
        months = _months_of([r["date"] for r in rows])
        if len(rows) == 1:
            title = f"A {months} charge was put in {name} while you weren’t here."
            detail = f"It is labelled {name} but doesn’t come out of it until you choose."
        else:
            title = f"{len(rows)} charges from {months} were put in {name} while you weren’t here."
            detail = f"They are labelled {name} but don’t come out of it until you choose."
        found.append(Notice(EARLIER, key, "info", "bi-question-circle", title, detail,
                            (NoticeAnswer(DECIDE, "Decide", "btn-info", dialog_url=f"/notices/{EARLIER}/{key}"),),
                            dialog_answers=(PAY, LABEL)))
    return found


def _earlier_notice_charges(key: str, conn: sqlite3.Connection) -> tuple[int, list[str]]:
    """The Fund and plaid ids an open "earlier" notice's `key` names. Raises NoticeChanged once it isn't open."""
    if not any(n.key == key for n in _earlier_notices(conn)):
        raise NoticeChanged("Those charges were already answered for.")
    fund_id, ids = key.split("-", 1)
    row_ids = [int(i) for i in ids.split(".")]
    rows = {r["id"]: r["plaid_id"] for r in conn.execute(
        f"SELECT id, plaid_id FROM transactions WHERE id IN ({','.join('?' * len(row_ids))})", row_ids)}
    return int(fund_id), [rows[i] for i in row_ids]


def earlier_notice_question(conn: sqlite3.Connection, key: str, now: datetime) -> EarlierQuestion:
    """The "earlier" notice's dialog: the question for the charges it names. Raises NoticeChanged."""
    fund_id, plaid_ids = _earlier_notice_charges(key, conn)
    return replace(earlier_month_question(conn, {}, plaid_ids, now, fund_id), key=key)


def _answer_earlier(conn: sqlite3.Connection, notice: Notice, answer: str, now: datetime) -> str:
    fund_id, plaid_ids = _earlier_notice_charges(notice.key, conn)
    proposed = preview(conn, {}, now, {plaid_id: answer for plaid_id in plaid_ids})
    categorization.set_categories(conn, [(plaid_id, fund_id) for plaid_id in plaid_ids], now, fund_answer=answer)
    name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
    them = "it" if len(plaid_ids) == 1 else f"the {len(plaid_ids)} charges"
    if answer == PAY:
        confirm_overspends(conn, proposed, now)  # the dialog showed what comes out of Available
        return f"Paid {them} from {name}."
    return f"Labelled {them} {name}. {name} and Available don’t change."


# Banner order (the mockup's): short on the 1st, Available negative, over a
# target, overspent; then charges from earlier months waiting for an answer.
_NOTICE_KINDS: dict[str, _NoticeKind] = {
    SHORT: _NoticeKind(_short_notices, _answer_short, takes_fields=True),
    NEGATIVE: _NoticeKind(_negative_notices, _leave_negative),
    OVER_TARGET: _NoticeKind(_target_notices, _answer_target, moves_money=frozenset({RAISE})),
    OVERSPENT: _NoticeKind(_overspent_notices, _acknowledge_overspent),
    EARLIER: _NoticeKind(_earlier_notices, _answer_earlier, moves_money=frozenset({PAY})),
}


# ---- monthly fund contributions ----------------------------------------------------
#
# The daily jobs call `run_monthly` after the sync. A monthly_runs row per month
# (status done / waiting / skipped) makes it run exactly once per month, as soon
# as the app is up on or after the 1st, surviving restarts. It never retries a
# month on its own: a "waiting" month stays waiting until the owner decides (#33).

RUN_DONE = "done"  # set aside (or nothing was due)
RUN_WAITING = "waiting"  # short on the 1st: nothing set aside, waiting for the owner's decision (#33)
RUN_SKIPPED = "skipped"  # the owner skipped the month (#33)


def run_monthly(conn: sqlite3.Connection, now: datetime) -> None:
    """Set aside this month's Monthly fund contributions, unless this month was already handled.

    Each Fund created before the 1st gets min(monthly amount, room to its target).
    When Available cannot cover the total, nothing is set aside and the month is
    recorded as waiting for a decision. Until a Checking balance has been read,
    nothing happens (the month is handled once one is known)."""
    month = f"{now:%Y-%m}"
    with db.transaction(conn):
        if conn.execute("SELECT 1 FROM monthly_runs WHERE month = ?", (month,)).fetchone():
            return
        free = available(conn)
        if free is None:
            return
        due = _monthly_due(conn, f"{month}-01T00:00:00")
        total = sum(due.values())
        status = RUN_DONE if total <= free else RUN_WAITING
        conn.execute("INSERT INTO monthly_runs (month, status, ran_at, due_cents, available_cents)"
                     " VALUES (?, ?, ?, ?, ?)",
                     (month, status, _iso(now), total, free))
        if status == RUN_DONE:
            for fund_id, cents in due.items():
                _record(conn, fund_id, MONTHLY, cents, now)


def _monthly_due(conn: sqlite3.Connection, month_start: str) -> dict[int, int]:
    """{fund_id: cents} each Fund's Monthly fund contribution, capped at its room to the
    target, for Funds created before `month_start` (a Fund created mid-month waits for
    the next 1st). Funds with nothing due are left out."""
    created_before = {r["fund_id"] for r in conn.execute(
        "SELECT fund_id FROM fund_entries GROUP BY fund_id HAVING MIN(at) < ?", (month_start,))}
    due = {f.id: min(f.monthly_cents, f.room_cents)
           for f in funds(conn) if f.monthly_cents and f.id in created_before}
    return {fund_id: cents for fund_id, cents in due.items() if cents > 0}


# ---- the walk --------------------------------------------------------------------
#
# Every balance comes from replaying history, so recategorizing, sync changes,
# removals and Undo all re-derive with no extra code paths.
#
#   _history  gathers every event of every Fund, in time order (`at`, then `seq`).
#             Now: ledger entries. #26 adds the transactions in a Fund (pending
#             ones too), as events of kind "transaction" with signed cents:
#             those that draw from it (`_counted_in`: not a charge from an
#             earlier month that is only labelled, or waits for an answer).
#   _walk     starts each Fund at $0 under its first target and applies each
#             event with the step for its kind (`_STEPS`), giving a `_State`
#             per Fund. `until` stops it at a moment (a month's end, #36).
#   steps     are where the rules live: a "target" event sets the target in
#             effect from then on (one below the balance trims the balance to
#             it: the rest goes back to Available, #25); contributions add,
#             withdrawals take away.
#             A transaction step stops the balance at $0 and counts the rest
#             in `_State.below_zero_cents` / `overflows`, against Available
#             (#27). `moves` replays it with proposed categories (`preview`).
#             After every step but a target one, `_keep_in_bounds` (#29) holds
#             the Fund at its target: the rest stays in Available unless a
#             recorded answer (fund_answers) raises the target; an overflow
#             with no answer is `_State.past_target` (#30's banners). It also
#             stops an entry (a withdrawal replayed after a change) at $0. #35
#             An "archive" entry sets `_State.archived`: the Fund is $0 and every
#             step passes straight through to Available until a "restore" (#35);
#             `_keep_in_bounds` is skipped while archived.
#
# The commands check their rules against the walk's result *before* recording
# an entry, so entries the owner makes never need clamping; only events the
# owner does not control (transactions) are clamped by the steps.

@dataclass(frozen=True)
class _Event:
    """One thing in a Fund's history, as the walk sees it."""
    at: str  # ISO time it happened
    seq: int  # order among events at the same time
    fund_id: int
    kind: str  # a key of _STEPS
    cents: int  # an entry's amount (always positive; the kind gives its direction);
    #             a transaction's amount is signed (negative = money out of the Fund)

    @property
    def key(self) -> str:
        """Names the event for an over-target answer (fund_answers.event): 't<transaction id>' or 'e<entry id>'."""
        return f"{'t' if self.kind == TRANSACTION else 'e'}{self.seq}"


@dataclass
class _State:
    """One Fund partway through the walk."""
    target_cents: int  # the Fund target in effect at this point
    balance_cents: int = 0
    # Money the Fund could not cover: transactions past $0 came out of Available instead (#27).
    below_zero_cents: int = 0
    # Money that would have gone past the target with no answer from the owner (#29;
    # held in Available, #30's banners), and the same per event key.
    past_target_cents: int = 0
    past_target: dict[str, int] = field(default_factory=dict)
    # {event key: cents} everything an event took past the target, answered or not.
    over_target: dict[str, int] = field(default_factory=dict)
    # Money kept in Available because the Fund was at its target (no answer, or "keep it at the target").
    kept_out_cents: int = 0
    # {transaction row id: cents of it that came out of Available} for each transaction that overspent the Fund.
    overflows: dict[int, int] = field(default_factory=dict)
    # Archived at this point: the Fund stays at $0 and transactions pass through to Available (#35).
    archived: bool = False


@dataclass(frozen=True)
class _Step:
    """What one event did to its Fund during the walk."""
    event: _Event
    balance_before_cents: int
    balance_after_cents: int
    below_zero_cents: int  # how much of it came out of Available because the Fund hit $0
    past_target_cents: int  # how much of it stayed in Available because the Fund hit its target (#29)
    archived: bool = False  # the Fund was archived: it passed straight through to Available (#35)


def _history(conn: sqlite3.Connection, until: str | None = None,
             moves: Mapping[str, int | None] | None = None, moved_at: str = "",
             fund_answers: Mapping[str, str | None] | None = None) -> list[_Event]:
    """Every Fund's history in the order it happened, up to `until` (ISO time, inclusive).

    It is ordered by when things happened to the Fund. Ledger entries carry
    the moment they were made. A transaction (posted or pending; a pending one
    the bank drops is deleted by sync, so it stops counting) counts at the end
    of its date, or when the app first saw it if that is earlier (so an entry
    the owner makes after a charge appeared comes after it, #29), but never
    before it was put in that Fund (fund_assigned_at: a charge put in a Fund
    after a contribution comes out of that contribution, however old its date),
    nor before the Fund existed. At the same moment, ledger entries come before
    transactions. A transaction that does not draw from its Fund (an earlier
    month's charge the owner just labelled, or has not answered for yet: see
    `_counted_in`) is not part of the Fund's history at all.

    `moves` ({plaid_id: category id or None}) replays history as if those
    transactions had those categories instead, any moved into a Fund put there
    at `moved_at` (ISO time), and `fund_answers` ({plaid_id: PAY, LABEL or None})
    as if they had those answers: what a proposed change would do (`preview`)."""
    moves, fund_answers = moves or {}, fund_answers or {}
    entries = [_Event(r["at"], r["id"], r["fund_id"], r["kind"], r["amount_cents"]) for r in conn.execute(
        "SELECT id, fund_id, kind, amount_cents, at FROM fund_entries")]
    created = {}
    for entry in entries:
        created[entry.fund_id] = min(created.get(entry.fund_id, entry.at), entry.at)
    fund_ids = categorization.fund_ids(conn)
    spent = []
    for r in conn.execute("SELECT id, plaid_id, category_id, amount_cents, date, seen_at, fund_assigned_at,"
                          " fund_answer FROM transactions"):
        category_id = _counted_in(r, fund_ids, moves, fund_answers)
        if category_id is not None:
            end_of_day = r["date"] + _END_OF_DAY
            at = min(end_of_day, r["seen_at"] or end_of_day)
            put_in = r["fund_assigned_at"] if category_id == r["category_id"] else moved_at
            spent.append(_Event(max(at, put_in or "", created.get(category_id, "")), r["id"],
                                category_id, TRANSACTION, r["amount_cents"]))
    return sorted((e for e in entries + spent if until is None or e.at <= until),
                  key=lambda e: (e.at, e.kind == TRANSACTION, e.seq))


def _counted_in(tx: sqlite3.Row, fund_ids: set[int], moves: Mapping[str, int | None],
                fund_answers: Mapping[str, str | None]) -> int | None:
    """The Fund whose history `tx` is part of (None: none), with `moves` and
    `fund_answers` as in `_history`: its Fund, when it draws from it (answer PAY).
    A transaction moved into a Fund with no answer given draws (a charge from the
    current month: see categorization.set_categories); one staying in its category
    keeps its recorded answer."""
    plaid_id = tx["plaid_id"]
    category_id = moves.get(plaid_id, tx["category_id"])
    if category_id not in fund_ids:
        return None
    if plaid_id in fund_answers:
        answer = fund_answers[plaid_id]
    else:
        answer = tx["fund_answer"] if category_id == tx["category_id"] else PAY
    return category_id if answer == PAY else None


def _walk(conn: sqlite3.Connection, until: str | None = None,
          moves: Mapping[str, int | None] | None = None, steps: list["_Step"] | None = None,
          answers: dict[tuple[int, str], tuple[str, int]] | None = None, moved_at: str = "",
          fund_answers: Mapping[str, str | None] | None = None) -> dict[int, _State]:
    """Every Fund's state (archived ones too) after its history up to `until` (None: everything so far),
    with `moves`, `moved_at` and `fund_answers` as in `_history`. Given a `steps` list, appends what each event did to its Fund, in
    walk order (for History, #34, and the Budget page's per-month activity, #36). `answers`
    replays it with other over-target answers than the recorded ones (`_answers`; for `preview`)."""
    if answers is None:
        answers = _answers(conn)
    states = {r["id"]: _State(r["fund_target_cents"])
              for r in conn.execute("SELECT id, fund_target_cents FROM categories WHERE type = ?", (FUND,))}
    for event in _history(conn, until, moves, moved_at, fund_answers):
        state = states[event.fund_id]
        before = _Step(event, state.balance_cents, state.balance_cents, state.below_zero_cents, state.kept_out_cents,
                       state.archived)
        _STEPS[event.kind](state, event)
        if event.kind != TARGET and not state.archived:  # archived: passed through (#35)
            _keep_in_bounds(state, event, answers.get((event.fund_id, event.key)))
        if steps is not None:
            steps.append(replace(before, balance_after_cents=state.balance_cents,
                                 below_zero_cents=state.below_zero_cents - before.below_zero_cents,
                                 past_target_cents=state.kept_out_cents - before.past_target_cents))
    return states


def _keep_in_bounds(state: _State, event: _Event, answer: tuple[str, int] | None) -> None:
    """A Fund never goes past its target without the owner's answer: `answer` is
    (FIT or RAISE, the cents past the target it was given for). "Raise the
    target" raises it by up to those cents; "keep it at the target" (and no
    answer) leaves the rest in Available. Anything past the target beyond an
    answer's cents has no answer. (A transaction already stopped at $0 in its
    step; an entry replayed after a change is stopped here.)"""
    if state.balance_cents < 0:
        state.below_zero_cents -= state.balance_cents
        state.balance_cents = 0
    elif state.balance_cents > state.target_cents:
        excess = state.balance_cents - state.target_cents
        state.over_target[event.key] = state.over_target.get(event.key, 0) + excess
        kind, covered = answer or (None, 0)
        covered = min(covered, excess)
        if kind == RAISE:
            state.target_cents += covered
        else:
            state.kept_out_cents += covered
        if excess > covered:
            state.past_target[event.key] = state.past_target.get(event.key, 0) + excess - covered
            state.past_target_cents += excess - covered
            state.kept_out_cents += excess - covered
        state.balance_cents = state.target_cents


def _answers(conn: sqlite3.Connection) -> dict[tuple[int, str], tuple[str, int]]:
    """The recorded over-target answers: {(fund id, event key): (FIT or RAISE, cents)}."""
    return {(r["fund_id"], r["event"]): (r["answer"], r["cents"])
            for r in conn.execute("SELECT fund_id, event, answer, cents FROM fund_answers")}


def _set_target(state: _State, event: _Event) -> None:
    """The target from here on. A target below the balance sends the rest back to Available."""
    state.target_cents = event.cents
    state.balance_cents = min(state.balance_cents, event.cents)


def _put_in(state: _State, event: _Event) -> None:
    state.balance_cents += event.cents


def _take_out(state: _State, event: _Event) -> None:
    state.balance_cents -= event.cents


def _transaction(state: _State, event: _Event) -> None:
    """A charge lowers the Fund, a refund raises it. The Fund never goes below
    $0: the part of a charge it can't cover comes out of Available (#27).
    (`_keep_in_bounds` then holds it at its target, #29.) In an archived Fund
    it passes straight through to Available: the Fund stays at $0 (#35)."""
    if state.archived:
        return
    state.balance_cents += event.cents
    if state.balance_cents < 0:
        overflow = -state.balance_cents
        state.balance_cents = 0
        state.below_zero_cents += overflow
        state.overflows[event.seq] = overflow


def _archive(state: _State, event: _Event) -> None:
    """Archived: the Fund is at $0 from here on (its balance was withdrawn just
    before; anything that changed since in its history went to Available)."""
    state.archived = True
    state.balance_cents = 0


def _restore(state: _State, event: _Event) -> None:
    """Restored: the Fund counts again, from $0."""
    state.archived = False
    state.balance_cents = 0


_STEPS = {TARGET: _set_target, CONTRIBUTION: _put_in, MONTHLY: _put_in, WITHDRAWAL: _take_out,
          TRANSACTION: _transaction, ARCHIVE: _archive, RESTORE: _restore}


# ---- helpers ---------------------------------------------------------------------

def _record(conn: sqlite3.Connection, fund_id: int, kind: str, cents: int, now: datetime) -> int:
    """Add an entry to the fund ledger. Returns its id."""
    return conn.execute("INSERT INTO fund_entries (fund_id, kind, amount_cents, at) VALUES (?, ?, ?, ?)",
                        (fund_id, kind, cents, _iso(now))).lastrowid


def _iso(now: datetime) -> str:
    """A moment as the Funds tables store it (to the microsecond)."""
    return now.isoformat(timespec="microseconds")


def _set_fund_target(conn: sqlite3.Connection, fund_id: int, target_cents: int, now: datetime) -> int:
    """The Fund target from `now` on: a target entry in the history (so the walk
    uses the target in effect at each moment) and the Fund's setting. Returns it."""
    _record(conn, fund_id, TARGET, target_cents, now)
    conn.execute("UPDATE categories SET fund_target_cents = ? WHERE id = ?", (target_cents, fund_id))
    return target_cents


def _undo_raised_target(conn: sqlite3.Connection, fund_id: int, at: str) -> None:
    """A contribution made with "Raise the target" is being undone: the target
    raised with it (recorded at the same moment) goes too, and the one before
    it is in effect again. A Fund's first target (recorded at creation) stays."""
    raised = conn.execute("SELECT id FROM fund_entries WHERE fund_id = ? AND kind = ? AND at = ?"
                          " AND id > (SELECT MIN(id) FROM fund_entries WHERE fund_id = ? AND kind = ?)",
                          (fund_id, TARGET, at, fund_id, TARGET)).fetchone()
    if raised is None:
        return
    conn.execute("DELETE FROM fund_entries WHERE id = ?", (raised["id"],))
    conn.execute("UPDATE categories SET fund_target_cents = (SELECT amount_cents FROM fund_entries"
                 " WHERE fund_id = ? AND kind = ? ORDER BY at DESC, id DESC LIMIT 1) WHERE id = ?",
                 (fund_id, TARGET, fund_id))


def _check_available(conn: sqlite3.Connection, cents: int) -> None:
    """Refuse to set aside `cents` when Available cannot cover it."""
    free = available(conn)
    if free is None:
        raise FundError("Available isn't known yet: refresh to read your Checking balance first.")
    if cents > free:
        raise FundError(f"Only {money.unsigned(max(free, 0))} is available.")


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
