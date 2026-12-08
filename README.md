# financeer

Personal finance app: Plaid transactions, categories and a monthly budget.

## Run it

Needs [uv](https://docs.astral.sh/uv/). Put your Plaid keys in a `.env` file at
the project root (copy `.env_example`), then:

    uv run financeer

Open http://127.0.0.1:8000. The app opens on the Budget page.

The app has no login. Never expose it to the public internet.

Settings come from the environment; the `.env` file only fills in variables
that are not already set:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PLAID_CLIENT_ID`, `PLAID_SECRET` | | Your Plaid keys |
| `PLAID_ACCESS_TOKEN` | | An existing Plaid connection's token (optional) |
| `PLAID_ENV` | `production` | `production` or `sandbox` |
| `FINANCEER_DATA_DIR` | `data` | Folder for the SQLite database (git-ignored) |
| `FINANCEER_HOST`, `FINANCEER_PORT` | `127.0.0.1`, `8000` | Where the app listens |

## Code layout

    financeer/
      app.py            create_app(db_path, plaid): the pages and routes; main() starts the server
      config.py         settings from the environment and the .env file
      db.py             SQLite connection and migrations
      migrations/       schema changes as numbered plain-SQL files (0001_*.sql, 0002_*.sql, ...)
      plaid_adapter.py  the only code that talks to Plaid
      templates/        Jinja2 pages; base.html holds the navigation
      static/app.css    the app's own CSS on top of Bootstrap
    tests/
      conftest.py       fixtures: temp database, fake Plaid, HTTP client, live server, browser
      fakes.py          the fake Plaid adapter

Bootstrap 5, Bootstrap Icons and HTMX load from a CDN. There is no frontend build step.
Money is stored as whole cents in INTEGER columns, never as floating point.

## Development

Everything installs into the project's own `.venv`.

One-time setup:

    uv sync
    PLAYWRIGHT_BROWSERS_PATH=0 uv run playwright install chromium

Run the whole test suite:

    uv run pytest

Every test gets a fresh temporary database and a fake Plaid; no test touches
the network or real data. HTTP tests use the `client` fixture; browser checks
use `live_server`, `page` and `screenshot`. Browser-check screenshots go to
`screenshots/`, which is git-ignored.
If Chromium fails to start for a missing system library, the test says so and
names the one command to run (`sudo .venv/bin/playwright install-deps chromium`).
