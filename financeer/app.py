"""The web app: pages and their routes.

`create_app` builds the app from a database path and a Plaid adapter, so tests
can pass a temporary database and a fake Plaid. `clock` gives the current time
(tests pass a fixed one). `main` is the `financeer`
command: it reads the config and serves the app with uvicorn.

Access tokens never reach a page: routes get a token only from the
Connection module, hand it straight to Plaid or Sync, and render a
`ConnectionStatus`, which holds none.
"""
import asyncio
import json
from contextlib import asynccontextmanager, closing, suppress
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from financeer import budget, categorization, change_history, connection, daily, db, months, sync, transactions
from financeer.categorization import CategoryError, NotFound
from financeer.plaid_adapter import PlaidAdapter, PlaidError

PACKAGE_DIR = Path(__file__).parent


def connection_context(request: Request) -> dict:
    """Every page gets the connection status, for the Reconnect banner."""
    with closing(db.connect(request.app.state.db_path)) as conn:
        return {"connection": connection.status(conn, request.app.state.env_token)}


templates = Jinja2Templates(directory=PACKAGE_DIR / "templates", context_processors=[connection_context])


class LinkTokenRequest(BaseModel):
    mode: str  # "new" (a new connection) or "update" (Reconnect)
    confirm_new_slot: bool = False


class ExchangeRequest(BaseModel):
    public_token: str


def refused(message: str, status_code: int = 409) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def plaid_failed(error: Exception) -> JSONResponse:
    if isinstance(error, PlaidError):
        return refused(f"Plaid returned an error ({error.error_code or 'unknown'}). Try again later.", 502)
    return refused("Could not reach Plaid. Check the internet connection and try again.", 502)


def money(cents: int) -> str:
    """1234 -> '+$12.34' (money in), -285000 -> '-$2,850.00' (money out)."""
    sign = "+" if cents > 0 else "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


def dollars(cents: int) -> str:
    """An amount with no direction sign: 145000 -> '$1,450.00'; below zero (more
    refunded than spent) -> '-$20.00'."""
    return money(cents).lstrip("+")


def short_date(iso_date: str) -> str:
    """'2026-11-03' -> 'Nov 3'."""
    day = date.fromisoformat(iso_date)
    return f"{day:%b} {day.day}"


def sync_time(iso_time: str) -> str:
    """'2026-12-07T09:05:00' -> 'Dec 7, 9:05 AM'."""
    moment = datetime.fromisoformat(iso_time)
    return f"{moment:%b} {moment.day}, {moment.hour % 12 or 12}:{moment:%M %p}"


templates.env.filters.update(money=money, dollars=dollars, short_date=short_date, sync_time=sync_time)


def create_app(db_path: Path, plaid: PlaidAdapter, access_token: str = "",
               clock: Callable[[], datetime] = datetime.now, plaid_redirect_uri: str = "",
               daily_jobs_every: float | None = None) -> FastAPI:
    """`access_token` is the Plaid access token from the environment ("" if none).

    It wins over a token stored by the Connect flow. `plaid_redirect_uri` is the
    app's HTTPS address + /oauth-return, for banks that sign in with OAuth.

    With `daily_jobs_every` (seconds), the running app checks that often for a
    due daily sync and backup (see financeer/daily.py). Backups go in a
    `backups` folder next to the database. Off by default, so tests only get
    them when they ask.
    """
    db.migrate(db_path)
    env_token = access_token
    jobs = daily.DailyJobs(db_path, db_path.parent / "backups", plaid, env_token, clock)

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
    app.state.env_token = env_token
    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    def current_month() -> str:
        return months.month_of(clock().date())

    @app.get("/", response_class=HTMLResponse)
    def budget_page(request: Request, month: str | None = None):
        """The home page: one month's spending against the Category budgets."""
        with closing(db.connect(db_path)) as conn:
            offered = months.offered_months(transactions.history_start(conn), clock().date())
            month = month or offered[0].value
            return templates.TemplateResponse(request, "budget.html", {
                "section": "budget", "months": offered, "month": month,
                "has_transactions": transactions.history_start(conn) is not None,
                "budget": budget.month_budget(conn, month)})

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
        status = connection.status(conn, env_token)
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
            "recent_changes": change_history.recent_changes(conn),
            "last_synced_at": status.last_synced_at,
            "sync_error": status.last_sync_error,
        }

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions_page(request: Request, month: str | None = None, needs: bool = False):
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "transactions.html",
                                              transactions_context(conn, month, needs))

    def list_query(month: str | None, needs: bool) -> str:
        query = {k: v for k, v in (("month", month), ("needs", "1" if needs else None)) if v}
        return "?" + urlencode(query) if query else ""

    def transactions_changed(request: Request, conn, month: str | None, needs: bool, message: str,
                             change_id: int | None = None, brief: bool = False) -> Response:
        """After a change on the Transactions page: HTMX gets the updated list and
        a toast (with Undo for a recorded change); a plain form post goes back to the page."""
        if request.headers.get("HX-Request") != "true":
            return RedirectResponse("/transactions" + list_query(month, needs), status_code=303)
        toast = {"message": message}
        if change_id is not None:
            toast["undo"] = f"/changes/{change_id}/undo" + list_query(month, needs)
        if brief:
            toast["brief"] = True
        return templates.TemplateResponse(request, "_transactions_list.html",
                                          transactions_context(conn, month, needs),
                                          headers={"HX-Trigger": json.dumps({"showToast": toast})})

    @app.get("/transactions/{plaid_id}/scope")
    def scope_step(request: Request, plaid_id: str, category_id: int | None = None, name: str | None = None):
        """"How should this apply?" before choosing `category_id` (or adding a
        category called `name`). 204 when nothing else would change: the page
        then applies the choice to just this one without asking."""
        with closing(db.connect(db_path)) as conn:
            step = categorization.scope_step(conn, plaid_id, category_id, name)
        if step is None:
            return Response(status_code=204)
        return templates.TemplateResponse(request, "_scope_step.html", {"step": step})

    def bulk_message(change: categorization.BulkChange) -> str:
        count = len(change.changed)
        return f"{change.category_name} applied to {count} transaction{'' if count == 1 else 's'}"

    @app.post("/transactions/{plaid_id}/category")
    def choose_category(request: Request, plaid_id: str, category_id: int = Form(),
                        scope: str = Form(categorization.ONE), month: str | None = None, needs: bool = False):
        """Pick a category in a transaction's dropdown, for just this one or for all like it."""
        with closing(db.connect(db_path)) as conn:
            if scope == categorization.ALL:
                change = categorization.apply_to_matching(conn, plaid_id, category_id)
                change_id = change_history.record_bulk(conn, change, clock())
                message = bulk_message(change)
            else:
                prior = change_history.prior_state(conn, plaid_id)
                name = categorization.set_category(conn, plaid_id, category_id)
                change_id = change_history.record_single(conn, prior, clock())
                message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message, change_id)

    @app.post("/transactions/{plaid_id}/new-category")
    def add_and_choose_category(request: Request, plaid_id: str, name: str = Form(""),
                                type: str = Form(categorization.SPENDING), group_id: str = Form(""),
                                new_group_name: str = Form(""), scope: str = Form(categorization.ONE),
                                month: str | None = None, needs: bool = False):
        """"+ Add category" in a transaction's dropdown: add it and use it."""
        with closing(db.connect(db_path)) as conn:
            group = categorization.chosen_group(conn, group_id, new_group_name) if type != categorization.INCOME else None
            if scope == categorization.ALL:
                change = categorization.apply_new_to_matching(conn, plaid_id, name, type, group)
                change_id = change_history.record_bulk(conn, change, clock())
                message = bulk_message(change)
            else:
                prior = change_history.prior_state(conn, plaid_id)
                name = categorization.set_new_category(conn, plaid_id, name, type, group)
                change_id = change_history.record_single(conn, prior, clock())
                message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message, change_id)

    @app.post("/transactions/{plaid_id}/suggestion")
    def choose_suggestion(request: Request, plaid_id: str, month: str | None = None, needs: bool = False):
        """The one-click choice of Plaid's suggested category in the expanded row."""
        with closing(db.connect(db_path)) as conn:
            prior = change_history.prior_state(conn, plaid_id)
            name = categorization.use_suggestion(conn, plaid_id)
            change_id = change_history.record_single(conn, prior, clock())
            message = f"{name} set on {transactions.display_name(conn, plaid_id)}"
            return transactions_changed(request, conn, month, needs, message, change_id)

    @app.post("/changes/{change_id}/undo")
    def undo_change(request: Request, change_id: int, month: str | None = None, needs: bool = False):
        """Undo in the toast or in the Recent changes list."""
        with closing(db.connect(db_path)) as conn:
            change_history.undo(conn, change_id, clock())
            return transactions_changed(request, conn, month, needs, "Change undone", brief=True)

    @app.post("/transactions/{plaid_id}/note")
    def save_note(plaid_id: str, note: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            categorization.set_note(conn, plaid_id, note)
        return Response(headers={"HX-Trigger": json.dumps({"showToast": {"message": "Note saved"}})})

    @app.post("/transactions/{plaid_id}/display-name")
    def save_display_name(request: Request, plaid_id: str, display_name: str = Form(""),
                          month: str | None = None, needs: bool = False):
        """The Display name field in the expanded row. Applies to every
        transaction with the key at once: no "How should this apply?" step."""
        with closing(db.connect(db_path)) as conn:
            categorization.set_display_name(conn, plaid_id, display_name)
            if request.headers.get("HX-Request") != "true":
                return transactions_changed(request, conn, month, needs, "")
            return templates.TemplateResponse(request, "_transactions_list.html",
                                              transactions_context(conn, month, needs))

    def sync_with_token_in_effect() -> sync.SyncResult:
        with closing(db.connect(db_path)) as conn:
            return sync.sync(conn, plaid, connection.access_token(conn, env_token), clock())

    @app.post("/sync")
    def sync_now(month: str | None = None):
        """The "Refresh now" button: sync, then show the Transactions page again."""
        sync_with_token_in_effect()
        target = f"/transactions?month={month}" if month else "/transactions"
        return RedirectResponse(target, status_code=303)

    # The Categories page's tabs: their address and the part of the page a change swaps in.
    category_tabs = {
        "categories": ("/categories", "_categories_table.html"),
        "groups": ("/categories/groups", "_groups_list.html"),
        "saved": ("/categories/saved", "_saved_categorizations.html"),
    }

    def categories_page(request: Request, conn, tab: str = "categories", error: str | None = None,
                        show_archived: bool = False) -> Response:
        """A tab of the Categories page. After a change, HTMX gets only that tab's
        content; a plain form post that worked goes back to the tab. A rejected
        change answers 422 and shows why."""
        address, fragment = category_tabs[tab]
        is_htmx = request.headers.get("HX-Request") == "true"
        if request.method == "POST" and not error and not is_htmx:
            return RedirectResponse(address, status_code=303)
        context = {"section": "categories", "tab": tab, "tabs": category_tabs, "error": error,
                   "show_archived": show_archived,
                   "categories": categorization.categories(conn), "groups": categorization.groups(conn),
                   "groups_with_counts": categorization.groups_with_counts(conn),
                   "archived": categorization.archived_categories(conn),
                   "in_use": categorization.categories_in_use(conn),
                   "saved_categorizations": categorization.saved_categorizations(conn),
                   "budgets": budget.category_budgets(conn, current_month()),
                   "current_month_label": f"{clock():%B %Y}"}
        headers = {"HX-Trigger": json.dumps({"flashSaved": True})} if request.method == "POST" and not error else None
        return templates.TemplateResponse(request, fragment if is_htmx else "categories.html",
                                          context, status_code=422 if error else 200, headers=headers)

    def change_categories(request: Request, conn, change: Callable[[], object], tab: str = "categories",
                          show_archived: bool = False) -> Response:
        try:
            change()
        except CategoryError as error:
            return categories_page(request, conn, tab, str(error), show_archived)
        return categories_page(request, conn, tab, show_archived=show_archived)

    @app.get("/categories", response_class=HTMLResponse)
    def categories(request: Request):
        with closing(db.connect(db_path)) as conn:
            return categories_page(request, conn)

    @app.get("/categories/groups", response_class=HTMLResponse)
    def groups_tab(request: Request):
        with closing(db.connect(db_path)) as conn:
            return categories_page(request, conn, "groups")

    @app.get("/categories/saved", response_class=HTMLResponse)
    def saved_categorizations_tab(request: Request):
        with closing(db.connect(db_path)) as conn:
            return categories_page(request, conn, "saved")

    @app.post("/categories")
    def add_category(request: Request, name: str = Form(""), type: str = Form(categorization.SPENDING),
                     group_id: str = Form(""), new_group_name: str = Form(""), amount: str = Form("", alias="budget")):
        with closing(db.connect(db_path)) as conn:
            def add():
                budget.parse_amount(amount)  # a bad amount adds nothing
                new_id = categorization.add_category(
                    conn, name, type, categorization.chosen_group(conn, group_id, new_group_name))
                budget.set_category_budget(conn, new_id, amount, current_month())
            return change_categories(request, conn, add)

    @app.post("/categories/{category_id}")
    def update_category(request: Request, category_id: int, name: str = Form(""),
                        type: str = Form(categorization.SPENDING), group_id: str = Form(""),
                        new_group_name: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            def update():
                categorization.update_category(
                    conn, category_id, name, type, categorization.chosen_group(conn, group_id, new_group_name))
                budget.clear_if_income(conn, category_id, current_month())
            return change_categories(request, conn, update)

    @app.post("/categories/{category_id}/budget")
    def set_category_budget(request: Request, category_id: int, amount: str = Form("", alias="budget")):
        """The Monthly budget cell: applies from the current month onward."""
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: budget.set_category_budget(
                conn, category_id, amount, current_month()))

    @app.post("/categories/{category_id}/archive")
    def archive_category(request: Request, category_id: int):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.archive_category(conn, category_id))

    @app.post("/categories/{category_id}/restore")
    def restore_category(request: Request, category_id: int):
        """Restore in the Archived list: the list stays open."""
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.restore_category(conn, category_id),
                                     show_archived=True)

    @app.post("/categories/{category_id}/delete")
    def delete_category(request: Request, category_id: int):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.delete_category(conn, category_id))

    @app.post("/groups")
    def add_group(request: Request, name: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.add_group(conn, name), "groups")

    @app.post("/groups/{group_id}")
    def rename_group(request: Request, group_id: int, name: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.rename_group(conn, group_id, name),
                                     "groups")

    @app.post("/groups/{group_id}/remove")
    def remove_group(request: Request, group_id: int):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.remove_group(conn, group_id), "groups")

    @app.post("/saved-categorizations/{saved_id}/delete")
    def delete_saved_categorization(request: Request, saved_id: int):
        """Delete on the Saved categorizations tab. Transactions keep their categories."""
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.delete_saved_categorization(conn, saved_id),
                                     "saved")

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request, synced: int | None = None):
        with closing(db.connect(db_path)) as conn:
            connection.check_with_plaid(conn, plaid, env_token)  # bank name, expired login
        return templates.TemplateResponse(request, "settings.html", {"section": "settings", "synced": synced})

    @app.post("/settings/refresh")
    def settings_refresh():
        """Refresh now on Settings: sync, then show Settings again."""
        result = sync_with_token_in_effect()
        target = "/settings" if result.error else f"/settings?synced={result.added}"
        return RedirectResponse(target, status_code=303)

    # --- the Connect flow, called by static/connect.js around Plaid Link ---

    @app.post("/connect/link-token")
    def link_token(body: LinkTokenRequest):
        with closing(db.connect(db_path)) as conn:
            try:
                token = connection.create_link_token(conn, plaid, env_token, body.mode, plaid_redirect_uri,
                                                     body.confirm_new_slot)
            except connection.ConnectionRefused as error:
                return refused(str(error))
            except (PlaidError, httpx.HTTPError) as error:
                return plaid_failed(error)
        return {"link_token": token, "mode": body.mode}

    @app.post("/connect/exchange")
    def exchange(body: ExchangeRequest):
        """Plaid Link finished a new connection: store its token."""
        with closing(db.connect(db_path)) as conn:
            try:
                connection.store_new_connection(conn, plaid, env_token, body.public_token)
            except connection.ConnectionRefused as error:
                return refused(str(error))
            except (PlaidError, httpx.HTTPError) as error:
                return plaid_failed(error)
        return {"connected": True}

    @app.post("/connect/reconnected")
    def reconnected():
        """Plaid Link finished update mode: the login works again, so sync."""
        with closing(db.connect(db_path)) as conn:
            connection.mark_reconnected(conn)
        result = sync_with_token_in_effect()
        return {"reconnected": True, "sync_error": result.error}

    @app.get("/oauth-return", response_class=HTMLResponse)
    def oauth_return(request: Request):
        """Where an OAuth bank sends the browser back to finish Plaid Link."""
        return templates.TemplateResponse(request, "oauth_return.html", {"section": "settings"})

    return app


def main() -> None:
    """Start the app: `uv run financeer`."""
    import uvicorn

    from financeer.config import load_config
    from financeer.plaid_adapter import HttpPlaidAdapter

    config = load_config()
    plaid = HttpPlaidAdapter(config.plaid_client_id, config.plaid_secret, config.plaid_env)
    app = create_app(db_path=config.db_path, plaid=plaid, access_token=config.plaid_access_token,
                     plaid_redirect_uri=config.plaid_redirect_uri, daily_jobs_every=60)
    uvicorn.run(app, host=config.host, port=config.port)
