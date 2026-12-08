# financeer

Personal finance app: Plaid transactions, categories and a monthly budget.

## Development

Everything installs into the project's own `.venv` (needs [uv](https://docs.astral.sh/uv/)).

One-time setup:

    uv sync
    PLAYWRIGHT_BROWSERS_PATH=0 uv run playwright install chromium

Run the whole test suite:

    uv run pytest

Browser-check screenshots go to `screenshots/`, which is git-ignored.
If Chromium fails to start for a missing system library, the test says so and
names the one command to run (`sudo .venv/bin/playwright install-deps chromium`).
