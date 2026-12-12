"""Every page renders inside the shared shell with the app's navigation."""
import re

import pytest

PAGES = {
    "/": "Budget",
    "/transactions": "Transactions",
    "/funds": "Funds",
    "/categories": "Categories",
    "/settings": "Settings",
}


def nav_labels(html: str) -> list[str]:
    """The navigation items in order: link text, or aria-label for icon links."""
    nav = re.search(r"<nav.*?</nav>", html, re.S).group(0)
    labels = []
    for attrs, text in re.findall(r'<a class="nav-link[^"]*"([^>]*)>(.*?)</a>', nav, re.S):
        aria = re.search(r'aria-label="([^"]+)"', attrs)
        labels.append(aria.group(1) if aria else text.strip())
    return labels


def test_home_page_is_budget(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "<h1" in response.text and ">Budget</h1>" in response.text


@pytest.mark.parametrize("path,title", PAGES.items())
def test_each_page_renders_with_navigation_in_order(client, path, title):
    response = client.get(path)
    assert response.status_code == 200
    assert f">{title}</h1>" in response.text
    assert nav_labels(response.text) == ["Budget", "Transactions", "Funds", "Categories", "Settings"]


@pytest.mark.parametrize("path", ["/static/app.js", "/static/app.css"])
def test_static_files_are_revalidated_so_a_deploy_reaches_open_browsers(client, path):
    # Without this a browser may keep running last deploy's app.js against the new pages.
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    # no-cache still lets the browser keep its copy: an unchanged file costs a 304.
    again = client.get(path, headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
