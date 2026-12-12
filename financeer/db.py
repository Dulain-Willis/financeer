"""SQLite access and schema migrations.

The schema lives in plain SQL files in `financeer/migrations/`, named
`0001_something.sql`, `0002_something_else.sql`, ... Each file runs once, in
order of its number. The `applied_migrations` table records the numbers
already applied, so starting the app on an existing database applies only the
new files, even a file whose number is lower than one applied earlier (numbers
may have gaps). To change the schema, add a new file; never edit an applied one.

Money is stored as whole cents in INTEGER columns, never as floating point.
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database. Rows can be read by column name: row["amount_cents"]."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """One database transaction: everything inside commits together, or none of
    it does. Nested uses join the outer one, so a module function that writes
    can be part of a bigger change (e.g. a category change and its change
    history record)."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN")
    try:
        yield
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def migrate(db_path: Path) -> None:
    """Create the database file if needed and apply any new migration files."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        applied = _applied_migrations(conn)
        # Foreign keys are off while a file runs, so a file can rebuild a table
        # (new table, copy, drop, rename: how SQLite changes a CHECK constraint)
        # without the drop deleting or nulling the rows that point at it. They
        # are checked before the file commits.
        conn.execute("PRAGMA foreign_keys = OFF")
        for number, sql_file in _migration_files():
            if number in applied:
                continue
            # One transaction per file: a broken file leaves the database as it was.
            before = _foreign_key_problems(conn)
            conn.executescript(f"BEGIN;\n{sql_file.read_text()}\n")
            broken = _foreign_key_problems(conn) - before
            if broken:
                conn.rollback()
                raise RuntimeError(f"migration {sql_file.name} breaks foreign keys: {sorted(broken)}")
            conn.execute("INSERT INTO applied_migrations (number) VALUES (?)", (number,))
            conn.commit()
    finally:
        conn.close()


def _foreign_key_problems(conn: sqlite3.Connection) -> set[tuple]:
    """Rows pointing at a row that does not exist (only new ones stop a migration)."""
    return {tuple(r) for r in conn.execute("PRAGMA foreign_key_check")}


def _applied_migrations(conn: sqlite3.Connection) -> set[int]:
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS applied_migrations (number INTEGER PRIMARY KEY)")
        applied = {r["number"] for r in conn.execute("SELECT number FROM applied_migrations")}
        # Databases made before this table existed recorded only the last number
        # applied, in PRAGMA user_version; every file up to it had been applied.
        last = conn.execute("PRAGMA user_version").fetchone()[0]
        if last and not applied:
            applied = {n for n, _ in _migration_files() if n <= last}
            conn.executemany("INSERT INTO applied_migrations (number) VALUES (?)", [(n,) for n in applied])
    return applied


def _migration_files() -> list[tuple[int, Path]]:
    files = [(int(p.name.split("_", 1)[0]), p) for p in MIGRATIONS_DIR.glob("*.sql")]
    return sorted(files)
