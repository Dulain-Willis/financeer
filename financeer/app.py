"""The web app: pages and their routes.

`create_app` builds the app from a database path and a Plaid adapter, so tests
can pass a temporary database and a fake Plaid. `clock` gives the current time
(tests pass a fixed one). `main` is the `financeer`
command: it reads the config and serves the app with uvicorn.
"""
import json
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from financeer import categorization, db, months, sync, transactions
from financeer.categorization import CategoryError, NotFound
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
               clock: Callable[[], datetime] = datetime.now) -> FastAPI:
    """`access_token` is the Plaid access token from the environment ("" if none)."""
    db.migrate(db_path)

    app = FastAPI(title="financeer", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db_path = db_path
    app.state.plaid = plaid
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    def page(request: Request, template: str, section: str) -> HTMLResponse:
        # `section` tells the navigation which item to highlight.
        return templates.TemplateResponse(request, template, {"section": section})

    @app.get("/", response_class=HTMLResponse)
    def budget(request: Request):
        return page(request, "budget.html", "budget")

    @app.exception_handler(NotFound)
    def not_found(request: Request, error: NotFound):
        return PlainTextResponse("Not found.", status_code=404)

    @app.exception_handler(CategoryError)
    def category_error(request: Request, error: CategoryError):
        # The message is shown to the owner next to what they typed.
        return PlainTextResponse(str(error), status_code=422)

    def transactions_context(conn, month: str | None, needs: bool) -> dict:
        offered = months.offered_months(transactions.history_start(conn), clock().date())
        month = month or offered[0].value
        connection = conn.execute("SELECT * FROM connection").fetchone()
        return {
            "section": "transactions",
            "months": offered,
            "month": month,
            "needs": needs,
            "needs_count": categorization.needs_category_count(conn, month),
            "transactions": transactions.transactions_in_month(conn, month, needs_category=needs),
            # The category dropdown's contents, read by static/app.js.
            "picker_data": {"sections": [asdict(s) for s in categorization.picker_sections(conn)],
                            "groups": [asdict(g) for g in categorization.groups(conn)]},
            "last_synced_at": connection["last_synced_at"],
            "sync_error": connection["last_sync_error"],
        }

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions_page(request: Request, month: str | None = None, needs: bool = False):
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "transactions.html",
                                              transactions_context(conn, month, needs))

    def transactions_changed(request: Request, conn, month: str | None, needs: bool, message: str) -> Response:
        """After a change on the Transactions page: HTMX gets the updated list and
        a toast; a plain form post goes back to the page."""
        if request.headers.get("HX-Request") != "true":
            query = {k: v for k, v in (("month", month), ("needs", "1" if needs else None)) if v}
            return RedirectResponse("/transactions" + ("?" + urlencode(query) if query else ""), status_code=303)
        return templates.TemplateResponse(request, "_transactions_list.html",
                                          transactions_context(conn, month, needs),
                                          headers={"HX-Trigger": json.dumps({"showToast": {"message": message}})})

    @app.post("/transactions/{plaid_id}/category")
    def choose_category(request: Request, plaid_id: str, category_id: int = Form(),
                        month: str | None = None, needs: bool = False):
        """Pick a category in a transaction's dropdown."""
        with closing(db.connect(db_path)) as conn:
            name = categorization.set_category(conn, plaid_id, category_id)
            message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message)

    @app.post("/transactions/{plaid_id}/new-category")
    def add_and_choose_category(request: Request, plaid_id: str, name: str = Form(""),
                                type: str = Form(categorization.SPENDING), group_id: str = Form(""),
                                month: str | None = None, needs: bool = False):
        """"+ Add category" in a transaction's dropdown: add it and use it."""
        with closing(db.connect(db_path)) as conn:
            name = categorization.set_new_category(conn, plaid_id, name, type, int(group_id) if group_id else None)
            message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message)

    @app.post("/transactions/{plaid_id}/suggestion")
    def choose_suggestion(request: Request, plaid_id: str, month: str | None = None, needs: bool = False):
        """The one-click choice of Plaid's suggested category in the expanded row."""
        with closing(db.connect(db_path)) as conn:
            name = categorization.use_suggestion(conn, plaid_id)
            message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message)

    @app.post("/transactions/{plaid_id}/note")
    def save_note(plaid_id: str, note: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            categorization.set_note(conn, plaid_id, note)
        return Response(headers={"HX-Trigger": json.dumps({"showToast": {"message": "Note saved"}})})

    @app.post("/sync")
    def sync_now(month: str | None = None):
        """The "Refresh now" button: sync, then show the Transactions page again."""
        with closing(db.connect(db_path)) as conn:
            sync.sync(conn, plaid, access_token, clock())
        target = f"/transactions?month={month}" if month else "/transactions"
        return RedirectResponse(target, status_code=303)

    def categories_page(request: Request, conn, error: str | None = None) -> Response:
        """The Categories tab. HTMX gets only the table; a plain form post that
        worked goes back to the page. A rejected change answers 422 and shows why."""
        is_htmx = request.headers.get("HX-Request") == "true"
        if request.method == "POST" and not error and not is_htmx:
            return RedirectResponse("/categories", status_code=303)
        context = {"section": "categories", "error": error,
                   "categories": categorization.categories(conn), "groups": categorization.groups(conn)}
        headers = {"HX-Trigger": json.dumps({"flashSaved": True})} if request.method == "POST" and not error else None
        return templates.TemplateResponse(request, "_categories_table.html" if is_htmx else "categories.html",
                                          context, status_code=422 if error else 200, headers=headers)

    @app.get("/categories", response_class=HTMLResponse)
    def categories(request: Request):
        with closing(db.connect(db_path)) as conn:
            return categories_page(request, conn)

    @app.post("/categories")
    def add_category(request: Request, name: str = Form(""), type: str = Form(categorization.SPENDING),
                     group_id: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            try:
                categorization.add_category(conn, name, type, int(group_id) if group_id else None)
            except CategoryError as error:
                return categories_page(request, conn, str(error))
            return categories_page(request, conn)

    @app.post("/categories/{category_id}")
    def update_category(request: Request, category_id: int, name: str = Form(""),
                        type: str = Form(categorization.SPENDING), group_id: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            try:
                categorization.update_category(conn, category_id, name, type, int(group_id) if group_id else None)
            except CategoryError as error:
                return categories_page(request, conn, str(error))
            return categories_page(request, conn)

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
    app = create_app(db_path=config.db_path, plaid=plaid, access_token=config.plaid_access_token)
    uvicorn.run(app, host=config.host, port=config.port)
