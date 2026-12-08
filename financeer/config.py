"""Settings read from the environment.

At startup the app also reads a `.env` file at the project root, if there is
one. A variable that is already set in the environment always wins over the
file, so `PLAID_ENV=sandbox uv run financeer` behaves as expected.
"""
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOTENV_PATH = PROJECT_ROOT / ".env"


@dataclass(frozen=True)
class Config:
    plaid_client_id: str
    plaid_secret: str
    plaid_access_token: str
    plaid_env: str
    plaid_redirect_uri: str  # https://<host>/oauth-return, for OAuth banks; "" = none
    data_dir: Path
    host: str
    port: int
    time_zone: str  # the owner's IANA time zone, e.g. America/New_York; "" = the machine's

    @property
    def db_path(self) -> Path:
        return self.data_dir / "financeer.db"


def load_dotenv(path: Path, environ=os.environ) -> None:
    """Copy KEY=VALUE lines from `path` into `environ`, never replacing a set variable."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        environ.setdefault(key, value)


def load_config(environ=os.environ, dotenv_path: Path = DOTENV_PATH) -> Config:
    """Read the config, after loading the dotenv file (if any) into `environ`."""
    load_dotenv(dotenv_path, environ)
    data_dir = Path(environ.get("FINANCEER_DATA_DIR", "data"))
    if not data_dir.is_absolute():
        data_dir = PROJECT_ROOT / data_dir
    return Config(
        plaid_client_id=environ.get("PLAID_CLIENT_ID", ""),
        plaid_secret=environ.get("PLAID_SECRET", ""),
        plaid_access_token=environ.get("PLAID_ACCESS_TOKEN", ""),
        plaid_env=environ.get("PLAID_ENV", "production"),
        plaid_redirect_uri=environ.get("PLAID_REDIRECT_URI", ""),
        data_dir=data_dir,
        host=environ.get("FINANCEER_HOST", "127.0.0.1"),
        port=int(environ.get("FINANCEER_PORT", "8000")),
        time_zone=environ.get("TZ", ""),
    )


def local_clock(time_zone: str) -> Callable[[], datetime]:
    """The app's clock: the current time in the owner's time zone, so months
    and the daily sync's day follow local time even where the machine runs
    on UTC (as a Docker container does). An unknown zone stops the app at start."""
    if not time_zone:
        return datetime.now
    zone = ZoneInfo(time_zone)
    return lambda: datetime.now(zone).replace(tzinfo=None)
