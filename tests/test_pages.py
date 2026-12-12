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
