"""Reading transactions for the Transactions page."""
import sqlite3
from dataclasses import dataclass

from financeer.categorization import SuggestionChoice, suggestion_choice


@dataclass(frozen=True)
class TransactionRow:
    plaid_id: str
    date: str
    name: str  # what the list shows: the key's display name, else the merchant name, else Plaid's description
    bank_name: str  # what the list would show without a display name
    display_name: str  # the key's display name, "" when it has none
    amount_cents: int  # positive = money in, negative = money out
    pending: bool
    category: str | None
    category_set_individually: bool
    from_saved_categorization: bool  # its category is the one its key's saved categorization gives
    note: str
    # Shown when the row is expanded; None means "hide this line".
    original_description: str
    matching_key: str
    key_from_merchant: bool
    others_with_key: int
    suggested_category: str | None
    suggestion: SuggestionChoice | None  # Plaid's suggestion as a one-click category choice
    payment_channel: str | None
    authorized_date: str | None  # only when it differs from `date`


def history_start(conn: sqlite3.Connection) -> str | None:
    """The date of the oldest synced transaction."""
    return conn.execute("SELECT MIN(date) AS start FROM transactions").fetchone()["start"]


def transactions_in_month(conn: sqlite3.Connection, month: str, needs_category: bool = False) -> list[TransactionRow]:
    """The month's transactions, newest first. `month` is "YYYY-MM".
    With `needs_category`, only posted transactions that have no category."""
    rows = conn.execute(
        """
        SELECT t.*, c.name AS category_name, d.name AS display_name,
               (SELECT COUNT(*) FROM transactions o
                WHERE o.matching_key = t.matching_key AND o.id != t.id) AS others_with_key,
               (t.category_set_individually = 0 AND EXISTS (
                   SELECT 1 FROM saved_categorizations s
                   WHERE s.matching_key = t.matching_key AND s.category_id = t.category_id)) AS from_saved
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        LEFT JOIN display_names d ON d.matching_key = t.matching_key
        WHERE substr(t.date, 1, 7) = ?
          AND (? = 0 OR (t.category_id IS NULL AND t.pending = 0))
        ORDER BY t.date DESC, t.id DESC
        """,
        (month, int(needs_category)),
    ).fetchall()
    return [
        TransactionRow(
            plaid_id=r["plaid_id"],
            date=r["date"],
            name=r["display_name"] or r["merchant_name"] or r["name"],
            bank_name=r["merchant_name"] or r["name"],
            display_name=r["display_name"] or "",
            amount_cents=r["amount_cents"],
            pending=bool(r["pending"]),
            category=r["category_name"],
            category_set_individually=bool(r["category_set_individually"]),
            from_saved_categorization=bool(r["from_saved"]),
            note=r["note"],
            original_description=r["original_description"] or r["name"],
            matching_key=r["matching_key"],
            key_from_merchant=bool(r["merchant_name"]),
            others_with_key=r["others_with_key"],
            suggested_category=suggested_category_label(r["suggested_category"],
                                                        r["suggested_category_detail"]),
            suggestion=suggestion_choice(conn, r["suggested_category"], r["suggested_category_detail"]),
            payment_channel=r["payment_channel"],
            authorized_date=(r["authorized_date"]
                             if r["authorized_date"] and r["authorized_date"] != r["date"] else None),
        )
        for r in rows
    ]


def suggested_category_label(primary: str | None, detailed: str | None) -> str | None:
    """FOOD_AND_DRINK, FOOD_AND_DRINK_FAST_FOOD -> 'Food and drink > Fast food'."""
    if not primary:
        return None
    label = _humanize(primary)
    if detailed and detailed.startswith(primary + "_"):
        label += " > " + _humanize(detailed.removeprefix(primary + "_"))
    return label


def _humanize(code: str) -> str:
    return code.replace("_", " ").lower().capitalize()


def display_name(conn: sqlite3.Connection, plaid_id: str) -> str:
    """The name the list shows for one transaction."""
    r = conn.execute(
        """
        SELECT COALESCE(d.name, t.merchant_name, t.name) AS shown FROM transactions t
        LEFT JOIN display_names d ON d.matching_key = t.matching_key WHERE t.plaid_id = ?
        """,
        (plaid_id,),
    ).fetchone()
    return r["shown"]
