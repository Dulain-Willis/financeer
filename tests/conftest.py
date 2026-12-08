import os

# Playwright's Chromium lives inside the project's .venv (installed with the
# same setting), not in a global cache.
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")
