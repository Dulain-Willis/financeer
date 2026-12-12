"""Daily jobs: sync with the bank and back up the database, once a day each.

The app checks every minute (see `run_forever`) whether a job is due on
today's date, by its clock:
- Sync is due when there was no successful sync today and none has been tried
  today. A failed one is not retried until the next day (or "Refresh now");
  its message shows on the Transactions page like any failed sync.
- Monthly fund contributions are due, after the sync, when this month's have
  not been handled yet (see funds.run_monthly), so they happen on the 1st, or
  as soon as the app is up again that month.
- Backup is due when there is no backup for today yet.
All checks survive a restart: they look at the database and the backups
folder, not only at memory.
"""
import asyncio
import logging
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from financeer import backup, connection, db, funds, sync
from financeer.plaid_adapter import PlaidAdapter

log = logging.getLogger(__name__)


class DailyJobs:
    def __init__(self, db_path: Path, backups_dir: Path, plaid: PlaidAdapter,
                 env_token: str, clock: Callable[[], datetime]):
        """`env_token` is the environment's access token ("" if none); the token
        in effect is decided by the Connection module at each run."""
        self.db_path = db_path
        self.backups_dir = backups_dir
        self.plaid = plaid
        self.env_token = env_token
        self.clock = clock
        self.sync_tried_on: date | None = None

    def run_due(self) -> None:
        """Run whichever jobs are due now. Sync first, so the monthly step sees today's
        Checking balance and the backup has today's data."""
        now = self.clock()
        today = now.date()
        if self._sync_due(today):
            self.sync_tried_on = today
            with closing(db.connect(self.db_path)) as conn:
                sync.sync(conn, self.plaid, connection.access_token(conn, self.env_token), now)
        with closing(db.connect(self.db_path)) as conn:
            funds.run_monthly(conn, now)
            funds.watch_available(conn)  # a "Leave it" lasts only until Available is back at or above $0
        if not backup.backed_up_on(self.backups_dir, today):
            backup.back_up(self.db_path, self.backups_dir, today)

    def _sync_due(self, today: date) -> bool:
        if self.sync_tried_on == today:
            return False
        with closing(db.connect(self.db_path)) as conn:
            if not connection.access_token(conn, self.env_token):
                return False
            last = conn.execute("SELECT last_synced_at FROM connection").fetchone()["last_synced_at"]
        return last is None or datetime.fromisoformat(last).date() < today


async def run_forever(jobs: DailyJobs, check_every: float) -> None:
    """Check for due jobs every `check_every` seconds until cancelled."""
    while True:
        try:
            # Sync and backup block (network, disk), so they run off the event loop.
            await asyncio.to_thread(jobs.run_due)
        except Exception:
            # Keep the schedule going; the next check tries again.
            log.exception("A daily job failed")
        await asyncio.sleep(check_every)
