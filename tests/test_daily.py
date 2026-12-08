"""Daily jobs: the app syncs and backs up the database once a day by itself.

The app checks for due jobs every `daily_jobs_every` seconds (a tiny interval
here) against its clock, which these tests move forward by hand.
"""
import shutil
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN, NOW
from tests.html import rows

CHECK_EVERY = 0.01  # seconds between the app's checks for due jobs


class Clock:
    """A clock the test moves forward by hand."""

    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


def wait_until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for the daily jobs")
        time.sleep(CHECK_EVERY)


def settle():
    """Give the app time for many checks, to show that nothing more happens."""
    time.sleep(CHECK_EVERY * 20)


@pytest.fixture
def clock():
    return Clock(NOW)


@pytest.fixture
def daily_app(db_path, fake_plaid, clock):
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=clock, daily_jobs_every=CHECK_EVERY)


@pytest.fixture
def backups_dir(db_path):
    return db_path.parent / "backups"


def backups(backups_dir):
    return sorted(p.name for p in backups_dir.glob("*.db")) if backups_dir.exists() else []


def listed(client, month="2026-12"):
    return [r["id"] for r in rows(client.get(f"/transactions?month={month}").text)]


def test_the_app_syncs_once_a_day_without_a_click(daily_app, fake_plaid, clock):
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.34", name="CORNER CAFE")
    with TestClient(daily_app) as client:
        wait_until(lambda: len(fake_plaid.sync_calls) == 1)
        assert listed(client) == ["tx-cafe"]

        fake_plaid.add("tx-gum", date="2026-12-15", amount="1", name="GUM")
        clock.advance(hours=10)  # later the same day: no second sync
        settle()
        assert len(fake_plaid.sync_calls) == 1

        clock.advance(days=1)  # the next day
        wait_until(lambda: len(fake_plaid.sync_calls) == 2)
        assert listed(client) == ["tx-gum", "tx-cafe"]
        settle()
        assert len(fake_plaid.sync_calls) == 2


def test_no_daily_sync_when_already_synced_today(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        wait_until(lambda: len(fake_plaid.sync_calls) == 1)
    # The app restarts later the same day: today's sync is already done.
    clock.advance(hours=2)
    with TestClient(daily_app) as client:
        settle()
        assert client.get("/transactions").status_code == 200
    assert len(fake_plaid.sync_calls) == 1


def test_a_failed_daily_sync_keeps_the_data_and_shows_a_message(daily_app, fake_plaid, clock):
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.34", name="CORNER CAFE")
    with TestClient(daily_app) as client:
        wait_until(lambda: len(fake_plaid.sync_calls) == 1)

        fake_plaid.add("tx-gum", date="2026-12-15", amount="1", name="GUM")
        fake_plaid.fail_next_sync("ITEM_LOGIN_REQUIRED")
        clock.advance(days=1)
        wait_until(lambda: len(fake_plaid.sync_calls) == 2)

        page = client.get("/transactions?month=2026-12").text
        assert "The last sync failed." in page
        assert "Your bank login has expired." in page
        assert listed(client) == ["tx-cafe"]

        settle()  # a failed day is not retried until the next day
        assert len(fake_plaid.sync_calls) == 2
        clock.advance(days=1)
        wait_until(lambda: len(fake_plaid.sync_calls) == 3)
        assert listed(client) == ["tx-gum", "tx-cafe"]
        assert "The last sync failed." not in client.get("/transactions").text


def test_no_daily_sync_without_a_connected_bank(db_path, fake_plaid, clock, backups_dir):
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token="",
                     clock=clock, daily_jobs_every=CHECK_EVERY)
    with TestClient(app) as client:
        wait_until(lambda: backups(backups_dir))
        assert fake_plaid.sync_calls == []
        assert "The last sync failed." not in client.get("/transactions").text


def test_the_database_is_backed_up_once_a_day(daily_app, clock, backups_dir):
    with TestClient(daily_app):
        wait_until(lambda: backups(backups_dir) == ["financeer-2026-12-15.db"])
        clock.advance(hours=10)
        settle()
        assert backups(backups_dir) == ["financeer-2026-12-15.db"]
        clock.advance(days=1)
        wait_until(lambda: backups(backups_dir) == ["financeer-2026-12-15.db", "financeer-2026-12-16.db"])


def test_only_the_newest_14_backups_are_kept(daily_app, clock, backups_dir):
    with TestClient(daily_app):
        for day in range(20):
            wait_until(lambda: len(backups(backups_dir)) == min(day + 1, 14)
                       and backups(backups_dir)[-1] == f"financeer-{clock().date()}.db")
            clock.advance(days=1)
    kept = backups(backups_dir)
    assert len(kept) == 14
    assert kept[0] == "financeer-2026-12-21.db"  # the oldest 6 (Dec 15-20) are gone
    assert kept[-1] == "financeer-2027-01-03.db"


def test_a_backup_restored_over_the_database_brings_its_data_back(
        daily_app, db_path, fake_plaid, clock, backups_dir):
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.34", name="CORNER CAFE")
    with TestClient(daily_app):
        wait_until(lambda: backups(backups_dir))
    backup = backups_dir / backups(backups_dir)[0]

    fake_plaid.remove("tx-cafe")  # a later sync removes the transaction
    clock.advance(days=1)
    with TestClient(daily_app) as client:
        wait_until(lambda: len(fake_plaid.sync_calls) == 2)
        assert listed(client) == []

    # Restore: stop the app, copy the backup over the database file, start again.
    shutil.copyfile(backup, db_path)
    restarted = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                           clock=clock)
    with TestClient(restarted) as client:
        assert client.get("/").status_code == 200
        assert listed(client) == ["tx-cafe"]


def test_daily_sync_uses_a_token_stored_by_connect(db_path, fake_plaid, clock):
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token="",
                     clock=clock, daily_jobs_every=CHECK_EVERY)
    with TestClient(app) as client:
        client.post("/connect/link-token", json={"mode": "new"})
        client.post("/connect/exchange", json={"public_token": fake_plaid.next_public_token()})

        wait_until(lambda: len(fake_plaid.sync_calls) == 1)
        assert fake_plaid.sync_calls[0][0] == fake_plaid.issued_access_tokens[0]
