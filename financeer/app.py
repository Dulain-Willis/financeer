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
from urllib.parse import urlencode, urlparse

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from financeer import (app_settings, budget, categorization, change_history, connection, daily, db, funds, money, months,
                       sync, transactions)
from financeer.categorization import CategoryError, NotFound
from financeer.plaid_adapter import PlaidAdapter, PlaidError

PACKAGE_DIR = Path(__file__).parent


def connection_context(request: Request) -> dict:
    """Every page gets the connection status, for the Reconnect banner."""
    with closing(db.connect(request.app.state.db_path)) as conn:
        return {"connection": connection.status(conn, request.app.state.env_token)}


def notices_context(request: Request) -> dict:
    """Every page gets the Funds notices, for the banners under the navbar
    (_notices.html). Worked out only when a template asks, so fragments don't pay."""
    def open_notices() -> list[funds.Notice]:
        with closing(db.connect(request.app.state.db_path)) as conn:
            funds.watch_available(conn)  # Available seen at or above $0 ends a "Leave it"
            return funds.notices(conn)
    return {"open_notices": open_notices}


def layout_context(request: Request) -> dict:
    """Every page and fragment can ask for the Funds layout setting (`funds_layout()`:
    "table" or "cards"), so the Funds page, its swapped-in list and the Budget page
    pick the same one. Read only when a template asks, so other renders don't pay."""
    def funds_layout() -> str:
        with closing(db.connect(request.app.state.db_path)) as conn:
            return app_settings.funds_layout(conn)
    return {"funds_layout": funds_layout}


templates = Jinja2Templates(directory=PACKAGE_DIR / "templates",
                            context_processors=[connection_context, notices_context, layout_context])


def back_to_referer(request: Request) -> str:
    """The page a plain form post came from (same site only: just its path and query)."""
    referer = urlparse(request.headers.get("Referer", ""))
    return (referer.path or "/") + (f"?{referer.query}" if referer.query else "")


class LinkTokenRequest(BaseModel):
    mode: str  # "new" (a new connection) or "update" (Reconnect)
    confirm_new_slot: bool = False


class ExchangeRequest(BaseModel):
    public_token: str


def refused(message: str, status_code: int = 409) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status_code)


def plaid_failed(error: PlaidError) -> JSONResponse:
    return refused(sync.plaid_error_message(error), 502)


def is_htmx(request: Request) -> bool:
    """The request came from htmx (a partial update), not a plain form post."""
    return request.headers.get("HX-Request") == "true"


def change_message(made: change_history.Made) -> str:
    """The toast after a category change."""
    if made.kind == change_history.BULK:
        return f"{made.category_name} applied to {made.transactions} transaction{'' if made.transactions == 1 else 's'}"
    return f"{made.category_name} set on {made.transaction_name}"


def undo_message(skipped: int) -> str:
    if not skipped:
        return "Change undone"
    were = "1 transaction was" if skipped == 1 else f"{skipped} transactions were"
    return f"Change undone. {were} left as {'it is' if skipped == 1 else 'they are'}: changed since."


def short_date(iso_date: str) -> str:
    """'2026-11-03' -> 'Nov 3'."""
    day = date.fromisoformat(iso_date)
    return f"{day:%b} {day.day}"


def sync_time(iso_time: str) -> str:
    """'2026-12-07T09:05:00' -> 'Dec 7, 9:05 AM'."""
    moment = datetime.fromisoformat(iso_time)
    return f"{moment:%b} {moment.day}, {moment.hour % 12 or 12}:{moment:%M %p}"


templates.env.filters.update(money=money.signed, dollars=money.unsigned, input_dollars=money.for_input,
                             short_date=short_date, sync_time=sync_time)


class RevalidatedStaticFiles(StaticFiles):
    """Static files the browser must check before reusing (an unchanged file is a 304),
    so a deploy's new app.js and app.css reach browsers that already have the old ones."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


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

    # Behind a TLS-terminating proxy the app sees plain HTTP, so any absolute URL it built
    # would start with http:// (mixed content). It only emits root-relative URLs; the
    # router's trailing-slash redirect is absolute, so it is off.
    app = FastAPI(title="financeer", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan, redirect_slashes=False)
    app.state.db_path = db_path
    app.state.plaid = plaid
    app.state.env_token = env_token
    app.mount("/static", RevalidatedStaticFiles(directory=PACKAGE_DIR / "static"), name="static")

    def current_month() -> str:
        return months.month_of(clock().date())

    def offered_and_shown(conn, month: str | None) -> tuple[list[months.Month], str]:
        """The month picker's months and the month to show: the one asked for
        if it is offered, else the default (the current month)."""
        offered = months.offered_months(transactions.history_start(conn), clock().date())
        return offered, months.shown_month(offered, month)

    @app.get("/", response_class=HTMLResponse)
    def budget_page(request: Request, month: str | None = None):
        """The home page: one month's spending against the Category budgets."""
        with closing(db.connect(db_path)) as conn:
            offered, month = offered_and_shown(conn, month)
            return templates.TemplateResponse(request, "budget.html", {
                "section": "budget", "months": offered, "month": month,
                "has_transactions": transactions.history_start(conn) is not None,
                "budget": budget.month_budget(conn, month),
                # Only today's balance is known, so past months show no Checking or Available.
                "balances": funds.balances(conn) if month == current_month() else None,
                "fund_months": funds.month_activity(conn, month),
                "past_month": month != current_month()})

    @app.exception_handler(NotFound)
    def not_found(request: Request, error: NotFound):
        return PlainTextResponse("Not found.", status_code=404)

    @app.exception_handler(CategoryError)
    def category_error(request: Request, error: CategoryError):
        # The message is shown to the owner next to what they typed.
        return PlainTextResponse(str(error), status_code=422)

    def transactions_context(conn, month: str | None, needs: bool) -> dict:
        offered, month = offered_and_shown(conn, month)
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
        if not is_htmx(request):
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
    def scope_step(request: Request, plaid_id: str, category_id: int | None = None, name: str | None = None,
                   type: str = categorization.SPENDING, group_id: str = "", new_group_name: str = ""):
        """"How should this apply?" before choosing `category_id` (or adding a
        category called `name`, of `type`, in group `group_id`). A new category
        that would be refused answers 422 with why. 204 when there is nothing
        to ask: the page then applies the choice to just this one."""
        with closing(db.connect(db_path)) as conn:
            step = categorization.scope_step(conn, plaid_id, category_id, name, type, group_id, new_group_name)
        if step is None:
            return Response(status_code=204)
        return templates.TemplateResponse(request, "_scope_step.html", {"step": step})

    def past_target_question(request: Request, question: funds.ChangePastTarget) -> Response:
        """A category change would take Funds past their targets: 409 with the
        over-target question (header Fund-Question: past-target); static/app.js
        shows it and posts the change again with past_target=fit or raise."""
        return templates.TemplateResponse(request, "_past_target_change.html", {"question": question},
                                          status_code=409, headers={"Fund-Question": "past-target"})

    @app.post("/transactions/{plaid_id}/category")
    def choose_category(request: Request, plaid_id: str, category_id: int = Form(),
                        scope: str = Form(categorization.ONE), overspend: str = Form(""),
                        past_target: str = Form(""), fund_answer: str = Form(""),
                        month: str | None = None, needs: bool = False):
        """Pick a category in a transaction's dropdown, for just this one or for all like it.
        A change that puts charges from earlier months in a Fund first answers 409 with
        the earlier-month question (header Fund-Question: earlier-month); its OK posts
        again with fund_answer=pay or label. Otherwise, one that would take a Fund below
        $0 first answers 409 with the overspend popup (Fund-Question: overspend); its OK
        posts again with overspend=ok. One that would take a Fund past its target answers
        409 with the over-target question (Fund-Question: past-target); its answer posts
        again with past_target."""
        with closing(db.connect(db_path)) as conn:
            try:
                made = change_history.choose_category(conn, plaid_id, category_id, scope, clock(),
                                                      overspend_ok=overspend == "ok", past_target=past_target,
                                                      fund_answer=fund_answer or None)
            except funds.EarlierMonth as asked:
                return templates.TemplateResponse(
                    request, "_earlier_month.html", {"dialog": asked.question}, status_code=409,
                    headers={"Fund-Question": "earlier-month"})
            except funds.Overspend as question:
                return templates.TemplateResponse(
                    request, "_fund_overspend.html",
                    {"preview": question.preview, "category_name": categorization.category(conn, category_id).name},
                    status_code=409, headers={"Fund-Question": "overspend"})
            except funds.ChangePastTarget as question:
                return past_target_question(request, question)
            return transactions_changed(request, conn, month, needs, change_message(made), made.change_id)

    @app.post("/transactions/{plaid_id}/new-category")
    def add_and_choose_category(request: Request, plaid_id: str, name: str = Form(""),
                                type: str = Form(categorization.SPENDING), group_id: str = Form(""),
                                new_group_name: str = Form(""), scope: str = Form(categorization.ONE),
                                past_target: str = Form(""), month: str | None = None, needs: bool = False):
        """"+ Add category" in a transaction's dropdown: add it and use it."""
        with closing(db.connect(db_path)) as conn:
            try:
                made = change_history.add_and_choose_category(conn, plaid_id, name, type, group_id,
                                                              new_group_name, scope, clock(), past_target)
            except funds.ChangePastTarget as question:
                return past_target_question(request, question)
            return transactions_changed(request, conn, month, needs, change_message(made), made.change_id)

    @app.post("/transactions/{plaid_id}/suggestion")
    def choose_suggestion(request: Request, plaid_id: str, past_target: str = Form(""),
                          month: str | None = None, needs: bool = False):
        """The one-click choice of Plaid's suggested category in the expanded row."""
        with closing(db.connect(db_path)) as conn:
            try:
                made = change_history.use_suggestion(conn, plaid_id, clock(), past_target)
            except funds.ChangePastTarget as question:
                return past_target_question(request, question)
            return transactions_changed(request, conn, month, needs, change_message(made), made.change_id)

    @app.post("/changes/{change_id}/undo")
    def undo_change(request: Request, change_id: int, month: str | None = None, needs: bool = False):
        """Undo in the toast or in the Recent changes list."""
        with closing(db.connect(db_path)) as conn:
            skipped = change_history.undo(conn, change_id, clock())
            return transactions_changed(request, conn, month, needs, undo_message(skipped), brief=not skipped)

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
            if not is_htmx(request):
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
        return RedirectResponse("/transactions" + list_query(month, False), status_code=303)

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
        htmx = is_htmx(request)
        if request.method == "POST" and not error and not htmx:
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
        return templates.TemplateResponse(request, fragment if htmx else "categories.html",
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
            return change_categories(request, conn, lambda: budget.add_category(
                conn, name, type, group_id, new_group_name, amount, current_month()))

    @app.post("/categories/{category_id}")
    def update_category(request: Request, category_id: int, name: str = Form(""),
                        type: str = Form(categorization.SPENDING), group_id: str = Form(""),
                        new_group_name: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: budget.update_category(
                conn, category_id, name, type, group_id, new_group_name, current_month()))

    @app.post("/categories/{category_id}/budget")
    def set_category_budget(request: Request, category_id: int, amount: str = Form("", alias="budget")):
        """The Monthly budget cell: applies from the current month onward."""
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: budget.set_category_budget(
                conn, category_id, amount, current_month()))

    @app.post("/categories/{category_id}/archive")
    def archive_category(request: Request, category_id: int):
        with closing(db.connect(db_path)) as conn:
            return change_categories(request, conn, lambda: categorization.archive_category(
                conn, category_id, current_month()))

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

    def funds_page(request: Request, conn, dialog: dict | None = None, toast: dict | None = None) -> Response:
        """The Funds page. After a change, HTMX gets only the list (and a toast).
        A refused change answers 422 with its dialog's form showing why (the whole
        page with that dialog open, for a plain form post).

        A contribution past its Fund target answers the over-target question the same way, with 200.
        A change that worked passes `toast`: HTMX gets the list and that toast, a plain form post
        goes back to the page.

        `dialog` is {"kind": "new" | "contribute" | "withdraw" | "settings", "error", "typed", "fund", "question"}."""
        dialog = dialog or {}
        context = {"section": "funds", "funds": funds.funds(conn), "archived": funds.archived_funds(conn),
                   "balances": funds.balances(conn),
                   "dialog": dialog, "error": dialog.get("error") if dialog.get("kind") == "new" else None,
                   "typed": dialog.get("typed", {})}
        if dialog.get("error") or dialog.get("question"):
            status = 422 if dialog.get("error") else 200
            if not is_htmx(request):
                return templates.TemplateResponse(request, "funds.html", context, status_code=status)
            fragment = {"new": "_new_fund_form.html", "settings": "_fund_settings_form.html"}.get(
                dialog["kind"], "_fund_entry_form.html")
            return templates.TemplateResponse(request, fragment, context, status_code=status)
        if toast:
            if not is_htmx(request):
                return RedirectResponse("/funds", status_code=303)
            # A dialog's form posted: the new list goes in its place on the page.
            return templates.TemplateResponse(request, "_funds_list.html", context, headers={
                "HX-Retarget": "#funds-list", "HX-Reswap": "innerHTML",
                "HX-Trigger": json.dumps({"showToast": toast, "fundSaved": True})})
        return templates.TemplateResponse(request, "funds.html", context)

    @app.get("/funds", response_class=HTMLResponse)
    def funds_list(request: Request):
        with closing(db.connect(db_path)) as conn:
            return funds_page(request, conn)

    @app.post("/funds")
    def create_fund(request: Request, name: str = Form(""), target: str = Form(""), monthly: str = Form(""),
                    start: str = Form("")):
        """The New fund dialog."""
        with closing(db.connect(db_path)) as conn:
            try:
                funds.create(conn, name, target, monthly, start, clock())
            except CategoryError as error:  # a FundError, or the name is taken
                return funds_page(request, conn, {"kind": "new", "error": str(error), "typed": {
                    "name": name, "target": target, "monthly": monthly, "start": start}})
            return funds_page(request, conn, toast={"message": f"Created {' '.join(name.split())}."})

    # "Cover from a fund" (the "Available is negative" banner's dialog_url, and the Budget page's
    # Available card): its dialog, loaded into base.html's #dialog, the hint under its
    # amounts, and its form. Not a notice answer: it stays offered after "Leave it".
    # Before /funds/{id}/{kind}, which would match /funds/cover/hint too.
    def typed_amounts(form) -> dict[int, str]:
        """The cover form's amounts: {fund id: as typed} from fields named fund-<id>."""
        return {int(name.removeprefix("fund-")): str(value) for name, value in form.multi_items()
                if name.startswith("fund-") and name.removeprefix("fund-").isdigit()}

    def cover_dialog(request: Request, conn, typed: dict[int, str] | None = None, error: str | None = None,
                     status_code: int = 200) -> Response:
        typed = typed or {}
        return templates.TemplateResponse(request, "_cover_dialog.html", {
            "cover": funds.cover_choices(conn), "typed": typed, "error": error,
            "after_cents": funds.cover_preview(conn, typed)}, status_code=status_code)

    @app.get("/funds/cover", response_class=HTMLResponse)
    def cover_from_a_fund_dialog(request: Request):
        with closing(db.connect(db_path)) as conn:
            return cover_dialog(request, conn)

    @app.post("/funds/cover/hint", response_class=HTMLResponse)
    async def cover_from_a_fund_hint(request: Request):
        typed = typed_amounts(await request.form())
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "_cover_after.html",
                                              {"after_cents": funds.cover_preview(conn, typed)})

    @app.post("/funds/cover")
    async def cover_from_a_fund(request: Request):
        """Money changed everywhere on the page, so HTMX reloads it; the toast shows after the reload."""
        typed = typed_amounts(await request.form())
        with closing(db.connect(db_path)) as conn:
            try:
                message = funds.cover(conn, typed, clock())
            except funds.FundError as error:
                return cover_dialog(request, conn, typed, str(error), status_code=422)
        if not is_htmx(request):
            return RedirectResponse("/", status_code=303)
        return reload_with_toast(message)

    # Settings (in each Fund's menu): its dialog, loaded into base.html's #dialog, and its form.
    # Before the Contribute/Withdraw routes, whose /funds/{id}/{kind} would match it too.
    @app.get("/funds/{fund_id}/settings", response_class=HTMLResponse)
    def fund_settings_dialog(request: Request, fund_id: int):
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "_fund_settings_form.html",
                                              {"dialog": {"kind": "settings", "fund": funds.fund(conn, fund_id)}})

    @app.post("/funds/{fund_id}/settings/hint", response_class=HTMLResponse)
    def fund_settings_hint(request: Request, fund_id: int, target: str = Form("")):
        """The warning under the target while it is typed: what saving would send back to Available."""
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "_fund_target_hint.html",
                                              {"back_cents": funds.target_preview(conn, fund_id, target)})

    @app.post("/funds/{fund_id}/settings")
    def fund_settings(request: Request, fund_id: int, name: str = Form(""), target: str = Form(""),
                      monthly: str = Form("")):
        with closing(db.connect(db_path)) as conn:
            try:
                message = funds.change_settings(conn, fund_id, name, target, monthly, clock())
            except CategoryError as error:  # a FundError, or the name is taken
                return funds_page(request, conn, {
                    "kind": "settings", "error": str(error), "fund": funds.fund(conn, fund_id),
                    "typed": {"name": name, "target": target, "monthly": monthly},
                    "back_cents": funds.target_preview(conn, fund_id, target)})
            return funds_page(request, conn, toast={"message": message})

    # Archive (in a Fund's Settings), Restore and Delete (Archived section; Delete also in Settings).
    # Before the Contribute/Withdraw routes, whose /funds/{id}/{kind} would match them too.
    @app.post("/funds/{fund_id}/archive")
    def archive_fund(request: Request, fund_id: int):
        with closing(db.connect(db_path)) as conn:
            message = funds.archive(conn, fund_id, clock())
            return funds_page(request, conn, toast={"message": message})

    @app.post("/funds/{fund_id}/restore")
    def restore_fund(request: Request, fund_id: int):
        with closing(db.connect(db_path)) as conn:
            message = funds.restore(conn, fund_id, clock())
            return funds_page(request, conn, toast={"message": message})

    @app.post("/funds/{fund_id}/delete")
    def delete_fund(request: Request, fund_id: int):
        """Delete is only offered for a Fund nothing uses; a refusal answers 409 saying why (as a toast)."""
        with closing(db.connect(db_path)) as conn:
            try:
                message = funds.delete(conn, fund_id)
            except funds.FundError as error:
                return PlainTextResponse(str(error), status_code=409,
                                         headers={"HX-Trigger": json.dumps({"showToast": {"message": str(error)}})})
            return funds_page(request, conn, toast={"message": message})

    # History (in each Fund's menu): read-only, loaded into base.html's #dialog. Before /funds/{id}/{kind} too.
    @app.get("/funds/{fund_id}/history", response_class=HTMLResponse)
    def fund_history(request: Request, fund_id: int):
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "_fund_history.html", {
                "fund": funds.fund(conn, fund_id), "lines": funds.history(conn, fund_id, clock()),
                "months": funds.HISTORY_MONTHS})

    # Contribute and Withdraw (a Fund contribution or Fund withdrawal): their dialog (loaded into
    # base.html's #dialog), and its form. `past_target` is the owner's answer to the over-target question.
    fund_entry_kinds = {
        "contribute": lambda conn, fund_id, amount, past_target: funds.contribute(
            conn, fund_id, amount, clock(), past_target or None),
        "withdraw": lambda conn, fund_id, amount, past_target: funds.withdraw(conn, fund_id, amount, clock()),
    }

    @app.get("/funds/{fund_id}/{kind}", response_class=HTMLResponse)
    def fund_entry_dialog(request: Request, fund_id: int, kind: str):
        if kind not in fund_entry_kinds:
            raise NotFound(kind)
        with closing(db.connect(db_path)) as conn:
            return templates.TemplateResponse(request, "_fund_entry_form.html", {
                "dialog": {"kind": kind, "fund": funds.fund(conn, fund_id)}, "balances": funds.balances(conn)})

    @app.post("/funds/{fund_id}/{kind}")
    def fund_entry(request: Request, fund_id: int, kind: str, amount: str = Form(""), past_target: str = Form("")):
        """`past_target` is the owner's answer to the over-target question (funds.FIT or funds.RAISE)."""
        make = fund_entry_kinds.get(kind)
        if make is None:
            raise NotFound(kind)
        with closing(db.connect(db_path)) as conn:
            try:
                made = make(conn, fund_id, amount, past_target)
            except funds.PastTarget as question:
                return funds_page(request, conn, {"kind": kind, "question": question, "typed": {"amount": amount},
                                                  "fund": question.fund})
            except funds.FundError as error:
                return funds_page(request, conn, {"kind": kind, "error": str(error), "typed": {"amount": amount},
                                                  "fund": funds.fund(conn, fund_id)})
            return funds_page(request, conn, toast={
                "message": made.message, "undo": f"/funds/entries/{made.entry_id}/undo", "undo_target": "funds-list"})

    @app.post("/funds/entries/{entry_id}/undo")
    def undo_fund_entry(request: Request, entry_id: int):
        """Undo in the toast right after a Fund contribution or Fund withdrawal."""
        with closing(db.connect(db_path)) as conn:
            try:
                message = funds.undo(conn, entry_id)
            except funds.FundError as error:
                return PlainTextResponse(str(error), status_code=409)
            return funds_page(request, conn, toast={"message": message, "brief": True})

    # The banners under the navbar (base.html includes _notices.html in #notices).
    @app.get("/notices", response_class=HTMLResponse)
    def notices_banners(request: Request):
        """The banners alone: #notices reloads them after every change that shows a toast."""
        return templates.TemplateResponse(request, "_notices.html", {})

    @app.post("/notices")
    def answer_notice(request: Request, kind: str = Form(""), key: str = Form(""), answer: str = Form("")):
        """A banner's button. HTMX gets the banners as they are now (and a toast);
        a plain form post goes back to the page it came from."""
        with closing(db.connect(db_path)) as conn:
            try:
                message, status = funds.answer_notice(conn, kind, key, answer, clock()), 200
            except funds.NoticeChanged as error:
                message, status = str(error), 422
        if not is_htmx(request):
            return RedirectResponse(back_to_referer(request), status_code=303)
        if status == 200 and funds.answer_moves_money(kind, answer):
            return reload_with_toast(message)  # e.g. a raised target: the page's numbers change too
        return templates.TemplateResponse(request, "_notices.html", {}, status_code=status, headers={
            "HX-Trigger": json.dumps({"showToast": {"message": message}})})

    # A banner's dialog (NoticeAnswer.dialog_url = /notices/{kind}/{key}), loaded into base.html's
    # #dialog, and its form. Each kind with a dialog: (its data from funds, its fragment).
    notice_dialogs = {
        funds.SHORT: (funds.short_split, "_short_dialog.html"),
        funds.EARLIER: (lambda conn, key, typed: funds.earlier_notice_question(conn, key, clock()),
                        "_earlier_month.html"),
    }

    def notice_dialog_page(request: Request, conn, kind: str, key: str, error: str = "",
                           typed: dict | None = None) -> Response:
        if kind not in notice_dialogs:
            raise NotFound(kind)
        build, fragment = notice_dialogs[kind]
        return templates.TemplateResponse(request, fragment, {
            "key": key, "dialog": build(conn, key, typed), "error": error}, status_code=422 if error else 200)

    def reload_with_toast(message: str, status: int = 200) -> Response:
        """A dialog's answer changed money: the page reloads, then shows the toast (static/app.js)."""
        return Response(status_code=status, headers={
            "HX-Reswap": "none", "HX-Trigger": json.dumps({"reloadWithToast": {"message": message}})})

    @app.get("/notices/{kind}/{key}", response_class=HTMLResponse)
    def notice_dialog(request: Request, kind: str, key: str):
        with closing(db.connect(db_path)) as conn:
            try:
                return notice_dialog_page(request, conn, kind, key)
            except funds.NoticeChanged as error:  # answered meanwhile (in another tab)
                return reload_with_toast(str(error), 422)

    @app.post("/notices/{kind}/{key}")
    async def answer_notice_dialog(request: Request, kind: str, key: str):
        """A banner's dialog posts `answer` and its other fields. A refused answer
        shows the dialog again, saying why; otherwise the page reloads with a toast."""
        fields = {name: value for name, value in (await request.form()).items() if isinstance(value, str)}
        with closing(db.connect(db_path)) as conn:
            try:
                message = funds.answer_notice(conn, kind, key, fields.get("answer", ""), clock(), fields)
            except funds.NoticeChanged as error:
                return reload_with_toast(str(error), 422)
            except funds.FundError as error:
                return notice_dialog_page(request, conn, kind, key, str(error), fields)
        if not is_htmx(request):
            return RedirectResponse(back_to_referer(request), status_code=303)
        return reload_with_toast(message)

    @app.get("/settings", response_class=HTMLResponse)
    def settings(request: Request, synced: int | None = None):
        with closing(db.connect(db_path)) as conn:
            connection.check_with_plaid(conn, plaid, env_token)  # bank name, expired login
        return templates.TemplateResponse(request, "settings.html", {"section": "settings", "synced": synced})

    @app.post("/settings/funds-layout")
    def set_funds_layout(request: Request, layout: str = Form("")):
        """Funds layout on Settings: Table or Cards, for the Funds page and the Budget
        Funds section. HTMX (the radio buttons save on change) gets a toast; a plain post
        goes back to Settings."""
        with closing(db.connect(db_path)) as conn:
            try:
                app_settings.set_funds_layout(conn, layout)
            except app_settings.SettingError as error:
                return PlainTextResponse(str(error), status_code=422)
        if is_htmx(request):
            return Response(status_code=204, headers={"HX-Trigger": json.dumps(
                {"showToast": {"message": "Funds now show as cards." if layout == app_settings.CARDS
                                else "Funds now show as a table."}})})
        return RedirectResponse("/settings", status_code=303)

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
            except PlaidError as error:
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
            except PlaidError as error:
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

    from financeer.config import load_config, local_clock
    from financeer.plaid_adapter import HttpPlaidAdapter

    config = load_config()
    plaid = HttpPlaidAdapter(config.plaid_client_id, config.plaid_secret, config.plaid_env)
    app = create_app(db_path=config.db_path, plaid=plaid, access_token=config.plaid_access_token,
                     clock=local_clock(config.time_zone), plaid_redirect_uri=config.plaid_redirect_uri,
                     daily_jobs_every=60)
    uvicorn.run(app, host=config.host, port=config.port)
