"""Shared test fixtures.

Every test gets a fresh, empty SQLite file and a fake Plaid. Use `client` for
HTTP tests and `live_server` + `page` (+ `screenshot`) for browser checks.
"""
import os
import socket
import threading
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from financeer import app_settings, db
from financeer.app import create_app
from tests.fakes import FakePlaid

# Playwright's Chromium lives inside the project's .venv (installed with the
# same setting), not in a global cache.
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")

# Tests run on a fixed "now", so months and dates never depend on the real clock.
NOW = datetime(2026, 12, 15, 9, 30)
FAKE_ACCESS_TOKEN = "access-fake-token"

SCREENSHOTS = Path(__file__).resolve().parent.parent / "screenshots"


@pytest.fixture
def db_path(tmp_path):
    """A fresh, empty SQLite file for each test."""
    return tmp_path / "financeer.db"


@pytest.fixture
def fake_plaid():
    return FakePlaid()


@pytest.fixture
def funds_layout():
    """The Funds layout setting the app starts with. A Funds test module runs every test
    in both layouts by importing `both_funds_layouts`, which overrides it."""
    return app_settings.TABLE


@pytest.fixture(name="funds_layout", params=app_settings.FUNDS_LAYOUTS)
def both_funds_layouts(request):
    """Every test in the module that imports this runs once per Funds layout (table, cards)."""
    return request.param


def use_funds_layout(db_path: Path, layout: str) -> None:
    """Set the Funds layout in an app's database (after create_app has migrated it)."""
    with closing(db.connect(db_path)) as conn:
        app_settings.set_funds_layout(conn, layout)


@pytest.fixture
def app(db_path, fake_plaid, funds_layout):
    app = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                     clock=lambda: NOW)
    use_funds_layout(db_path, funds_layout)
    return app


@pytest.fixture
def client(app):
    """Calls the app over HTTP in-process: client.get("/transactions")."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def live_server(app):
    """Runs the app on a free local port in a background thread; yields its base URL."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("live server did not start")
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="session")
def browser():
    """One headless Chromium for the whole test run."""
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as e:
            pytest.fail(
                "Chromium could not start. If a system library is missing, the "
                "owner must install it once with: "
                "sudo .venv/bin/playwright install-deps chromium\n" + str(e)
            )
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    """A fresh browser page (own cookies and storage) for each test."""
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    yield page
    context.close()


@pytest.fixture
def screenshot(page, request):
    """screenshot("name") saves screenshots/<test name>-<name>.png (git-ignored)."""
    SCREENSHOTS.mkdir(exist_ok=True)

    def take(name: str) -> Path:
        path = SCREENSHOTS / f"{request.node.name}-{name}.png"
        page.screenshot(path=str(path), full_page=True)
        return path

    return take
