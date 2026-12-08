"""Settings, seen from outside: the `financeer` command started with an
environment and a dotenv file at the project root (fake values only).

The app runs from a copy of the package in a temporary folder that plays the
project root, so its dotenv file is the test's, never the real one. No
access token is set, so the app never calls Plaid.
"""
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "financeer"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def project(tmp_path):
    """A project root holding a copy of the app; the test writes its dotenv file."""
    shutil.copytree(PACKAGE, tmp_path / "financeer", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


@pytest.fixture
def start(project):
    processes = []

    def run(environ: dict, port: int) -> str:
        env = {"PATH": "/usr/bin:/bin", "HOME": str(project), **environ}
        process = subprocess.Popen([sys.executable, "-c", "from financeer.app import main; main()"],
                                   cwd=project, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        processes.append(process)
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError("the app stopped: " + process.stderr.read().decode()[-2000:])
            try:
                httpx.get(base + "/", timeout=1)
                return base
            except httpx.HTTPError:
                time.sleep(0.1)
        raise AssertionError("the app did not start")

    yield run
    for process in processes:
        process.terminate()
        process.wait(timeout=10)


def write_dotenv(project: Path, text: str) -> None:
    (project / ".env").write_text(text)


def wait_for(path_glob, folder: Path) -> list[Path]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        found = sorted(folder.glob(path_glob))
        if found:
            return found
        time.sleep(0.1)
    return []


def test_the_dotenv_file_fills_in_settings_but_the_environment_wins(project, start):
    port = free_port()
    write_dotenv(project, "# a comment\n"
                          "FINANCEER_DATA_DIR=from-dotenv\n"
                          f'FINANCEER_PORT="{free_port()}"\n'  # loses to the environment
                          "PLAID_CLIENT_ID=fake-client-from-file\n")

    base = start({"FINANCEER_PORT": str(port)}, port)

    assert httpx.get(base + "/").status_code == 200
    assert (project / "from-dotenv" / "financeer.db").is_file()


def test_without_a_dotenv_file_the_data_lives_in_data(project, start):
    port = free_port()

    start({"FINANCEER_PORT": str(port)}, port)

    assert (project / "data" / "financeer.db").is_file()


def test_the_daily_backup_is_named_by_the_owners_local_date(project, start):
    """UTC+14 is always a day or more ahead of UTC-12, so the zone decides the date."""
    port = free_port()
    write_dotenv(project, "FINANCEER_DATA_DIR=data\n")

    start({"FINANCEER_PORT": str(port), "TZ": "Etc/GMT-14"}, port)  # POSIX sign: this is UTC+14
    local_today = (datetime.now(timezone.utc) + timedelta(hours=14)).date()

    backups = wait_for("financeer-*.db", project / "data" / "backups")
    assert [b.name for b in backups] == [f"financeer-{local_today}.db"]
