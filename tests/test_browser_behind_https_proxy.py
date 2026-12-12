"""Browser check: the app works on an HTTPS page served by a TLS-terminating proxy (issue #17).

Like `tailscale serve`, a small proxy terminates TLS with a throwaway self-signed
certificate and pipes plain HTTP to the live server. Chromium resolves a made-up,
non-loopback host name to it, because http://127.0.0.1 counts as trustworthy and
would never be blocked as mixed content.
"""
import asyncio
import shutil
import socket
import ssl
import subprocess
import threading
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.test_browser_categorize import arrange_bank, tx_row

PROXY_HOST = "financeer.example-tailnet.test"


def self_signed_cert(folder):
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", f"/CN={PROXY_HOST}", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True)
    return cert, key


async def _pipe(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        writer.close()


@pytest.fixture
def https_proxy(live_server, tmp_path):
    """Serves https://PROXY_HOST:<port>, forwarding plain HTTP to the live server; yields the port."""
    if not shutil.which("openssl"):
        pytest.skip("openssl is needed to make a self-signed certificate")
    cert, key = self_signed_cert(tmp_path)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    upstream = urlsplit(live_server)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    loop = asyncio.new_event_loop()
    ready = threading.Event()
    stop = asyncio.Event()

    async def handle(client_reader, client_writer):
        try:
            app_reader, app_writer = await asyncio.open_connection(upstream.hostname, upstream.port)
        except OSError:
            client_writer.close()
            return
        await asyncio.gather(_pipe(client_reader, app_writer), _pipe(app_reader, client_writer))

    async def serve():
        server = await asyncio.start_server(handle, "127.0.0.1", port, ssl=tls)
        ready.set()
        async with server:
            await stop.wait()

    thread = threading.Thread(target=lambda: loop.run_until_complete(serve()), daemon=True)
    thread.start()
    assert ready.wait(10), "TLS proxy did not start"
    yield port
    loop.call_soon_threadsafe(stop.set)
    thread.join(timeout=10)


@pytest.fixture
def https_page(https_proxy, browser):
    """A Chromium page that reaches PROXY_HOST through the TLS proxy, plus its console messages.
    Its own Chromium (for the host rule), launched from the session's Playwright: a second
    sync_playwright() would clash with the one the other browser tests run in."""
    proxied = browser.browser_type.launch(args=[f"--host-resolver-rules=MAP {PROXY_HOST} 127.0.0.1"])
    context = proxied.new_context(ignore_https_errors=True, viewport={"width": 1280, "height": 800})
    page = context.new_page()
    console = []
    page.on("console", lambda message: console.append(message.text))
    yield page, f"https://{PROXY_HOST}:{https_proxy}", console
    proxied.close()


def test_category_dropdown_works_on_an_https_page(https_page, fake_plaid):
    page, base_url, console = https_page
    arrange_bank(fake_plaid)
    page.goto(base_url + "/transactions")
    page.get_by_role("button", name="Refresh now").click()
    expect(tx_row(page, "tx-rent")).to_be_visible()

    tx_row(page, "tx-rent").locator(".cat-btn").click()
    expect(page.locator(".cat-pop")).to_be_visible()

    mixed = [text for text in console if "Mixed Content" in text]
    assert mixed == []
