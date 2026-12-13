"""Categorization: categories, category groups and each transaction's category and note.

Every category is an Income category, a Spending category or a Fund. Only
Spending categories belong to a Category group (optional). Funds have their
own rules and page (financeer/funds.py); the Categories page and its
functions here leave them out.

A transaction's category comes from one of these, highest precedence first:
1. the owner set it on that transaction ("set individually"); never overwritten;
2. a saved categorization for its matching key;
3. nothing: Plaid's suggestion is only offered, and the transaction still
   needs a category until the owner confirms one.
"""
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from financeer import db

INCOME, SPENDING, FUND = "income", "spending", "fund"

# Whether a transaction in a Fund draws from the Fund's money (transactions.fund_answer):
# "Pay from this month's <Fund> money", or "Just label it" (it counts as ordinary spending
# in Available). Asked only for a charge from an earlier month (`fund_answer_needed`).
FUND_PAY, FUND_LABEL = "pay", "label"

# Plaid category codes whose transactions are money coming in.
INCOME_SUGGESTIONS = ("INCOME", "TRANSFER_IN")


class CategoryError(ValueError):
    """A category the owner tried to add or rename is not allowed. The message says why."""


class NotFound(LookupError):
    pass


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    type: str  # INCOME, SPENDING or FUND
    group_id: int | None
    group_name: str | None
    archived: bool = False
    archived_from: str | None = None  # the month ("YYYY-MM") it was archived; None if not known


@dataclass(frozen=True)
class Group:
    id: int
    name: str


@dataclass(frozen=True)
class PickerSection:
    """One heading in the category dropdown and its categories."""
    label: str
    categories: list[Category]


@dataclass(frozen=True)
class SuggestionChoice:
    """Plaid's suggestion as a category the owner can choose in one click."""
    name: str
    type: str
    exists: bool  # False: choosing it adds the category first


# --- categories and groups -------------------------------------------------

def categories(conn: sqlite3.Connection) -> list[Category]:
    """Categories that can be chosen: Income first, then Spending by group order, ungrouped last. No Funds."""
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.type, c.group_id, g.name AS group_name
        FROM categories c LEFT JOIN category_groups g ON g.id = c.group_id
        WHERE c.archived = 0 AND c.type != 'fund'
        ORDER BY c.type = 'spending', g.id IS NULL, g.position, g.id, c.id
        """
    ).fetchall()
    return [Category(r["id"], r["name"], r["type"], r["group_id"], r["group_name"]) for r in rows]


def groups(conn: sqlite3.Connection) -> list[Group]:
    rows = conn.execute("SELECT id, name FROM category_groups ORDER BY position, id").fetchall()
    return [Group(r["id"], r["name"]) for r in rows]


def picker_sections(conn: sqlite3.Connection) -> list[PickerSection]:
    """The category dropdown: Income, then each group, then "No group", then
    "Funds" (Funds that are not archived). Empty headings are left out."""
    all_categories = categories(conn)
    sections = [PickerSection("Income", [c for c in all_categories if c.type == INCOME])]
    for group in groups(conn):
        sections.append(PickerSection(group.name, [c for c in all_categories if c.group_id == group.id]))
    sections.append(PickerSection("No group", [c for c in all_categories
                                               if c.type == SPENDING and c.group_id is None]))
    sections.append(PickerSection("Funds", [
        Category(r["id"], r["name"], r["type"], None, None) for r in conn.execute(
            "SELECT id, name, type FROM categories WHERE type = ? AND archived = 0 ORDER BY id", (FUND,))]))
    return [s for s in sections if s.categories]


def add_category(conn: sqlite3.Connection, name: str, type: str, group: str = "",
                 new_group_name: str = "") -> int:
    """Add a category and return its id. `group` is the group dropdown's value
    (see chosen_group). Raises CategoryError for an empty or taken name; a
    rejected category adds no group either."""
    with db.transaction(conn):
        name = checked_name(conn, name)
        group_id = _group_for(conn, type, group, new_group_name)
        return conn.execute("INSERT INTO categories (name, type, group_id) VALUES (?, ?, ?)",
                            (name, type, group_id)).lastrowid


def check_new_category(conn: sqlite3.Connection, name: str, type: str, group: str = "",
                       new_group_name: str = "") -> str:
    """What add_category would refuse, without adding anything: raises
    CategoryError with the reason. Returns the name as it would be saved."""
    name = checked_name(conn, name)
    _checked_type(type)
    if type == SPENDING and group == NEW_GROUP:
        _new_group_name(new_group_name)
    elif type == SPENDING and group:
        _group(conn, int(group))
    return name


def update_category(conn: sqlite3.Connection, category_id: int, name: str, type: str,
                    group: str = "", new_group_name: str = "") -> None:
    """Rename a category or change its type or group. Raises CategoryError for an empty or taken name."""
    with db.transaction(conn):
        if _category(conn, category_id)["type"] == FUND:
            raise CategoryError("A fund is changed on the Funds page.")
        name = checked_name(conn, name, ignore_id=category_id)
        group_id = _group_for(conn, type, group, new_group_name)
        conn.execute("UPDATE categories SET name = ?, type = ?, group_id = ? WHERE id = ?",
                     (name, type, group_id, category_id))


def checked_name(conn: sqlite3.Connection, name: str, ignore_id: int | None = None) -> str:
    """The name as it would be saved. Raises CategoryError if it is empty or any
    category (archived ones and Funds too) already has it."""
    name = " ".join(name.split())
    if not name:
        raise CategoryError("Enter a name.")
    taken = conn.execute("SELECT 1 FROM categories WHERE lower(name) = lower(?) AND id IS NOT ?",
                         (name, ignore_id)).fetchone()
    if taken:  # archived categories count too: names stay unique
        raise CategoryError("A category with that name already exists (it may be archived).")
    return name


def _checked_type(type: str) -> None:
    if type not in (INCOME, SPENDING):
        raise CategoryError("Choose Income or Spending.")


def _group_for(conn: sqlite3.Connection, type: str, group: str, new_group_name: str) -> int | None:
    """The group a category of `type` gets from the group dropdown: only Spending categories have one."""
    _checked_type(type)
    if type == INCOME:
        return None
    return chosen_group(conn, group, new_group_name)


def category(conn: sqlite3.Connection, category_id: int) -> Category:
    """One category, archived or not. Raises NotFound."""
    r = _category(conn, category_id)
    return Category(r["id"], r["name"], r["type"], r["group_id"], None, bool(r["archived"]), r["archived_from"])


def _category(conn: sqlite3.Connection, category_id: int) -> sqlite3.Row:
    found = conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()
    if not found:
        raise NotFound(f"no category {category_id}")
    return found


# --- a single transaction's category and note ------------------------------

def set_category(conn: sqlite3.Connection, plaid_id: str, category_id: int, now: datetime,
                 fund_answer: str | None = None) -> str:
    """The owner picks a category for one transaction: it is set individually,
    so nothing will overwrite it later. `fund_answer` as in `set_categories`.
    Returns the category's name."""
    category = _category(conn, category_id)
    _transaction(conn, plaid_id)
    with db.transaction(conn):
        set_categories(conn, [(plaid_id, category_id)], now, individually=True, fund_answer=fund_answer)
    return category["name"]


def set_categories(conn: sqlite3.Connection, categories: list[tuple[str, int | None]], now: datetime,
                   individually: bool | None = None, fund_answer: str | None = None) -> None:
    """Give each transaction ([(plaid_id, category id or None)]) its category: the
    one place a category is set on a transaction (Undo only puts back a prior
    state). `individually` sets the set-individually flag too; None leaves it.

    It also keeps, for a transaction in a Fund:
    - when it was put in its Fund (fund_assigned_at, where the Funds walk places
      it at the earliest): `now` when its category becomes a Fund or changes to
      another Fund, unchanged while it stays in the same category;
    - whether it draws from the Fund's money (fund_answer, see
      `fund_answer_needed`): PAY for a charge from the month of `now` (or
      later); for one from an earlier month, the owner's `fund_answer` (PAY or
      LABEL; None: not answered yet, so it does not draw). Unchanged while it
      stays in the same category, once answered.
    Both are cleared once it is in no Fund, so moving it out and back in asks again."""
    rows = _rows(conn, [plaid_id for plaid_id, _ in categories])
    fund_category_ids = fund_ids(conn)
    at = now.isoformat(timespec="microseconds")
    changes = []
    for plaid_id, category_id in categories:
        tx = rows.get(plaid_id)
        if tx is None:
            continue
        stays = tx["category_id"] == category_id
        if category_id not in fund_category_ids:
            assigned, answer = None, None
        elif _asks_fund_answer(tx, category_id, fund_category_ids, now):
            assigned, answer = (tx["fund_assigned_at"] if stays else at), fund_answer
        elif stays:
            assigned, answer = tx["fund_assigned_at"], tx["fund_answer"]
        else:
            assigned, answer = at, FUND_PAY
        changes.append({"plaid_id": plaid_id, "category_id": category_id, "assigned": assigned, "answer": answer,
                        "individually": None if individually is None else int(individually)})
    conn.executemany(
        """
        UPDATE transactions SET category_id = :category_id, fund_assigned_at = :assigned, fund_answer = :answer,
            category_set_individually = COALESCE(:individually, category_set_individually)
        WHERE plaid_id = :plaid_id
        """, changes)


def fund_answer_needed(conn: sqlite3.Connection, categories: Mapping[str, int | None], now: datetime) -> list[str]:
    """The transactions ({plaid_id: new category id or None}) whose new category
    asks the owner whether they draw from the Fund (FUND_PAY) or are just
    labelled (FUND_LABEL): a charge from a month before the month of `now`
    going into a Fund (or still in one with no answer). Oldest first. A
    transaction from the current month draws without asking."""
    rows = _rows(conn, list(categories))
    fund_category_ids = fund_ids(conn)
    asked = [r for plaid_id, r in rows.items()
             if _asks_fund_answer(r, categories[plaid_id], fund_category_ids, now)]
    return [r["plaid_id"] for r in sorted(asked, key=lambda r: (r["date"], r["id"]))]


def _asks_fund_answer(tx: sqlite3.Row, category_id: int | None, fund_ids: set[int], now: datetime) -> bool:
    """Putting `tx` in `category_id` needs the owner's answer: a Fund, and a charge from an earlier month
    than `now`'s, not already in that Fund with an answer."""
    earlier = tx["date"][:7] < f"{now:%Y-%m}"
    answered = tx["category_id"] == category_id and tx["fund_answer"] is not None
    return category_id in fund_ids and earlier and not answered


def _rows(conn: sqlite3.Connection, plaid_ids: list[str]) -> dict[str, sqlite3.Row]:
    return {r["plaid_id"]: r for r in conn.execute(
        f"SELECT id, plaid_id, date, category_id, fund_assigned_at, fund_answer FROM transactions"
        f" WHERE plaid_id IN ({','.join('?' * len(plaid_ids))})", plaid_ids)}


def fund_ids(conn: sqlite3.Connection) -> set[int]:
    """The ids of every Fund (archived ones too)."""
    return {r["id"] for r in conn.execute("SELECT id FROM categories WHERE type = ?", (FUND,))}


def set_new_category(conn: sqlite3.Connection, plaid_id: str, name: str, type: str, now: datetime,
                     group: str = "", new_group_name: str = "") -> str:
    """"+ Add category" in a transaction's dropdown: add the category and set it
    on that transaction, together. Returns the category's name."""
    _transaction(conn, plaid_id)
    with db.transaction(conn):
        return set_category(conn, plaid_id, add_category(conn, name, type, group, new_group_name), now)


def set_note(conn: sqlite3.Connection, plaid_id: str, note: str) -> None:
    _transaction(conn, plaid_id)
    with db.transaction(conn):
        conn.execute("UPDATE transactions SET note = ? WHERE plaid_id = ?", (" ".join(note.split()), plaid_id))


def set_display_name(conn: sqlite3.Connection, plaid_id: str, display_name: str) -> None:
    """Give the transaction's matching key a display name, shown on every
    transaction with that key. An empty name, or the name the list already
    shows without one, removes the display name."""
    tx = _transaction(conn, plaid_id)
    display_name = " ".join(display_name.split())
    with db.transaction(conn):
        if display_name and display_name != _bank_name(tx):
            conn.execute("INSERT INTO display_names (matching_key, name) VALUES (?, ?) "
                         "ON CONFLICT (matching_key) DO UPDATE SET name = excluded.name",
                         (tx["matching_key"], display_name))
        else:
            conn.execute("DELETE FROM display_names WHERE matching_key = ?", (tx["matching_key"],))


def suggestion_choice(conn: sqlite3.Connection, primary: str | None, detailed: str | None) -> SuggestionChoice | None:
    """Plaid's suggestion as a category: its most specific part, e.g.
    FOOD_AND_DRINK_GROCERIES -> "Groceries". None when Plaid suggests nothing."""
    if not primary:
        return None
    code = detailed.removeprefix(primary + "_") if detailed and detailed.startswith(primary + "_") else primary
    name = code.replace("_", " ").lower().capitalize()
    existing = conn.execute("SELECT archived, type FROM categories WHERE lower(name) = lower(?)", (name,)).fetchone()
    if existing and (existing["archived"] or existing["type"] == FUND):
        # An archived category is never offered or assigned; nor is a Fund (its
        # one click would skip the overspend popup).
        return None
    return SuggestionChoice(name, INCOME if primary in INCOME_SUGGESTIONS else SPENDING, bool(existing))


def use_suggestion(conn: sqlite3.Connection, plaid_id: str, now: datetime) -> str:
    """The owner confirms Plaid's suggestion: set that category (adding it if
    needed), as if picked from the dropdown. Returns the category's name."""
    tx = _transaction(conn, plaid_id)
    choice = suggestion_choice(conn, tx["suggested_category"], tx["suggested_category_detail"])
    if choice is None:
        raise NotFound(f"no suggestion for transaction {plaid_id}")
    existing = conn.execute("SELECT id FROM categories WHERE lower(name) = lower(?)", (choice.name,)).fetchone()
    with db.transaction(conn):
        category_id = existing["id"] if existing else add_category(conn, choice.name, choice.type)
        return set_category(conn, plaid_id, category_id, now)


def _transaction(conn: sqlite3.Connection, plaid_id: str) -> sqlite3.Row:
    found = conn.execute(
        "SELECT t.*, d.name AS display_name FROM transactions t"
        " LEFT JOIN display_names d ON d.matching_key = t.matching_key WHERE t.plaid_id = ?",
        (plaid_id,)).fetchone()
    if not found:
        raise NotFound(f"no transaction {plaid_id}")
    return found


# A transaction that needs a category: posted and still without one. SQL for
# a query whose transactions table is aliased `t`.
NEEDS_CATEGORY = "(t.category_id IS NULL AND t.pending = 0)"


def needs_category_count(conn: sqlite3.Connection, month: str) -> int:
    """Posted transactions in the month ("YYYY-MM") that have no category."""
    return conn.execute(
        f"SELECT COUNT(*) FROM transactions t WHERE {NEEDS_CATEGORY} AND substr(t.date, 1, 7) = ?",
        (month,),
    ).fetchone()[0]


# --- category groups: the Groups tab and "+ New group" ----------------------

# The value of "+ New group" in a group dropdown.
NEW_GROUP = "__new"


@dataclass(frozen=True)
class GroupWithCount:
    """A row of the Groups tab."""
    id: int
    name: str
    category_count: int  # categories in the group, not counting archived ones


def groups_with_counts(conn: sqlite3.Connection) -> list[GroupWithCount]:
    rows = conn.execute(
        """
        SELECT g.id, g.name, COUNT(c.id) AS category_count
        FROM category_groups g LEFT JOIN categories c ON c.group_id = g.id AND c.archived = 0
        GROUP BY g.id ORDER BY g.position, g.id
        """
    ).fetchall()
    return [GroupWithCount(r["id"], r["name"], r["category_count"]) for r in rows]


def add_group(conn: sqlite3.Connection, name: str) -> int:
    """Add a group after the others and return its id. Raises CategoryError for an empty or taken name."""
    name = _checked_group_name(conn, name)
    with db.transaction(conn):
        cursor = conn.execute(
            "INSERT INTO category_groups (name, position) "
            "VALUES (?, (SELECT COALESCE(MAX(position), 0) + 1 FROM category_groups))", (name,))
    return cursor.lastrowid


def rename_group(conn: sqlite3.Connection, group_id: int, name: str) -> None:
    _group(conn, group_id)
    name = _checked_group_name(conn, name, ignore_id=group_id)
    with db.transaction(conn):
        conn.execute("UPDATE category_groups SET name = ? WHERE id = ?", (name, group_id))


def remove_group(conn: sqlite3.Connection, group_id: int) -> None:
    """Remove a group. Its categories stay, ungrouped; no category or transaction is deleted."""
    _group(conn, group_id)
    with db.transaction(conn):
        conn.execute("UPDATE categories SET group_id = NULL WHERE group_id = ?", (group_id,))
        conn.execute("DELETE FROM category_groups WHERE id = ?", (group_id,))


def chosen_group(conn: sqlite3.Connection, choice: str, new_group_name: str = "") -> int | None:
    """The group picked in a group dropdown: "" is No group, NEW_GROUP adds a
    group named `new_group_name` (or uses the group that already has that name)."""
    if choice == NEW_GROUP:
        name = _new_group_name(new_group_name)
        existing = conn.execute("SELECT id FROM category_groups WHERE lower(name) = lower(?)", (name,)).fetchone()
        return existing["id"] if existing else add_group(conn, name)
    if not choice:
        return None
    return _group(conn, int(choice))["id"]


def _new_group_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise CategoryError("Enter a name for the new group.")
    return name


def _checked_group_name(conn: sqlite3.Connection, name: str, ignore_id: int | None = None) -> str:
    name = " ".join(name.split())
    if not name:
        raise CategoryError("Enter a name for the group.")
    if conn.execute("SELECT 1 FROM category_groups WHERE lower(name) = lower(?) AND id IS NOT ?",
                    (name, ignore_id)).fetchone():
        raise CategoryError("A group with that name already exists.")
    return name


def _group(conn: sqlite3.Connection, group_id: int) -> sqlite3.Row:
    found = conn.execute("SELECT * FROM category_groups WHERE id = ?", (group_id,)).fetchone()
    if not found:
        raise NotFound(f"no category group {group_id}")
    return found


# --- archiving and deleting categories ---------------------------------------
#
# An archived category is left out of categories() and so out of every
# dropdown, the Categories table and future budgets. Transactions keep it, so
# past months still show it. Only a category no transaction or saved
# categorization uses can be deleted.

def archived_categories(conn: sqlite3.Connection) -> list[Category]:
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.type, c.group_id, g.name AS group_name
        FROM categories c LEFT JOIN category_groups g ON g.id = c.group_id
        WHERE c.archived = 1 AND c.type != 'fund' ORDER BY lower(c.name)
        """
    ).fetchall()
    return [Category(r["id"], r["name"], r["type"], r["group_id"], r["group_name"], True) for r in rows]


def spending_categories(conn: sqlite3.Connection, include_archived: bool = False) -> list[Category]:
    """Spending categories by group order, ungrouped last; `archived` says which
    are archived. For the Budget page: an archived category has no future
    budget, but a month where it has spending still shows it."""
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.type, c.group_id, g.name AS group_name, c.archived, c.archived_from
        FROM categories c LEFT JOIN category_groups g ON g.id = c.group_id
        WHERE c.type = ? AND (? OR c.archived = 0)
        ORDER BY g.id IS NULL, g.position, g.id, c.id
        """, (SPENDING, int(include_archived))
    ).fetchall()
    return [Category(r["id"], r["name"], r["type"], r["group_id"], r["group_name"], bool(r["archived"]),
                     r["archived_from"]) for r in rows]


# Categories that a change not yet undone refers to: deleting one would leave
# an Undo with a category to restore that no longer exists. Undone changes
# keep the category's name, so they don't hold it.
_IN_CHANGE_HISTORY = """
    SELECT category_id FROM changes WHERE undone_at IS NULL
    UNION SELECT previous_saved_category_id FROM changes
          WHERE undone_at IS NULL AND previous_saved_category_id IS NOT NULL
    UNION SELECT p.category_id FROM change_prior_states p JOIN changes ch ON ch.id = p.change_id
          WHERE ch.undone_at IS NULL AND p.category_id IS NOT NULL
"""


def categories_in_use(conn: sqlite3.Connection) -> set[int]:
    """Ids of categories that a transaction (posted or pending), a saved
    categorization or change history uses: these can be archived but not deleted."""
    return {r[0] for r in conn.execute(
        "SELECT category_id FROM transactions WHERE category_id IS NOT NULL "
        "UNION SELECT category_id FROM saved_categorizations "
        "UNION " + _IN_CHANGE_HISTORY)}


def archive_category(conn: sqlite3.Connection, category_id: int, current_month: str) -> None:
    """Archive a category from `current_month` ("YYYY-MM") on: its budget stops
    counting from that month, and earlier months keep it."""
    _not_a_fund(conn, category_id)
    with db.transaction(conn):
        conn.execute("UPDATE categories SET archived = 1, archived_from = ? WHERE id = ?",
                     (current_month, category_id))


def restore_category(conn: sqlite3.Connection, category_id: int) -> None:
    _not_a_fund(conn, category_id)
    with db.transaction(conn):
        conn.execute("UPDATE categories SET archived = 0, archived_from = NULL WHERE id = ?", (category_id,))


def _not_a_fund(conn: sqlite3.Connection, category_id: int) -> None:
    """Refuse a Fund: it is archived, restored and deleted on the Funds page,
    where its balance goes back to Available (funds.archive / restore / delete)."""
    if _category(conn, category_id)["type"] == FUND:
        raise CategoryError("A fund is archived or deleted on the Funds page.")


def delete_category(conn: sqlite3.Connection, category_id: int) -> None:
    """Delete a category no transaction, saved categorization or change history uses.
    Raises CategoryError otherwise."""
    _not_a_fund(conn, category_id)
    if conn.execute("SELECT 1 FROM transactions WHERE category_id = ?", (category_id,)).fetchone():
        raise CategoryError("This category has transactions. Archive it instead.")
    if conn.execute("SELECT 1 FROM saved_categorizations WHERE category_id = ?", (category_id,)).fetchone():
        raise CategoryError("A saved categorization uses this category. Archive it instead.")
    if category_id in {r[0] for r in conn.execute(_IN_CHANGE_HISTORY)}:
        raise CategoryError("Recent changes refers to this category. Archive it instead.")
    with db.transaction(conn):
        conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))


# --- saved categorizations -------------------------------------------------
#
# A saved categorization says: transactions with this matching key get this
# category. It is only ever made when the owner chooses "Also apply to the N
# others like it". It never touches a transaction set individually.

ONE, ALL = "one", "all"  # the two answers to "How should this apply?"


@dataclass(frozen=True)
class Match:
    """A transaction in the "Also apply" preview."""
    plaid_id: str
    date: str
    name: str
    amount_cents: int
    category: str | None  # its category now


@dataclass(frozen=True)
class ScopeStep:
    """What "How should this apply?" shows before a category change."""
    plaid_id: str
    date: str
    name: str
    amount_cents: int
    category_name: str  # the category being chosen
    matching_key: str
    others: list[Match]  # what "Also apply" would change besides this one, newest first
    individually_set: int  # transactions with the key that "Also apply" leaves alone


@dataclass(frozen=True)
class PriorState:
    """A transaction's category before a change, so it can be restored exactly."""
    plaid_id: str
    category_id: int | None
    category_set_individually: bool
    fund_assigned_at: str | None  # when it was put in its Fund (None: in no Fund)
    fund_answer: str | None  # whether it drew from its Fund (FUND_PAY, FUND_LABEL; None: in no Fund, or unanswered)


@dataclass(frozen=True)
class BulkChange:
    """What one "Also apply" did: every transaction it changed with its prior
    state, and the saved categorization it created or changed."""
    category_id: int
    category_name: str
    matching_key: str
    saved_categorization_id: int
    # The key's saved categorization's category before: None means this change created it.
    previous_saved_category_id: int | None
    changed: list[PriorState]


@dataclass(frozen=True)
class SavedCategorization:
    id: int
    matching_key: str
    display_name: str  # the key's display name, else the list name of its newest transaction, else the key
    category: str
    matching_transactions: int


def scope_step(conn: sqlite3.Connection, plaid_id: str, category_id: int | None = None,
               new_name: str | None = None, type: str = SPENDING, group: str = "",
               new_group_name: str = "") -> ScopeStep | None:
    """The step for choosing `category_id`, or a new category named `new_name`
    (of `type`, in `group`), on a transaction. It is shown even when no other
    transaction has the key today: "Also apply" then saves the categorization
    for future ones. None only when "Also apply" would change nothing, because
    the key's saved categorization already gives that category and no other
    transaction would change. A new category that would be refused raises
    CategoryError, before anything is asked."""
    tx = _transaction(conn, plaid_id)
    if category_id is not None:
        category_name = _category(conn, category_id)["name"]
    else:
        category_name = check_new_category(conn, new_name or "", type, group, new_group_name)
    same_key = _others_with_key(conn, tx)
    changing = [r for r in same_key if r["category_id"] is None or r["category_id"] != category_id]
    others = [r for r in changing if not r["category_set_individually"]]
    saved = conn.execute("SELECT category_id FROM saved_categorizations WHERE matching_key = ?",
                         (tx["matching_key"],)).fetchone()
    if not others and saved and category_id is not None and saved["category_id"] == category_id:
        return None
    return ScopeStep(
        plaid_id=plaid_id, date=tx["date"], name=_list_name(tx), amount_cents=tx["amount_cents"],
        category_name=category_name, matching_key=tx["matching_key"],
        others=[Match(r["plaid_id"], r["date"], _list_name(r), r["amount_cents"], r["category_name"])
                for r in others],
        individually_set=len(changing) - len(others),
    )


def apply_to_matching(conn: sqlite3.Connection, plaid_id: str, category_id: int, now: datetime,
                      fund_answer: str | None = None) -> BulkChange:
    """"Also apply to the N others like it": save `category_id` for the
    transaction's matching key and set it on that transaction and on every
    other one with the key that was not set individually (`fund_answer` as in
    `set_categories`: one answer for all of them). One database transaction.
    Returns what changed (for undo)."""
    category = _category(conn, category_id)
    tx = _transaction(conn, plaid_id)
    key = tx["matching_key"]
    targets = _matching_targets(conn, tx)
    existing = conn.execute("SELECT id, category_id FROM saved_categorizations WHERE matching_key = ?",
                            (key,)).fetchone()
    with db.transaction(conn):
        if existing:
            conn.execute("UPDATE saved_categorizations SET category_id = ? WHERE id = ?",
                         (category_id, existing["id"]))
            saved_id = existing["id"]
        else:
            saved_id = conn.execute("INSERT INTO saved_categorizations (matching_key, category_id) VALUES (?, ?)",
                                    (key, category_id)).lastrowid
        set_categories(conn, [(t["plaid_id"], category_id) for t in targets], now, individually=False,
                       fund_answer=fund_answer)
    return BulkChange(
        category_id=category_id, category_name=category["name"], matching_key=key,
        saved_categorization_id=saved_id,
        previous_saved_category_id=existing["category_id"] if existing else None,
        changed=[PriorState(t["plaid_id"], t["category_id"], bool(t["category_set_individually"]),
                            t["fund_assigned_at"], t["fund_answer"]) for t in targets],
    )


def matching_targets(conn: sqlite3.Connection, plaid_id: str) -> list[str]:
    """The plaid ids "Also apply" would set: the transaction and every other one
    with its matching key that was not set individually."""
    return [t["plaid_id"] for t in _matching_targets(conn, _transaction(conn, plaid_id))]


def _matching_targets(conn: sqlite3.Connection, tx: sqlite3.Row) -> list[sqlite3.Row]:
    return [tx] + [r for r in _others_with_key(conn, tx) if not r["category_set_individually"]]


def apply_new_to_matching(conn: sqlite3.Connection, plaid_id: str, name: str, type: str, now: datetime,
                          group: str = "", new_group_name: str = "") -> BulkChange:
    """"+ Add category" followed by "Also apply": add the category, then apply it, together."""
    _transaction(conn, plaid_id)
    with db.transaction(conn):
        return apply_to_matching(conn, plaid_id, add_category(conn, name, type, group, new_group_name), now)


def apply_saved_categorization(conn: sqlite3.Connection, plaid_id: str, now: datetime) -> None:
    """For sync, at `now`: give a transaction that has no category the saved
    categorization for its matching key, if there is one and its category is
    not archived. A charge from an earlier month that this puts in a Fund does
    not draw from it until the owner answers (funds' "earlier" notice).
    Runs inside the caller's database transaction."""
    saved = conn.execute(
        """
        SELECT s.category_id FROM transactions t
        JOIN saved_categorizations s ON s.matching_key = t.matching_key
        JOIN categories c ON c.id = s.category_id
        WHERE t.plaid_id = ? AND t.category_id IS NULL AND t.category_set_individually = 0 AND c.archived = 0
        """,
        (plaid_id,),
    ).fetchone()
    if saved:
        set_categories(conn, [(plaid_id, saved["category_id"])], now)


def saved_categorizations(conn: sqlite3.Connection) -> list[SavedCategorization]:
    rows = conn.execute(
        """
        SELECT s.id, s.matching_key, c.name AS category,
               (SELECT COUNT(*) FROM transactions t WHERE t.matching_key = s.matching_key) AS matching,
               COALESCE(d.name, (SELECT COALESCE(t.merchant_name, t.name) FROM transactions t
                WHERE t.matching_key = s.matching_key ORDER BY t.date DESC, t.id DESC LIMIT 1)) AS list_name
        FROM saved_categorizations s JOIN categories c ON c.id = s.category_id
        LEFT JOIN display_names d ON d.matching_key = s.matching_key
        ORDER BY lower(s.matching_key)
        """
    ).fetchall()
    return [SavedCategorization(r["id"], r["matching_key"], r["list_name"] or r["matching_key"], r["category"],
                                r["matching"]) for r in rows]


def delete_saved_categorization(conn: sqlite3.Connection, saved_id: int) -> None:
    """Forget a saved categorization. Transactions keep the categories it gave them."""
    with db.transaction(conn):
        deleted = conn.execute("DELETE FROM saved_categorizations WHERE id = ?", (saved_id,)).rowcount
    if not deleted:
        raise NotFound(f"no saved categorization {saved_id}")


def _others_with_key(conn: sqlite3.Connection, tx: sqlite3.Row) -> list[sqlite3.Row]:
    """The other transactions with the same matching key, newest first."""
    return conn.execute(
        """
        SELECT t.*, c.name AS category_name, d.name AS display_name
        FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
        LEFT JOIN display_names d ON d.matching_key = t.matching_key
        WHERE t.matching_key = ? AND t.id != ?
        ORDER BY t.date DESC, t.id DESC
        """,
        (tx["matching_key"], tx["id"]),
    ).fetchall()


def _list_name(tx: sqlite3.Row) -> str:
    """The name the Transactions list shows: the key's display name, else the bank's name.
    `tx` needs a display_name column (see _transaction)."""
    return tx["display_name"] or _bank_name(tx)


def _bank_name(tx: sqlite3.Row) -> str:
    """What the list shows when the key has no display name: Plaid's merchant name, else the description."""
    return tx["merchant_name"] or tx["name"]
