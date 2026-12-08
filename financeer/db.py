"""SQLite access and schema migrations.

The schema lives in plain SQL files in `financeer/migrations/`, named
`0001_something.sql`, `0002_something_else.sql`, ... Each file runs once, in
order. SQLite's built-in `PRAGMA user_version` records the number of the last
file applied, so starting the app on an existing database applies only the
new files. To change the schema, add a new file; never edit an applied one.

Money is stored as whole cents in INTEGER columns, never as floating point.
"""
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database. Rows can be read by column name: row["amount_cents"]."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(db_path: Path) -> None:
    """Create the database file if needed and apply any new migration files."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        current = conn.execute("PRAGMA user_version").fetchone()[0]
        for number, sql_file in _migration_files():
            if number <= current:
                continue
            # One transaction per file: a broken file leaves the database as it was.
            conn.executescript(
                f"BEGIN;\n{sql_file.read_text()}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
    finally:
        conn.close()


def _migration_files() -> list[tuple[int, Path]]:
    files = [(int(p.name.split("_", 1)[0]), p) for p in MIGRATIONS_DIR.glob("*.sql")]
    return sorted(files)
