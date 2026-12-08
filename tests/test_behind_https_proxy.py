"""Behind a TLS-terminating proxy (`tailscale serve`), the app never names its own host.

The proxy serves https://<tailnet name> and forwards plain HTTP to the app. If the app
wrote absolute URLs from the request it sees, they would start with http:// and the
browser would block them as mixed content (issue #17). Root-relative URLs work
whatever scheme the browser used, so the app's host should never appear in what it sends.
"""
import pytest
from fastapi.testclient import TestClient

from tests.actions import category_id

TAILNET_HOST = "financeer.example-tailnet.ts.net"
FORWARDED = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "100.64.0.7",
             "X-Forwarded-Host": TAILNET_HOST}
HTMX = {"HX-Request": "true"}

PAGES = ["/", "/transactions", "/categories", "/categories/groups", "/categories/saved",
         "/settings", "/oauth-return"]


@pytest.fixture
def proxied(app, fake_plaid):
    """A client whose requests arrive the way `tailscale serve` forwards them."""
    fake_plaid.add("tx-cafe", date="2026-12-05", amount="12.84", name="CORNER CAFE",
                   merchant_name="Corner Cafe", category="FOOD_AND_DRINK")
    with TestClient(app, base_url=f"http://{TAILNET_HOST}", headers=FORWARDED,
                    follow_redirects=False) as c:
        c.post("/sync?month=2026-12")
        yield c


def assert_never_names_host(response):
    assert TAILNET_HOST not in response.headers.get("location", "")
    assert TAILNET_HOST not in response.text


@pytest.mark.parametrize("path", PAGES)
def test_pages_link_the_app_root_relatively(proxied, path):
    response = proxied.get(path)
    assert response.status_code == 200
    assert '"/static/app.js"' in response.text
    assert_never_names_host(response)


def test_redirects_are_root_relative(proxied):
    cafe_category = category_id(proxied, "Dining out")
    redirects = [
        proxied.post("/sync?month=2026-12"),
        proxied.post("/transactions/tx-cafe/category?month=2026-12",
                     data={"category_id": cafe_category}),
        proxied.post("/categories", data={"name": "Pets", "type": "spending", "group_id": ""}),
        proxied.post("/settings/refresh"),
    ]
    for response in redirects:
        assert response.is_redirect, response.request.url
        assert response.headers["location"].startswith("/"), response.headers["location"]
        assert_never_names_host(response)


def test_a_trailing_slash_never_sends_the_browser_to_http(proxied):
    response = proxied.get("/settings/")
    assert_never_names_host(response)


def test_htmx_fragments_never_name_the_host(proxied):
    cafe_category = category_id(proxied, "Dining out")
    fragments = [
        proxied.post("/transactions/tx-cafe/category?month=2026-12",
                     data={"category_id": cafe_category}, headers=HTMX),
        proxied.get(f"/transactions/tx-cafe/scope?category_id={cafe_category}", headers=HTMX),
        proxied.post("/categories", data={"name": "Pets", "type": "spending", "group_id": ""},
                     headers=HTMX),
    ]
    for response in fragments:
        assert response.status_code in (200, 204), response.request.url
        assert_never_names_host(response)
