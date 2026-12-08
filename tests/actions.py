"""What the owner does in the app, as HTTP requests (the same ones the pages send).

Tests use these to arrange a state through the app's routes, never by
writing to the database.
"""
import json
import re


def picker(client, month: str = "2026-12") -> dict:
    """The category dropdown's contents on the Transactions page:
    {"sections": [{"label": ..., "categories": [{"id", "name"}]}], "groups": [{"id", "name"}]}."""
    html = client.get(f"/transactions?month={month}").text
    data = re.search(r'<script type="application/json" id="picker-data">(.*?)</script>', html, re.S)
    return json.loads(data.group(1))


def category_id(client, name: str) -> int:
    for section in picker(client)["sections"]:
        for category in section["categories"]:
            if category["name"] == name:
                return category["id"]
    raise AssertionError(f"no category {name!r} in the dropdown")


def group_id(client, name: str) -> int:
    return next(g["id"] for g in picker(client)["groups"] if g["name"] == name)


def set_category(client, plaid_id: str, name: str):
    """Pick a category in a transaction's dropdown."""
    return client.post(f"/transactions/{plaid_id}/category",
                       data={"category_id": category_id(client, name)}, headers={"HX-Request": "true"})


def set_note(client, plaid_id: str, note: str):
    return client.post(f"/transactions/{plaid_id}/note", data={"note": note}, headers={"HX-Request": "true"})
