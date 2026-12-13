"""Budget: one calendar month's money in, money out and spending against Category budgets.

Only posted transactions count; pending ones are left out of every total.
Amounts are cents, positive = money in, negative = money out.

How each posted transaction is counted (once, never netted across the two sides):
- in an Income category: Money in (a reversal in it lowers Money in);
- in a Spending category: that category's spending, and so Money out. Money
  coming back into it, such as a refund, lowers its spending;
- in a Fund: Money out, net of refunds, also reported as "spent from funds" when
  it drew from the Fund (a charge from an earlier month the owner only labelled
  with the Fund is ordinary spending of its month).
  It never counts in a budget bar or the Spending budget card (the Funds
  module draws the Fund down instead);
- with no category yet: Money in or Money out by its direction. It also shows
  in "N transactions ($X) need a category", where $X adds up the amounts
  whatever their direction, until the owner categorizes it.

Category budgets have an effective-from month: setting one in the current
month applies to it and to later months, and earlier months keep theirs.
Bars, "left" and "Over by" compare each budget with the spending of
categories that have one; a category with no budget shows its spending only
(and adds to the Spent totals), so a one-off cost does not turn a group red.
"""
import sqlite3
from dataclasses import dataclass

from financeer import categorization, db, money
from financeer.categorization import FUND, FUND_PAY, INCOME, NEEDS_CATEGORY, SPENDING, CategoryError

WARN_AT = 0.9  # a bar turns orange at 90% of its budget


class BudgetError(CategoryError):
    """An amount typed as a Category budget is not one. The message says why."""


@dataclass(frozen=True)
class Measure:
    """Spending against a budget; budget None means there is none."""
    spent_cents: int  # what the Spent column shows
    budget_cents: int | None
    budgeted_spent_cents: int  # the spending the budget is compared with

    @property
    def has_budget(self) -> bool:
        return self.budget_cents is not None

    @property
    def over(self) -> bool:
        return self.has_budget and self.budgeted_spent_cents > self.budget_cents

    @property
    def over_by_cents(self) -> int:
        return self.budgeted_spent_cents - self.budget_cents

    @property
    def left_cents(self) -> int:
        return self.budget_cents - self.budgeted_spent_cents

    @property
    def percent(self) -> int:
        """How full the bar is, 0-100."""
        if not self.budget_cents:
            return 100 if self.budgeted_spent_cents > 0 else 0
        return max(0, min(100, round(self.budgeted_spent_cents * 100 / self.budget_cents)))

    @property
    def state(self) -> str:
        """"over" (red), "near" (90% or more: orange) or "ok" (green)."""
        if self.over:
            return "over"
        if self.budget_cents and self.budgeted_spent_cents >= WARN_AT * self.budget_cents:
            return "near"
        return "ok"


@dataclass(frozen=True)
class CategoryLine(Measure):
    id: int = 0
    name: str = ""
    archived: bool = False


@dataclass(frozen=True)
class GroupLine(Measure):
    name: str = ""
    categories: tuple[CategoryLine, ...] = ()


@dataclass(frozen=True)
class MonthBudget:
    month: str  # "YYYY-MM"
    money_in_cents: int
    money_out_cents: int  # shown as a positive amount
    spent_from_funds_cents: int  # the part of Money out that is Fund spending, net of refunds
    spending: Measure  # all Spending categories together
    groups: list[GroupLine]  # in group order, "No group" last; empty groups left out
    needs_category_count: int
    needs_category_cents: int  # their amounts added up, whatever their direction
    pending_count: int


def month_budget(conn: sqlite3.Connection, month: str) -> MonthBudget:
    """The Budget page for `month` ("YYYY-MM")."""
    totals = conn.execute(
        """
        SELECT
          SUM(CASE WHEN c.type = :income THEN t.amount_cents
                   WHEN c.id IS NULL AND t.amount_cents > 0 THEN t.amount_cents ELSE 0 END) AS money_in,
          SUM(CASE WHEN c.type IN (:spending, :fund) THEN -t.amount_cents
                   WHEN c.id IS NULL AND t.amount_cents < 0 THEN -t.amount_cents ELSE 0 END) AS money_out,
          SUM(CASE WHEN c.type = :fund AND t.fund_answer = :pay THEN -t.amount_cents ELSE 0 END) AS from_funds,
          SUM({NEEDS_CATEGORY}) AS needs_count,
          SUM(CASE WHEN {NEEDS_CATEGORY} THEN abs(t.amount_cents) ELSE 0 END) AS needs_cents
        FROM transactions t LEFT JOIN categories c ON c.id = t.category_id
        WHERE t.pending = 0 AND substr(t.date, 1, 7) = :month
        """.format(NEEDS_CATEGORY=NEEDS_CATEGORY),
        {"income": INCOME, "spending": SPENDING, "fund": FUND, "pay": FUND_PAY, "month": month}).fetchone()
    pending = conn.execute("SELECT COUNT(*) FROM transactions WHERE pending = 1 AND substr(date, 1, 7) = ?",
                           (month,)).fetchone()[0]
    spent = {r["category_id"]: -r["total"] for r in conn.execute(
        """
        SELECT category_id, SUM(amount_cents) AS total FROM transactions
        WHERE pending = 0 AND category_id IS NOT NULL AND substr(date, 1, 7) = ?
        GROUP BY category_id
        """, (month,))}
    budgets = category_budgets(conn, month)

    groups: dict[str, list[CategoryLine]] = {}
    for c in categorization.spending_categories(conn, include_archived=True):
        # Archived in this month or before (None: when is not known, so always).
        archived = c.archived and (c.archived_from is None or c.archived_from <= month)
        if archived and c.id not in spent:
            continue  # from its archive month on, it shows only in months where it has transactions
        amount = None if archived else budgets.get(c.id)  # and its budget no longer counts
        line = CategoryLine(spent_cents=spent.get(c.id, 0), budget_cents=amount,
                            budgeted_spent_cents=spent.get(c.id, 0) if amount is not None else 0,
                            id=c.id, name=c.name, archived=archived)
        groups.setdefault(c.group_name or "No group", []).append(line)
    group_lines = [GroupLine(name=name, categories=tuple(lines), **_sum(lines)) for name, lines in groups.items()]

    return MonthBudget(
        month=month,
        money_in_cents=totals["money_in"] or 0,
        money_out_cents=totals["money_out"] or 0,
        spent_from_funds_cents=totals["from_funds"] or 0,
        spending=Measure(**_sum(group_lines)),
        groups=group_lines,
        needs_category_count=totals["needs_count"] or 0,
        needs_category_cents=totals["needs_cents"] or 0,
        pending_count=pending,
    )


def _sum(measures) -> dict:
    budgets = [m.budget_cents for m in measures if m.has_budget]
    return {"spent_cents": sum(m.spent_cents for m in measures),
            "budget_cents": sum(budgets) if budgets else None,
            "budgeted_spent_cents": sum(m.budgeted_spent_cents for m in measures)}


# --- Category budgets ---------------------------------------------------------

def category_budgets(conn: sqlite3.Connection, month: str) -> dict[int, int]:
    """Each category's budget in `month`, in cents. Categories without one are left out."""
    rows = conn.execute(
        """
        SELECT b.category_id, b.amount_cents FROM category_budgets b
        WHERE b.effective_from = (SELECT MAX(effective_from) FROM category_budgets
                                  WHERE category_id = b.category_id AND effective_from <= ?)
        """, (month,)).fetchall()
    return {r["category_id"]: r["amount_cents"] for r in rows if r["amount_cents"] is not None}


def set_category_budget(conn: sqlite3.Connection, category_id: int, amount: str, current_month: str) -> None:
    """Set a Spending category's monthly budget from `current_month` on; earlier
    months keep theirs. `amount` is what the owner typed ("250", "$1,200.50");
    empty or 0 means no budget. Raises BudgetError for anything else."""
    cents = parse_amount(amount)
    if categorization.category(conn, category_id).type != SPENDING and cents is not None:
        raise BudgetError("Only Spending categories have a budget.")
    with db.transaction(conn):
        conn.execute(
            """
            INSERT INTO category_budgets (category_id, effective_from, amount_cents) VALUES (?, ?, ?)
            ON CONFLICT (category_id, effective_from) DO UPDATE SET amount_cents = excluded.amount_cents
            """, (category_id, current_month, cents))


def add_category(conn: sqlite3.Connection, name: str, type: str, group: str, new_group_name: str,
                 amount: str, current_month: str) -> int:
    """A new category from the Categories table, with its monthly budget. If the
    category or the amount is refused, nothing is added."""
    with db.transaction(conn):
        category_id = categorization.add_category(conn, name, type, group, new_group_name)
        set_category_budget(conn, category_id, amount, current_month)
        return category_id


def update_category(conn: sqlite3.Connection, category_id: int, name: str, type: str, group: str,
                    new_group_name: str, current_month: str) -> None:
    """Edit a category in the Categories table. One that becomes an Income
    category has no budget from `current_month` on: Income has no budget."""
    with db.transaction(conn):
        categorization.update_category(conn, category_id, name, type, group, new_group_name)
        if type == INCOME and category_id in category_budgets(conn, current_month):
            set_category_budget(conn, category_id, "", current_month)


def parse_amount(text: str) -> int | None:
    """"1,200.50" -> 120050 cents; "" or 0 -> None (no budget)."""
    text = text.strip().replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        cents = money.to_cents(text)
    except ValueError:
        raise BudgetError("Enter an amount like 250 or 12.50.") from None
    if cents < 0:
        raise BudgetError("Enter an amount like 250 or 12.50.")
    return cents or None
