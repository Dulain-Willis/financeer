"""Connection: the one bank connection and which Plaid access token is in effect.

A token in the environment (PLAID_ACCESS_TOKEN) always wins over the one
stored in the database: it reuses an existing connection, so the owner never
spends a Plaid connection slot. Without one, the Connect flow stores a token
in the database: Plaid Link runs in the browser, then the app swaps the
public token Link hands back for an access token.

Plaid allows only a limited number of connections, and slots are never given
back. So a brand-new connection needs `confirm_new_slot` once one exists, and
is refused while the environment provides the token (it would never be used).
When Plaid says the bank login expired, `login_required` is set and every
page shows a Reconnect banner; Reconnect opens Plaid Link in update mode on
the same connection, which uses no new slot.

Tokens are never returned to pages or written to logs: this module hands the
web layer a `ConnectionStatus`, which holds no token.
"""
import sqlite3
from dataclasses import dataclass

from financeer import db
from financeer.plaid_adapter import LOGIN_REQUIRED, PlaidAdapter, PlaidError


class ConnectionRefused(Exception):
    """The request would waste a Plaid slot or has nothing to act on. The message says why."""


@dataclass(frozen=True)
class ConnectionStatus:
    connected: bool
    from_environment: bool  # the token in effect comes from PLAID_ACCESS_TOKEN
    institution_name: str | None
    login_required: bool
    last_synced_at: str | None
    last_sync_error: str | None


def access_token(conn: sqlite3.Connection, env_token: str) -> str:
    """The token in effect: the environment's, else the stored one, else ""."""
    return env_token or _row(conn)["access_token"] or ""


def status(conn: sqlite3.Connection, env_token: str) -> ConnectionStatus:
    row = _row(conn)
    return ConnectionStatus(
        connected=bool(access_token(conn, env_token)),
        from_environment=bool(env_token),
        institution_name=row["institution_name"],
        login_required=bool(row["login_required"]),
        last_synced_at=row["last_synced_at"],
        last_sync_error=row["last_sync_error"],
    )


def create_link_token(conn: sqlite3.Connection, plaid: PlaidAdapter, env_token: str, mode: str,
                      redirect_uri: str = "", confirm_new_slot: bool = False) -> str:
    """A link token for Plaid Link. mode "new" = a new connection, "update" = Reconnect."""
    token = access_token(conn, env_token)
    redirect_uri = redirect_uri or None
    if mode == "update":
        if not token:
            raise ConnectionRefused("There is no connection to reconnect yet. Connect a bank first.")
        return plaid.create_link_token(access_token=token, redirect_uri=redirect_uri)
    if mode != "new":
        raise ConnectionRefused(f"Unknown mode {mode!r}.")
    if env_token:
        raise ConnectionRefused("The app uses the access token from the environment (PLAID_ACCESS_TOKEN). "
                                "Remove it from the environment before connecting a different bank.")
    if token and not confirm_new_slot:
        raise ConnectionRefused("A bank is already connected. A new connection uses a Plaid slot; "
                                "confirm that first, or use Reconnect.")
    return plaid.create_link_token(redirect_uri=redirect_uri)


def store_new_connection(conn: sqlite3.Connection, plaid: PlaidAdapter, env_token: str,
                         public_token: str) -> None:
    """Swap Plaid Link's public token for an access token and store it.

    The new connection syncs from the start, so the old cursor is dropped
    and the next sync is marked as the first one after a brand-new connection
    (see sync: it matches the re-sent history to the transactions already here).
    """
    if env_token:
        raise ConnectionRefused("The app uses the access token from the environment (PLAID_ACCESS_TOKEN).")
    token = plaid.exchange_public_token(public_token)
    with db.transaction(conn):
        conn.execute(
            "UPDATE connection SET access_token = ?, sync_cursor = '', last_sync_error = NULL, "
            "login_required = 0, institution_name = NULL, new_connection = 1",
            (token,),
        )
    check_with_plaid(conn, plaid, env_token)


def mark_reconnected(conn: sqlite3.Connection) -> None:
    """Update mode finished: the owner signed in again. The token itself is unchanged."""
    with db.transaction(conn):
        conn.execute("UPDATE connection SET login_required = 0")


def mark_login_required(conn: sqlite3.Connection, required: bool) -> None:
    with db.transaction(conn):
        conn.execute("UPDATE connection SET login_required = ?", (int(required),))


def check_with_plaid(conn: sqlite3.Connection, plaid: PlaidAdapter, env_token: str) -> None:
    """Ask Plaid for the bank's name and whether the login expired.

    Best effort: if Plaid can't be reached, the stored status stays as it was.
    """
    token = access_token(conn, env_token)
    if not token:
        return
    try:
        item = plaid.get_item(token)
    except PlaidError as error:
        if error.error_code == LOGIN_REQUIRED:
            mark_login_required(conn, True)
        return
    with db.transaction(conn):
        conn.execute("UPDATE connection SET institution_name = coalesce(?, institution_name), login_required = ?",
                     (item.institution_name, int(item.error_code == LOGIN_REQUIRED)))


def _row(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM connection").fetchone()
