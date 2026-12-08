"""The web app: pages and their routes.

`create_app` builds the app from a database path and a Plaid adapter, so tests
can pass a temporary database and a fake Plaid. `main` is the `financeer`
command: it reads the config and serves the app with uvicorn.
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from financeer import db
from financeer.plaid_adapter import PlaidAdapter

PACKAGE_DIR = Path(__file__).parent

templates = Jinja2Templates(directory=PACKAGE_DIR / "templates")


def create_app(db_path: Path, plaid: PlaidAdapter) -> FastAPI:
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

    @app.get("/transactions", response_class=HTMLResponse)
    def transactions(request: Request):
        return page(request, "transactions.html", "transactions")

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
    app = create_app(db_path=config.db_path, plaid=plaid)
    uvicorn.run(app, host=config.host, port=config.port)
