"""Funds: set-aside parts of the real Checking balance (see GLOSSARY.md and
docs/adr/0001-funds-are-part-of-the-checking-balance.md).

A Fund is a category of the third kind (categorization.FUND). It has a Fund
target and an optional Monthly fund contribution, kept on its category row; it
never belongs to a category group and never has a Category budget.

This module owns every Fund rule. Routes and templates only call it and show
what it returns; they never decide anything about a Fund themselves.

Its interface, as the spec grows it:
- reading: `funds` (each Fund with its Current fund balance), `fund`,
  `in_funds`, `available`, `balances`; later per-month activity and the open
  notices;
- previews for popups: `preview` (what a category change would do to each
  Fund: below $0, past its target), `check_past_target`, `answer_past_target`;
- commands: `create`, `contribute`, `withdraw`, `undo`; later change settings,
  archive, restore, delete and answer a notice. Each validates what the owner
  typed and raises FundError, whose message is shown to the owner.

The Current fund balance is never stored. It is derived by `_walk`, which
replays every Fund's history in time order: the fund ledger (the fund_entries
table) and, from ticket #26, the transactions in the Fund. See "The walk" below.
"""
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

from financeer import categorization, checking, db, money
from financeer.categorization import FUND, CategoryError, NotFound

# Ledger entry kinds (fund_entries.kind).
CONTRIBUTION = "contribution"  # a Fund contribution by hand, the starting amount too
MONTHLY = "monthly"  # a Monthly fund contribution (#32)
WITHDRAWAL = "withdrawal"  # a Fund withdrawal
TARGET = "target"  # the Fund target from this moment on (amount_cents is the target)
# Not a ledger kind: a transaction categorized into the Fund, as the walk sees it.
TRANSACTION = "transaction"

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
class Moved:
    """A Fund contribution or Fund withdrawal that was made: what the toast says, and what its Undo undoes."""
    entry_id: int
    message: str


# ---- reading -------------------------------------------------------------------

def funds(conn: sqlite3.Connection) -> list[Fund]:
    """Funds that are not archived, in the order they were created."""
    walked = _walk(conn)
    rows = conn.execute(
        "SELECT id, name, fund_monthly_cents FROM categories"
        " WHERE type = ? AND archived = 0 ORDER BY id", (FUND,)).fetchall()
    return [Fund(r["id"], r["name"], walked[r["id"]].target_cents, r["fund_monthly_cents"],
                 walked[r["id"]].balance_cents) for r in rows]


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
               past_target: str | None = None) -> Moved:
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
    return Moved(entry_id, message)


def withdraw(conn: sqlite3.Connection, fund_id: int, amount: str, now: datetime) -> Moved:
    """A Fund withdrawal of `amount` (as typed) back into Available. Raises FundError above the balance."""
    cents = _amount(amount, "Enter an amount, like 50.")
    if cents is None:
        raise FundError("Enter an amount, like 50.")
    with db.transaction(conn):
        source = fund(conn, fund_id)
        if cents > source.balance_cents:
            raise FundError(f"{source.name} only has {money.unsigned(source.balance_cents)}.")
        entry_id = _record(conn, fund_id, WITHDRAWAL, cents, now)
    return Moved(entry_id, f"Withdrew {money.unsigned(cents)} from {source.name} into Available.")


def undo(conn: sqlite3.Connection, entry_id: int) -> str:
    """Undo a Fund contribution or Fund withdrawal (the toast's Undo): its entry
    leaves the history, so every balance is as if it never happened. Returns the
    toast's message. Raises NotFound for anything else, and FundError when
    Available can no longer cover a withdrawal's money going back into the Fund."""
    with db.transaction(conn):
        entry = conn.execute("SELECT fund_id, kind, amount_cents, at FROM fund_entries WHERE id = ? AND kind IN (?, ?)",
                             (entry_id, CONTRIBUTION, WITHDRAWAL)).fetchone()
        if entry is None:
            raise NotFound(entry_id)
        if entry["kind"] == WITHDRAWAL:
            _check_available(conn, entry["amount_cents"])
        conn.execute("DELETE FROM fund_entries WHERE id = ?", (entry_id,))
        if entry["kind"] == CONTRIBUTION:
            _undo_raised_target(conn, entry["fund_id"], entry["at"])
    return "Contribution undone" if entry["kind"] == CONTRIBUTION else "Withdrawal undone"


# ---- previews for popups ----------------------------------------------------------
#
# Before a category change (one transaction, or "Also apply to N"), the
# categorization and change-history modules ask `preview` what it would do to
# every Fund it touches: take one below $0 (the overspend popup, #27) or past
# its target (the over-target question, #29). A change that goes past a target
# raises ChangePastTarget until the owner answers; the answer is recorded with
# `answer_past_target` in the same database transaction as the change.

@dataclass(frozen=True)
class Effect:
    """What a proposed category change would do to one Fund."""
    fund_id: int
    name: str
    balance_cents: int  # the Current fund balance now
    target_cents: int  # the Fund target now
    below_zero_cents: int  # how much more would come out of Available because the Fund stops at $0
    past_target_cents: int  # how much would go past the target (kept in Available unless raised)
    raised_target_cents: int  # the target "Raise the target" would end at
    raised_balance_cents: int  # the balance with the target raised: "This would make it $X"
    # (event key, cents past the target) for each overflowing event an answer covers:
    fit_events: tuple[tuple[str, int], ...] = ()  # "keep it at the target"
    raise_events: tuple[tuple[str, int], ...] = ()  # "raise the target"

    def __str__(self) -> str:
        return (f"{self.name} has {money.unsigned(self.balance_cents)} and its target is "
                f"{money.unsigned(self.target_cents)}. This would make it {money.unsigned(self.raised_balance_cents)}.")


class ChangePastTarget(Exception):
    """A category change would take one or more Funds past their target: the
    owner is asked first ("Keep it at the target" or "Raise the target")."""

    def __init__(self, effects: list[Effect]):
        super().__init__(" ".join(str(e) for e in effects))
        self.effects = effects  # only the Funds that would go past their target

    @property
    def kept_out_cents(self) -> int:
        """What "keep it at the target" leaves in Available, all Funds together."""
        return sum(e.past_target_cents for e in self.effects)


_ALL = 1 << 62  # an answer that covers any amount (while previewing "raise the target")


def preview(conn: sqlite3.Connection, moves: dict[str, int | None]) -> list[Effect]:
    """What moving transactions to other categories ({plaid_id: category id, or
    None for no category}) would do to each Fund it touches: an Effect for each
    Fund that would go below $0 or past its target (only what this change adds:
    an earlier overflow is not counted again). Changes nothing."""
    ids = {r["id"]: (r["category_id"], moves[r["plaid_id"]]) for r in conn.execute(
        f"SELECT id, plaid_id, category_id FROM transactions WHERE plaid_id IN ({','.join('?' * len(moves))})",
        tuple(moves))}
    by_id = {tx_id: new for tx_id, (_, new) in ids.items()}
    touched = {c for pair in ids.values() for c in pair if c is not None}
    answers = _answers(conn)
    before = _walk(conn, answers=answers)
    after = _walk(conn, moves=by_id, answers=answers)
    effects = []
    for fund_id in sorted(touched & set(before)):
        was, will = before[fund_id], after[fund_id]
        new_overflows = tuple(k for k, cents in will.past_target.items() if cents > was.past_target.get(k, 0))
        below = max(0, will.below_zero_cents - was.below_zero_cents)
        if not new_overflows and not below:
            continue
        # "Raise the target": answer each new overflow with a raise, until none is left
        # (a raised target can let a later event go past it too).
        raised, raise_events = will, ()
        while True:
            more = tuple(k for k, cents in raised.past_target.items()
                         if cents > was.past_target.get(k, 0) and k not in raise_events)
            if not more:
                break
            raise_events += more
            raised = _walk(conn, moves=by_id,
                           answers=answers | {(fund_id, k): (RAISE, _ALL) for k in raise_events})[fund_id]
        name = conn.execute("SELECT name FROM categories WHERE id = ?", (fund_id,)).fetchone()["name"]
        effects.append(Effect(
            fund_id, name, was.balance_cents, was.target_cents, below,
            sum(will.past_target[k] - was.past_target.get(k, 0) for k in new_overflows),
            raised.target_cents, raised.balance_cents,
            tuple((k, will.overflow[k]) for k in new_overflows),
            tuple((k, raised.overflow[k]) for k in raise_events)))
    return effects


def check_past_target(effects: list[Effect], answer: str | None) -> list[Effect]:
    """The Effects that go past a target. Raises ChangePastTarget for them unless
    `answer` (FIT or RAISE) already answers the question."""
    past = [e for e in effects if e.past_target_cents]
    if past and answer not in (FIT, RAISE):
        raise ChangePastTarget(past)
    return past


def answer_past_target(conn: sqlite3.Connection, effects: list[Effect], answer: str, now: datetime) -> None:
    """Record the owner's answer for each Fund a change takes past its target.
    Call it in the database transaction that makes the change."""
    rows = [(e.fund_id, event, answer, cents, now.isoformat(timespec="microseconds"))
            for e in effects for event, cents in (e.raise_events if answer == RAISE else e.fit_events)]
    conn.executemany("INSERT INTO fund_answers (fund_id, event, answer, cents, answered_at) VALUES (?, ?, ?, ?, ?)"
                     " ON CONFLICT (fund_id, event) DO UPDATE SET answer = excluded.answer,"
                     " cents = excluded.cents, answered_at = excluded.answered_at", rows)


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
                     (month, status, now.isoformat(timespec="microseconds"), total, free))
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
#             ones too), as events of kind "transaction" with signed cents.
#   _walk     starts each Fund at $0 under its first target and applies each
#             event with the step for its kind (`_STEPS`), giving a `_State`
#             per Fund. `until` stops it at a moment (a month's end, #36).
#   steps     are where the rules live: a "target" event sets the target in
#             effect from then on; contributions add, withdrawals take away.
#             After every step but a target one, `_keep_in_bounds` (#29) holds
#             the Fund between $0 and its target: below $0 the rest comes out
#             of Available (`_State.below_zero`, for #27/#28); past the target
#             the rest stays in Available unless a recorded answer (the
#             fund_answers table) raises the target; past it with no answer
#             is `_State.past_target` (#30's banners). #35 adds an archive
#             event after which every step passes through ($0).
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
        """Names the event for an answer (fund_answers.event): 't<transaction id>' or 'e<entry id>'."""
        return f"{'t' if self.kind == TRANSACTION else 'e'}{self.seq}"


@dataclass
class _State:
    """One Fund partway through the walk."""
    target_cents: int  # the Fund target in effect at this point
    balance_cents: int = 0
    # {event key: cents} what an event would have taken below $0, taken from Available instead.
    below_zero: dict[str, int] = field(default_factory=dict)
    # {event key: cents} what an event would have put past the target with no
    # recorded answer: held in Available (#30 shows a banner for each).
    past_target: dict[str, int] = field(default_factory=dict)
    # {event key: cents} everything an event put past the target, answered or not.
    overflow: dict[str, int] = field(default_factory=dict)

    @property
    def below_zero_cents(self) -> int:
        return sum(self.below_zero.values())

    @property
    def past_target_cents(self) -> int:
        return sum(self.past_target.values())


def _history(conn: sqlite3.Connection, until: str | None = None,
             moves: dict[int, int | None] | None = None) -> list[_Event]:
    """Every Fund's history in the order it happened, up to `until` (ISO time, inclusive).

    Ledger entries carry the moment they were made. Transactions (posted and
    pending; a pending one the bank drops is deleted by sync, so it stops
    counting) have a date and the moment the app first saw them: one counts at
    the end of its date, or when first seen if that is earlier (so an entry the
    owner makes after a charge appeared comes after it), and never before the
    Fund existed (one dated earlier counts just after the Fund's creation). At
    the same moment, ledger entries come before transactions.

    `moves` ({transaction id: category id or None}) replays history as if those
    transactions were in those categories instead (for `preview`)."""
    moves = moves or {}
    entries = [_Event(r["at"], r["id"], r["fund_id"], r["kind"], r["amount_cents"]) for r in conn.execute(
        "SELECT id, fund_id, kind, amount_cents, at FROM fund_entries")]
    created = {}
    for entry in entries:
        created[entry.fund_id] = min(created.get(entry.fund_id, entry.at), entry.at)
    fund_ids = {r["id"] for r in conn.execute("SELECT id FROM categories WHERE type = ?", (FUND,))}
    rows = conn.execute(
        "SELECT t.id, t.category_id, t.amount_cents, t.date, t.seen_at FROM transactions t"
        " LEFT JOIN categories c ON c.id = t.category_id"
        f" WHERE c.type = ? OR t.id IN ({','.join('?' * len(moves))})", (FUND, *moves)).fetchall()
    spent = []
    for r in rows:
        category_id = moves.get(r["id"], r["category_id"])
        if category_id in fund_ids:
            end_of_day = r["date"] + "T23:59:59.999999"
            at = min(end_of_day, r["seen_at"] or end_of_day)
            spent.append(_Event(max(at, created.get(category_id, "")), r["id"],
                                category_id, TRANSACTION, r["amount_cents"]))
    return sorted((e for e in entries + spent if until is None or e.at <= until),
                  key=lambda e: (e.at, e.kind == TRANSACTION, e.seq))


def _walk(conn: sqlite3.Connection, until: str | None = None, moves: dict[int, int | None] | None = None,
          answers: dict[tuple[int, str], tuple[str, int]] | None = None) -> dict[int, _State]:
    """Every Fund's state (archived ones too) after its history up to `until` (None: everything so far).

    `moves` replays it as if some transactions were in other categories, and
    `answers` ({(fund id, event key): (FIT or RAISE, cents)}) with other over-target
    answers than the recorded ones (both for `preview`)."""
    if answers is None:
        answers = _answers(conn)
    states = {r["id"]: _State(r["fund_target_cents"])
              for r in conn.execute("SELECT id, fund_target_cents FROM categories WHERE type = ?", (FUND,))}
    for event in _history(conn, until, moves):
        state = states[event.fund_id]
        _STEPS[event.kind](state, event)
        if event.kind != TARGET:
            _keep_in_bounds(state, event, answers.get((event.fund_id, event.key)))
    return states


def _keep_in_bounds(state: _State, event: _Event, answer: tuple[str, int] | None) -> None:
    """A Fund never goes below $0: the rest comes out of Available. It never goes
    past its target without the owner's answer: `answer` is (FIT or RAISE, the
    cents past the target it was given for). "Raise the target" raises it by up
    to those cents; "keep it at the target" (and no answer) leaves the rest in
    Available. Anything past the target beyond an answer's cents has no answer."""
    if state.balance_cents < 0:
        state.below_zero[event.key] = state.below_zero.get(event.key, 0) - state.balance_cents
        state.balance_cents = 0
    elif state.balance_cents > state.target_cents:
        excess = state.balance_cents - state.target_cents
        state.overflow[event.key] = state.overflow.get(event.key, 0) + excess
        kind, covered = answer or (None, 0)
        covered = min(covered, excess)
        if kind == RAISE:
            state.target_cents += covered
        if excess > covered:
            state.past_target[event.key] = state.past_target.get(event.key, 0) + excess - covered
        state.balance_cents = state.target_cents


def _answers(conn: sqlite3.Connection) -> dict[tuple[int, str], tuple[str, int]]:
    """The recorded over-target answers: {(fund id, event key): (FIT or RAISE, cents)}."""
    return {(r["fund_id"], r["event"]): (r["answer"], r["cents"])
            for r in conn.execute("SELECT fund_id, event, answer, cents FROM fund_answers")}


def transaction_posted(conn: sqlite3.Connection, pending_id: str, posted_id: str) -> None:
    """For sync: a pending transaction posted as a new row. Over-target answers
    given for the pending one now hold for the posted one."""
    ids = {r["plaid_id"]: r["id"] for r in conn.execute(
        "SELECT id, plaid_id FROM transactions WHERE plaid_id IN (?, ?)", (pending_id, posted_id))}
    if pending_id in ids and posted_id in ids:
        conn.execute("UPDATE OR IGNORE fund_answers SET event = ? WHERE event = ?",
                     (f"t{ids[posted_id]}", f"t{ids[pending_id]}"))


def _set_target(state: _State, event: _Event) -> None:
    state.target_cents = event.cents


def _put_in(state: _State, event: _Event) -> None:
    state.balance_cents += event.cents


def _take_out(state: _State, event: _Event) -> None:
    state.balance_cents -= event.cents


def _transaction(state: _State, event: _Event) -> None:
    """A charge lowers the Fund, a refund raises it (`_keep_in_bounds` then applies $0 and the target)."""
    state.balance_cents += event.cents


_STEPS = {TARGET: _set_target, CONTRIBUTION: _put_in, MONTHLY: _put_in, WITHDRAWAL: _take_out,
          TRANSACTION: _transaction}


# ---- helpers ---------------------------------------------------------------------

def _record(conn: sqlite3.Connection, fund_id: int, kind: str, cents: int, now: datetime) -> int:
    """Add an entry to the fund ledger. Returns its id."""
    return conn.execute("INSERT INTO fund_entries (fund_id, kind, amount_cents, at) VALUES (?, ?, ?, ?)",
                        (fund_id, kind, cents, now.isoformat(timespec="microseconds"))).lastrowid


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
