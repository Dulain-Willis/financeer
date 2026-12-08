"""The web app: pages and their routes.

`create_app` builds the app from a database path and a Plaid adapter, so tests
can pass a temporary database and a fake Plaid. `clock` gives the current time
(tests pass a fixed one). `main` is the `financeer`
command: it reads the config and serves the app with uvicorn.
"""
import asyncio
from contextlib import asynccontextmanager, closing, suppress
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from financeer import daily, db, months, sync, transactions
from financeer.plaid_adapter import PlaidAdapter

PACKAGE_DIR = Path(__file__).parent

templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")


def money(cents: int) -> str:
    """1234 -> '+$12.34' (money in), -285000 -> '-$2,850.00' (money out)."""
    sign = "+" if cents > 0 else "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


def short_date(iso_date: str) -> str:
    """'2026-11-03' -> 'Nov 3'."""
    day = date.fromisoformat(iso_date)
    return f"{day:%b} {day.day}"


def sync_time(iso_time: str) -> str:
    """'2026-12-07T09:05:00' -> 'Dec 7, 9:05 AM'."""
    moment = datetime.fromisoformat(iso_time)
    return f"{moment:%b} {moment.day}, {moment.hour % 12 or 12}:{moment:%M %p}"


templates.env.filters.update(money=money, short_date=short_date, sync_time=sync_time)


def create_app(db_path: Path, plaid: PlaidAdapter, access_token: str = "",
               clock: Callable[[], datetime] = datetime.now,
               daily_jobs_every: float | None = None) -> FastAPI:
    """`access_token` is the Plaid access token from the environment ("" if none).

    With `daily_jobs_every` (seconds), the running app checks that often for a
    due daily sync and backup (see financeer/daily.py). Backups go in a
    `backups` folder next to the database. Off by default, so tests only get
    them when they ask.
    """
    db.migrate(db_path)
    jobs = daily.DailyJobs(db_path, db_path.parent / "backups", plaid, access_token, clock)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if daily_jobs_every is None:
            yield
            return
        task = asyncio.create_task(daily.run_forever(jobs, daily_jobs_every))
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    app = FastAPI(title="financeer", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.db_path = db_path
    app.state.plaid = plaid
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    def page(request: Request, template: str, section: str) -> HTMLResponse:
        # `section` tells the navigation which item to highlight.
        return templates.TemplateResponse(request, template, {"section": section})

    @app.get("/", response_class=HTMLResponse)
    def budget(request: Request):
        return page(request, "budget.html", "budget")

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions_page(request: Request, month: str | None = None):
        with closing(db.connect(db_path)) as conn:
            offered = months.offered_months(transactions.history_start(conn), clock().date())
            month = month or offered[0].value
            connection = conn.execute("SELECT * FROM connection").fetchone()
            return templates.TemplateResponse(request, "transactions.html", {
                "section": "transactions",
                "months": offered,
                "month": month,
                "transactions": transactions.transactions_in_month(conn, month),
                "last_synced_at": connection["last_synced_at"],
                "sync_error": connection["last_sync_error"],
            })

    @app.post("/sync")
    def sync_now(month: str | None = None):
        """The "Refresh now" button: sync, then show the Transactions page again."""
        with closing(db.connect(db_path)) as conn:
            sync.sync(conn, plaid, access_token, clock())
        target = f"/transactions?month={month}" if month else "/transactions"
        return RedirectResponse(target, status_code=303)

    @app.get("/categories", response_class=HTMLResponse)
    def categories(request: Request):
        return page(request, "categories.html", "categories")

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request):
        return page(request, "settings.html", "settings")

    return app


def main() -> None:
    """Start the app: `uv run financeer`."""
    import uvicorn

    from financeer.config import load_config
    from financeer.plaid_adapter import HttpPlaidAdapter

    config = load_config()
    plaid = HttpPlaidAdapter(config.plaid_client_id, config.plaid_secret, config.plaid_env)
    app = create_app(db_path=config.db_path, plaid=plaid, access_token=config.plaid_access_token,
                     daily_jobs_every=60)
    uvicorn.run(app, host=config.host, port=config.port)
