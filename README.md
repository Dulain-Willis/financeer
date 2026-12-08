# financeer

Personal finance app: Plaid transactions, categories and a monthly budget.
It is a small self-hosted web app for one person, meant to run in a container
on a machine on your [Tailscale](https://tailscale.com/) tailnet.

> **Warning: the app has no login.** Anyone who can reach it can see and change
> your financial data. Your tailnet is the only access control. Never expose it
> to the public internet: no port forwarding, no public reverse proxy, no
> `tailscale funnel`.

## Your own Plaid keys

Each copy of the app uses its owner's own Plaid account; there are no shared
keys.

1. Sign up at [dashboard.plaid.com](https://dashboard.plaid.com/) and copy your
   client ID and secret from the Keys page.
2. Copy `.env_example` to `.env` at the project root and fill in
   `PLAID_CLIENT_ID` and `PLAID_SECRET`. Set `PLAID_ENV=sandbox` to try the app
   with Plaid's test bank first.
3. If you already have a Plaid access token for your bank, put it in
   `PLAID_ACCESS_TOKEN`; that reuses the connection instead of making a new
   one. A token in the environment always wins over one stored by the app.
4. Otherwise open Settings and press **Connect a bank**. Plaid Link opens in
   the browser; after you sign in to your bank, the app stores the access token
   in its database. A new connection uses one of Plaid's limited connection
   slots, which are never given back, so once connected the app hides Connect
   and puts a new connection behind a warning. When the bank login expires, a
   **Reconnect** banner signs you in again on the same connection (no new slot).
5. Banks that sign in with OAuth (Truist, for example) need a redirect URI: set
   `PLAID_REDIRECT_URI` to the app's HTTPS address plus `/oauth-return`
   (e.g. `https://<machine>.<tailnet>.ts.net/oauth-return`) and add the same
   address under Allowed redirect URIs in the Plaid dashboard.

`.env` is git-ignored and is never copied into the Docker image. Never commit
it or paste its values anywhere.

## Run it with Docker

Needs Docker with the compose plugin. From the project root, after creating
`.env` as above:

    docker compose up -d --build

Open http://127.0.0.1:8000. The app opens on the Budget page.

- The database and its backups live in `data/` on the host (mounted at
  `/data` in the container), so they survive rebuilding or recreating the
  container. The container creates `data/` on first start if it is missing.
  Back up that folder to keep your data.
- Once a day the app syncs with the bank and copies the database to
  `data/backups/financeer-YYYY-MM-DD.db`, keeping the newest 14. To restore
  one: stop the app (`docker compose down`), copy the backup over
  `data/financeer.db`, and start it again.
- The port is published on `127.0.0.1` only. Set `FINANCEER_PORT` in `.env`
  to use another host port.
- The app runs as user and group 1000. If your user has another id
  (`id -u`, `id -g`), set `FINANCEER_UID` and `FINANCEER_GID` in `.env` so the
  files in `data/` belong to you.
- After pulling new code, run `docker compose up -d --build` again.
  `docker compose logs -f` shows the app's output; `docker compose down`
  stops it (the data stays in `data/`).

Nothing is published to an image registry; you build the image yourself.

## HTTPS on your tailnet

On the machine running the container, with Tailscale installed and logged in,
and HTTPS certificates enabled for your tailnet (admin console, DNS page,
"HTTPS Certificates"):

    tailscale serve --bg 8000

(Use your `FINANCEER_PORT` instead of 8000 if you changed it.) The app is then at `https://<machine-name>.<your-tailnet>.ts.net` from any
device on your tailnet, and only from there. `tailscale serve status` shows
the address; `tailscale serve reset` turns it off. Do not use
`tailscale funnel`, which would put the app on the public internet.

## Run it without Docker

Needs [uv](https://docs.astral.sh/uv/). With `.env` filled in as above:

    uv run financeer

Open http://127.0.0.1:8000.

## Settings

Settings come from the environment; the `.env` file only fills in variables
that are not already set:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PLAID_CLIENT_ID`, `PLAID_SECRET` | | Your Plaid keys |
| `PLAID_ACCESS_TOKEN` | | An existing Plaid connection's token (optional) |
| `PLAID_ENV` | `production` | `production` or `sandbox` |
| `PLAID_REDIRECT_URI` | | `https://<app address>/oauth-return`, for banks that sign in with OAuth (optional) |
| `FINANCEER_DATA_DIR` | `data` | Folder for the SQLite database (git-ignored). Always `/data` in Docker |
| `FINANCEER_HOST`, `FINANCEER_PORT` | `127.0.0.1`, `8000` | Where the app listens. In Docker, `FINANCEER_PORT` is the host port |
| `FINANCEER_UID`, `FINANCEER_GID` | `1000` | Docker only: the user the container runs as |
| `TZ` | the machine's (`UTC` in Docker) | Your time zone, e.g. `America/New_York`: month boundaries and the daily sync's day follow it |

## Code layout

    financeer/
      app.py            create_app(db_path, plaid): the pages and routes; main() starts the server
      config.py         settings from the environment and the .env file
      db.py             SQLite connection and migrations
      migrations/       schema changes as numbered plain-SQL files (0001_*.sql, 0002_*.sql, ...)
      plaid_adapter.py  the only code that talks to Plaid
      money.py          exact dollars <-> whole cents, and how amounts are shown
      connection.py     the bank connection: which token is in effect, Connect, slots, Reconnect
      templates/        Jinja2 pages; base.html holds the navigation
      static/app.css    the app's own CSS on top of Bootstrap
      static/connect.js Plaid Link in the browser (Connect and Reconnect buttons)
    tests/
      conftest.py       fixtures: temp database, fake Plaid, HTTP client, live server, browser
      fakes.py          the fake Plaid adapter
    Dockerfile, compose.yaml, .dockerignore   the container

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
the network or real data. Tests go only through the app's HTTP interface (and
the `financeer` command); the one deliberate exception is
`tests/test_plaid_adapter.py`, which checks the real Plaid adapter's requests
at the Plaid edge, where the fake cannot. HTTP tests use the `client` fixture; browser checks
use `live_server`, `page` and `screenshot`. Browser-check screenshots go to
`screenshots/`, which is git-ignored.
If Chromium fails to start for a missing system library, the test says so and
names the one command to run (`sudo .venv/bin/playwright install-deps chromium`).

The Docker tests build the image and run containers from a copy of the project
with a fake `.env`. They are slow, so they only run when asked:

    FINANCEER_DOCKER_TESTS=1 uv run pytest tests/test_docker.py

## License

MIT. See [LICENSE](LICENSE).
