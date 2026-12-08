"""Reading transactions for the Transactions page."""
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class TransactionRow:
    plaid_id: str
    date: str
    name: str  # what the list shows: the merchant name, else Plaid's description
    amount_cents: int  # positive = money in, negative = money out
    pending: bool
    category: str | None
    note: str
    # Shown when the row is expanded; None means "hide this line".
    original_description: str
    matching_key: str
    key_from_merchant: bool
    others_with_key: int
    suggested_category: str | None
    payment_channel: str | None
    authorized_date: str | None  # only when it differs from `date`


def history_start(conn: sqlite3.Connection) -> str | None:
    """The date of the oldest synced transaction."""
    return conn.execute("SELECT MIN(date) AS start FROM transactions").fetchone()["start"]


def transactions_in_month(conn: sqlite3.Connection, month: str) -> list[TransactionRow]:
    """The month's transactions, newest first. `month` is "YYYY-MM"."""
    rows = conn.execute(
        """
        SELECT t.*, c.name AS category_name,
               (SELECT COUNT(*) FROM transactions o
                WHERE o.matching_key = t.matching_key AND o.id != t.id) AS others_with_key
        FROM transactions t
        LEFT JOIN categories c ON c.id = t.category_id
        WHERE substr(t.date, 1, 7) = ?
        ORDER BY t.date DESC, t.id DESC
        """,
        (month,),
    ).fetchall()
    return [
        TransactionRow(
            plaid_id=r["plaid_id"],
            date=r["date"],
            name=r["merchant_name"] or r["name"],
            amount_cents=r["amount_cents"],
            pending=bool(r["pending"]),
            category=r["category_name"],
            note=r["note"],
            original_description=r["original_description"] or r["name"],
            matching_key=r["matching_key"],
            key_from_merchant=bool(r["merchant_name"]),
            others_with_key=r["others_with_key"],
            suggested_category=suggested_category_label(r["suggested_category"],
                                                        r["suggested_category_detail"]),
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
