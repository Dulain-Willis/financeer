"""Upgrading: the app started on a database made by an older version keeps
working, and the owner's data survives.

An older database is built here the way that version did it: by running the
migration files it had, then holding the owner's data. That is the one place
a test writes SQL; everything after goes through the app.
"""
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.actions import category_id, set_category
from tests.conftest import FAKE_ACCESS_TOKEN, NOW
from tests.html import row, rows

MIGRATIONS = Path(__file__).resolve().parent.parent / "financeer" / "migrations"


def old_database(db_path: Path, numbers: list[int], recorded_as: str) -> None:
    """A database as an older app left it, after the migration files `numbers`.

    recorded_as "user_version": the first runner, which kept only the last
    number applied; "table": the runner that records each number applied.
    """
    conn = sqlite3.connect(db_path)
    for number in numbers:
        [sql_file] = MIGRATIONS.glob(f"{number:04d}_*.sql")
        conn.executescript(sql_file.read_text())
    if recorded_as == "user_version":
        conn.execute(f"PRAGMA user_version = {max(numbers)}")
    else:
        conn.execute("CREATE TABLE applied_migrations (number INTEGER PRIMARY KEY)")
        conn.executemany("INSERT INTO applied_migrations VALUES (?)", [(n,) for n in numbers])
    # The owner's data: one categorized transaction.
    conn.execute(
        "INSERT INTO transactions (plaid_id, date, amount_cents, name, pending, matching_key, category_id, "
        "category_set_individually, note) VALUES ('tx-old', '2026-12-02', -1234, 'CORNER CAFE', 0, "
        "'CORNER CAFE', (SELECT id FROM categories WHERE name = 'Dining out'), 1, 'kept')")
    conn.commit()
    conn.close()


def started(db_path, fake_plaid) -> TestClient:
    return TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                                 clock=lambda: NOW))


def test_a_database_from_the_first_version_is_upgraded_and_keeps_its_data(db_path, fake_plaid):
    old_database(db_path, [1, 2, 3], recorded_as="user_version")

    with started(db_path, fake_plaid) as client:
        fake_plaid.add("tx-new", date="2026-12-05", amount="4.50", name="CORNER CAFE",
                       merchant_name="Corner Cafe")
        client.post("/sync")
        kept = row(client.get("/transactions?month=2026-12").text, "tx-old")
        # Features whose tables came later work: saved categorizations, change history, budgets.
        applied = client.post("/transactions/tx-new/category", headers={"HX-Request": "true"},
                              data={"category_id": category_id(client, "Groceries"), "scope": "all"})
        budget = client.post(f"/categories/{category_id(client, 'Groceries')}/budget", data={"budget": "100"})

    assert (kept["category"], kept["note"], kept["amount"]) == ("Dining out", "kept", "-$12.34")
    assert applied.status_code == 200 and budget.status_code == 200


def test_a_file_numbered_lower_than_one_applied_earlier_still_applies(db_path, fake_plaid):
    """Parallel branches merge out of order: 0007 (saved categorizations) arrived after 0008 and 0009."""
    old_database(db_path, [1, 2, 3, 6], recorded_as="table")
    with sqlite3.connect(db_path) as conn:  # 0008 and 0009 applied before 0007 existed
        for number in (8, 9):
            [sql_file] = MIGRATIONS.glob(f"{number:04d}_*.sql")
            conn.executescript(sql_file.read_text())
            conn.execute("INSERT INTO applied_migrations VALUES (?)", (number,))
        # Change history from that version: setting Dining out on tx-old.
        conn.execute("INSERT INTO changes (id, kind, made_at, category_id, transaction_name, transaction_date) "
                     "VALUES (1, 'single', '2026-12-03T10:00:00', "
                     "(SELECT id FROM categories WHERE name = 'Dining out'), 'CORNER CAFE', '2026-12-02')")
        conn.execute("INSERT INTO change_prior_states VALUES (1, 'tx-old', NULL, 0)")

    with started(db_path, fake_plaid) as client:
        fake_plaid.add("tx-new", date="2026-12-05", amount="4.50", name="CORNER CAFE")
        client.post("/sync")
        set_category(client, "tx-new", "Groceries")
        applied = client.post("/transactions/tx-old/category", headers={"HX-Request": "true"},
                              data={"category_id": category_id(client, "Groceries"), "scope": "all"})
        listed = {r["id"]: r for r in rows(client.get("/transactions?month=2026-12").text)}
        saved = client.get("/categories/saved").text
        history = [r for r in rows(client.get("/transactions?month=2026-12").text) if r["id"] == "change-1"]

    assert applied.status_code == 200
    assert listed["tx-old"]["category"] == "Groceries"
    assert "CORNER CAFE" in saved
    assert history[0]["text"] == "Set Dining out on CORNER CAFE (Dec 2)"


def test_starting_twice_changes_nothing(db_path, fake_plaid):
    with started(db_path, fake_plaid) as client:
        set_up = client.post("/categories", data={"name": "Pets", "type": "spending", "group_id": ""})
    with started(db_path, fake_plaid) as client:
        names = [r.get("name") for r in rows(client.get("/categories").text)]

    assert set_up.status_code == 200
    assert names.count("Pets") == 1


def test_funds_arriving_keep_every_category_budget_transaction_and_change(db_path, fake_plaid):
    """Funds rebuild the categories table: nothing that points at a category is lost."""
    old_database(db_path, [1, 2, 3, 6, 7, 8, 9, 10], recorded_as="table")
    with sqlite3.connect(db_path) as conn:
        dining = conn.execute("SELECT id FROM categories WHERE name = 'Dining out'").fetchone()[0]
        conn.execute("INSERT INTO category_budgets (category_id, effective_from, amount_cents) "
                     "VALUES (?, '2026-11', 15000)", (dining,))
        conn.execute("INSERT INTO saved_categorizations (matching_key, category_id) VALUES ('CORNER CAFE', ?)",
                     (dining,))
        conn.execute("INSERT INTO changes (id, kind, made_at, category_id, category_name, transaction_name, "
                     "transaction_date) VALUES (1, 'single', '2026-12-03T10:00:00', ?, 'Dining out', "
                     "'CORNER CAFE', '2026-12-02')", (dining,))
        conn.execute("INSERT INTO change_prior_states VALUES (1, 'tx-old', NULL, 0)")
        conn.execute("UPDATE categories SET archived = 1, archived_from = '2026-12' WHERE name = 'Gifts'")
    with started(db_path, fake_plaid) as client:
        categories = {r["id"]: r for r in rows(client.get("/categories").text)}
        kept = row(client.get("/transactions?month=2026-12").text, "tx-old")
        history = row(client.get("/transactions?month=2026-12").text, "change-1")
        saved = client.get("/categories/saved").text
        budget = client.get("/?month=2026-12").text
        created = client.post("/funds", data={"name": "Car", "target": "1000"})

    assert [r["name"] for r in categories.values() if r["id"].startswith("category-")] == [
        "Paycheck", "Other income", "Rent", "Groceries", "Utilities", "Transportation", "Medical",
        "Dining out", "Shopping", "Entertainment"]  # Gifts is still archived
    assert categories[f"category-{dining}"]["budget"] == "150.00"
    assert (kept["category"], kept["note"]) == ("Dining out", "kept")
    assert history["text"] == "Set Dining out on CORNER CAFE (Dec 2)"
    assert "CORNER CAFE" in saved and "Dining out" in saved
    assert "$150.00" in budget
    assert created.status_code in (200, 303)
