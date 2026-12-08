"""The container: built and run with the compose file, as the README describes.

These tests build the image and start real containers, so they are slow and
need Docker. They run only when FINANCEER_DOCKER_TESTS=1 is set:

    FINANCEER_DOCKER_TESTS=1 uv run pytest tests/test_docker.py

Each run works on a copy of the project in a temporary folder, with a fake
environment file and no `data/` folder (the container creates it), never the
real ones.
"""
import os
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.skipif(
    os.environ.get("FINANCEER_DOCKER_TESTS") != "1",
    reason="Docker tests are slow; set FINANCEER_DOCKER_TESTS=1 to run them",
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FAKE_SECRET = "fake-secret-must-not-be-in-the-image"
NOT_COPIED = shutil.ignore_patterns(
    ".git", ".venv", "data", "screenshots", ".env", ".env.*", "__pycache__", ".pytest_cache"
)


class ComposeProject:
    """A copy of the project, run with `docker compose` under its own project name."""

    def __init__(self, folder: Path, port: int):
        self.folder = folder
        self.url = f"http://127.0.0.1:{port}"
        self.name = f"financeer-test-{uuid.uuid4().hex[:8]}"

    def compose(self, *args: str) -> str:
        result = subprocess.run(
            ["docker", "compose", "-p", self.name, *args],
            cwd=self.folder, capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    def up(self) -> None:
        self.compose("up", "-d", "--build", "--wait")
        deadline = time.monotonic() + 30
        while True:
            try:
                if httpx.get(self.url).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("the container did not serve the app:\n" + self.compose("logs"))
            time.sleep(0.5)

    def python(self, code: str) -> str:
        """Run Python inside the running app container."""
        return self.compose("exec", "-T", "app", "python", "-c", code)


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "financeer"
    shutil.copytree(PROJECT_ROOT, folder, ignore=NOT_COPIED)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # The same file a user writes from .env_example, with fake values only.
    (folder / ".env").write_text(
        "PLAID_CLIENT_ID=fake-client-id\n"
        f"PLAID_SECRET={FAKE_SECRET}\n"
        "PLAID_ACCESS_TOKEN=\n"
        "PLAID_ENV=sandbox\n"
        "FINANCEER_DATA_DIR=data\n"
        "FINANCEER_HOST=127.0.0.1\n"
        f"FINANCEER_PORT={port}\n"
        f"FINANCEER_UID={os.getuid()}\n"
        f"FINANCEER_GID={os.getgid()}\n"
    )
    project = ComposeProject(folder, port)
    yield project
    project.compose("down", "--rmi", "local")


def test_container_serves_the_app(project, page, screenshot):
    project.up()

    page.goto(project.url)
    expect(page.get_by_role("heading", level=1)).to_have_text("Budget")
    screenshot("budget")
    for name in ["Transactions", "Categories", "Settings"]:
        page.get_by_role("navigation").get_by_role("link", name=name).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(name)
        screenshot(name.lower())


def test_database_lives_in_the_mounted_folder_and_survives_recreating_the_container(project):
    project.up()
    data = project.folder / "data"
    assert (data / "financeer.db").is_file()
    # Created by the container, but the folder and the app's database belong
    # to the user it runs the app as (not root).
    for path in (data, data / "financeer.db"):
        assert (path.stat().st_uid, path.stat().st_gid) == (os.getuid(), os.getgid())
    project.python(
        "import sqlite3; c = sqlite3.connect('/data/financeer.db');"
        "c.execute('CREATE TABLE marker (note TEXT)');"
        "c.execute(\"INSERT INTO marker VALUES ('kept')\"); c.commit()"
    )

    project.compose("down")
    project.up()

    out = project.python(
        "import sqlite3;"
        "print(sqlite3.connect('/data/financeer.db').execute('SELECT note FROM marker').fetchone()[0])"
    )
    assert out.strip() == "kept"


def test_no_secret_is_baked_into_the_image(project):
    project.up()

    # The environment file is passed in at run time, never copied into the image.
    files = project.compose("exec", "-T", "app", "sh", "-c", "ls -a /app")
    assert ".env" not in files.split()
    image = project.compose("images", "-q", "app").strip()
    built_env = subprocess.run(
        ["docker", "image", "inspect", image, "--format", "{{json .Config.Env}}"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert FAKE_SECRET not in built_env
    grep = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "grep", image, "-rl", FAKE_SECRET, "/app"],
        capture_output=True, text=True,
    )
    assert grep.returncode == 1, grep.stdout  # 1 = no file contains it


def test_the_owners_time_zone_from_the_environment_file_sets_the_days(project):
    """UTC+14 is always a day or more ahead of UTC-12: the daily backup's date shows the zone is used."""
    with (project.folder / ".env").open("a") as env:
        env.write("TZ=Etc/GMT-14\n")  # POSIX sign: this is UTC+14
    project.up()
    local_today = project.python(
        "import datetime; print((datetime.datetime.now(datetime.timezone.utc)"
        " + datetime.timedelta(hours=14)).date())").strip()

    deadline = time.monotonic() + 30
    backups = []
    while time.monotonic() < deadline and not backups:
        backups = sorted(p.name for p in (project.folder / "data" / "backups").glob("financeer-*.db"))
        time.sleep(0.5)
    assert backups == [f"financeer-{local_today}.db"]
