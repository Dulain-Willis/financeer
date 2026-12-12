"""App settings: the owner's choices on the Settings page, in the app_settings
key-value table. A setting nobody has chosen yet reads as its default.

Funds layout: how the Funds page and the Budget page's Funds section show
Funds, TABLE (the default) or CARDS.
"""
import sqlite3

from financeer import db

FUNDS_LAYOUT = "funds_layout"
TABLE, CARDS = "table", "cards"
FUNDS_LAYOUTS = (TABLE, CARDS)


class SettingError(ValueError):
    """A value the setting doesn't offer."""


def funds_layout(conn: sqlite3.Connection) -> str:
    found = conn.execute("SELECT value FROM app_settings WHERE key = ?", (FUNDS_LAYOUT,)).fetchone()
    return found["value"] if found and found["value"] in FUNDS_LAYOUTS else TABLE


def set_funds_layout(conn: sqlite3.Connection, layout: str) -> None:
    if layout not in FUNDS_LAYOUTS:
        raise SettingError(f"Funds layout is Table or Cards, not {layout!r}.")
    with db.transaction(conn):
        conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?)"
                     " ON CONFLICT (key) DO UPDATE SET value = excluded.value", (FUNDS_LAYOUT, layout))
