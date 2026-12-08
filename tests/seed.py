"""Test setup that has no page or route yet.

Categorizing arrives with ticket #5; until then a test gives a transaction a
category or note here. Replace these with the real HTTP routes once they exist.
"""
from financeer import db


def categorize(db_path, plaid_id: str, category: str, note: str = "", individually: bool = True):
    conn = db.connect(db_path)
    with conn:
        conn.execute("INSERT OR IGNORE INTO categories (name, type) VALUES (?, 'spending')", (category,))
        conn.execute(
            "UPDATE transactions SET category_id = (SELECT id FROM categories WHERE name = ?),"
            " category_set_individually = ?, note = ? WHERE plaid_id = ?",
            (category, int(individually), note, plaid_id),
        )
    conn.close()
