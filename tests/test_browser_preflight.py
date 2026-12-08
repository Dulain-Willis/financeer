"""Pre-flight: headless Chromium runs here, opens a page and saves a screenshot."""
from pathlib import Path

import pytest
from playwright.sync_api import Error, sync_playwright

SCREENSHOTS = Path(__file__).resolve().parent.parent / "screenshots"


def test_headless_browser_takes_screenshot():
    SCREENSHOTS.mkdir(exist_ok=True)
    out = SCREENSHOTS / "preflight.png"
    out.unlink(missing_ok=True)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as e:
            pytest.fail(
                "Chromium could not start. If a system library is missing, the "
                "owner must install it once with: "
                "sudo .venv/bin/playwright install-deps chromium\n" + str(e)
            )
        page = browser.new_page()
        page.set_content("<h1>financeer pre-flight</h1>")
        assert page.inner_text("h1") == "financeer pre-flight"
        page.screenshot(path=str(out))
        browser.close()
    assert out.stat().st_size > 0
