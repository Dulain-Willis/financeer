"""Backup: a daily copy of the database, keeping the newest 14.

Each copy is a complete SQLite database named `financeer-YYYY-MM-DD.db`. It is
made with SQLite's online backup API, so it is consistent even while the app
is writing. To restore one, stop the app, copy it over the database file and
start the app again.
"""
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from financeer import db

KEEP = 14


def backup_path(backups_dir: Path, day: date) -> Path:
    return backups_dir / f"financeer-{day.isoformat()}.db"


def backed_up_on(backups_dir: Path, day: date) -> bool:
    return backup_path(backups_dir, day).exists()


def back_up(db_path: Path, backups_dir: Path, day: date) -> Path:
    """Copy the database to the backup for `day`, then delete all but the newest 14."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    target = backup_path(backups_dir, day)
    # Write to a temporary name first, so a crash never leaves a half-written backup.
    partial = target.with_suffix(".partial")
    with closing(db.connect(db_path)) as source, closing(sqlite3.connect(partial)) as copy:
        source.backup(copy)
    os.replace(partial, target)
    _delete_old(backups_dir)
    return target


def _delete_old(backups_dir: Path) -> None:
    # Names sort by date, oldest first.
    for old in sorted(backups_dir.glob("financeer-*.db"))[:-KEEP]:
        old.unlink()
