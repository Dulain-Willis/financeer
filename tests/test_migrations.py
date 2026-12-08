"""Schema migrations apply each numbered file once, even when numbers arrive out of order."""
import sqlite3

from financeer import db


def write(folder, name, sql):
    (folder / name).write_text(sql)


def tables(db_path):
    conn = sqlite3.connect(db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    return names - {"applied_migrations"}


def test_a_lower_numbered_file_added_later_still_applies(tmp_path, monkeypatch):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    monkeypatch.setattr(db, "MIGRATIONS_DIR", migrations)
    db_path = tmp_path / "app.db"
    write(migrations, "0001_a.sql", "CREATE TABLE a (x);")
    write(migrations, "0004_d.sql", "CREATE TABLE d (x);")
    db.migrate(db_path)

    write(migrations, "0002_b.sql", "CREATE TABLE b (x);")
    db.migrate(db_path)
    db.migrate(db_path)  # nothing new: nothing runs twice

    assert tables(db_path) == {"a", "b", "d"}


def test_a_database_from_the_old_runner_keeps_its_applied_files(tmp_path, monkeypatch):
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    monkeypatch.setattr(db, "MIGRATIONS_DIR", migrations)
    db_path = tmp_path / "app.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("CREATE TABLE a (x); PRAGMA user_version = 1;")  # applied by the old runner
    conn.close()
    write(migrations, "0001_a.sql", "CREATE TABLE a (x);")
    write(migrations, "0002_b.sql", "CREATE TABLE b (x);")

    db.migrate(db_path)

    assert tables(db_path) == {"a", "b"}
