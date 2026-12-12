"""Funds: creating a Fund and the Funds page (ticket #22)."""
from tests.html import rows
from tests.conftest import both_funds_layouts  # noqa: F401  (every test runs in both Funds layouts)

HX = {"HX-Request": "true"}


def funds_table(client) -> list[dict]:
    return [{k: v for k, v in r.items() if k != "id"} for r in rows(client.get("/funds").text)
            if r["id"].startswith("fund-")]


def test_a_new_fund_is_listed_with_its_target_and_monthly_contribution(client):
    response = client.post("/funds", data={"name": "Car", "target": "1,000", "monthly": "100"},
                           follow_redirects=False)

    assert response.status_code == 303 and response.headers["location"] == "/funds"
    assert funds_table(client) == [
        {"name": "Car", "balance": "$0.00", "target": "$1,000.00", "monthly": "+$100.00 on the 1st"}]


def test_a_fund_without_a_monthly_contribution_says_so(client):
    client.post("/funds", data={"name": "Christmas", "target": "600", "monthly": ""})
    client.post("/funds", data={"name": "Emergency", "target": "$5,000.50"})

    assert funds_table(client) == [
        {"name": "Christmas", "balance": "$0.00", "target": "$600.00", "monthly": "No monthly contribution"},
        {"name": "Emergency", "balance": "$0.00", "target": "$5,000.50", "monthly": "No monthly contribution"},
    ]


def test_the_funds_page_is_in_the_navbar_between_transactions_and_categories(client):
    html = client.get("/").text

    assert html.index('href="/transactions"') < html.index('href="/funds"') < html.index('href="/categories"')
    assert 'aria-current="page"' in client.get("/funds").text.split('href="/funds"')[1].split(">")[0]


def test_with_no_funds_the_page_says_how_to_start(client):
    assert "No funds yet" in client.get("/funds").text


def test_htmx_gets_the_new_list_and_a_toast(client):
    response = client.post("/funds", data={"name": "Car", "target": "1000"}, headers=HX)

    assert response.status_code == 200
    assert '"Created Car."' in response.headers["HX-Trigger"]
    assert [r["name"] for r in rows(response.text) if r["id"].startswith("fund-")] == ["Car"]


def test_a_missing_name_or_target_is_refused_with_a_message(client):
    no_name = client.post("/funds", data={"name": "  ", "target": "1000"}, headers=HX)
    no_target = client.post("/funds", data={"name": "Car", "target": ""}, headers=HX)
    zero_target = client.post("/funds", data={"name": "Car", "target": "0"}, headers=HX)
    plain = client.post("/funds", data={"name": "Car", "target": ""})

    assert no_name.status_code == no_target.status_code == zero_target.status_code == plain.status_code == 422
    assert "Enter a name for the fund." in no_name.text
    assert "Enter a target, like 1000." in no_target.text and "Enter a target, like 1000." in zero_target.text
    assert "Enter a target, like 1000." in plain.text
    assert funds_table(client) == []


def test_amounts_that_are_not_amounts_are_refused(client):
    bad_target = client.post("/funds", data={"name": "Car", "target": "lots"}, headers=HX)
    negative = client.post("/funds", data={"name": "Car", "target": "-5"}, headers=HX)
    bad_monthly = client.post("/funds", data={"name": "Car", "target": "1000", "monthly": "12.345"}, headers=HX)

    assert bad_target.status_code == negative.status_code == bad_monthly.status_code == 422
    assert "Enter a target, like 1000." in bad_target.text and "Enter a target, like 1000." in negative.text
    assert "Enter a monthly amount, like 100, or leave it empty." in bad_monthly.text
    assert funds_table(client) == []


def test_a_fund_name_is_unique_among_all_categories(client):
    client.post("/funds", data={"name": "Car", "target": "1000"})

    taken_by_fund = client.post("/funds", data={"name": "car", "target": "500"}, headers=HX)
    taken_by_category = client.post("/funds", data={"name": "Groceries", "target": "500"}, headers=HX)
    category_named_like_fund = client.post("/categories", data={"name": "CAR", "type": "spending"}, headers=HX)

    assert taken_by_fund.status_code == taken_by_category.status_code == 422
    assert "A category with that name already exists" in taken_by_fund.text
    assert category_named_like_fund.status_code == 422
    assert [f["name"] for f in funds_table(client)] == ["Car"]


def fund_id(client, name: str) -> int:
    return next(int(r["id"].removeprefix("fund-")) for r in rows(client.get("/funds").text)
                if r["id"].startswith("fund-") and r["name"] == name)


def test_funds_stay_out_of_categories_groups_budgets_and_the_category_picker(client, fake_plaid):
    from tests.actions import picker, set_category

    fake_plaid.add("food", date="2026-12-04", amount="40", name="MARKET")
    client.post("/sync")
    set_category(client, "food", "Groceries")
    client.post("/funds", data={"name": "Car", "target": "1000", "monthly": "100"})

    categories_page = client.get("/categories").text
    groups_tab = client.get("/categories/groups").text
    budget_page = client.get("/?month=2026-12").text
    picked = [c["name"] for s in picker(client)["sections"] if s["label"] != "Funds" for c in s["categories"]]

    assert "Car" not in [r.get("name") for r in rows(categories_page)]
    assert "Car" not in groups_tab
    budget_rows = [r["name"] for r in rows(budget_page) if r["id"].startswith(("category-", "group-"))]
    assert "Car" not in budget_rows and "Groceries" in budget_rows  # only in its Funds section (#36)
    assert "Car" not in picked  # only in the picker's own Funds section (#26)
    assert [(r["name"], r["categories"]) for r in rows(groups_tab)] == [("Needs", "5"), ("Wants", "3")]


def test_a_fund_never_gets_a_category_budget_or_a_group(client):
    from tests.actions import group_id

    client.post("/funds", data={"name": "Car", "target": "1000"})
    car = fund_id(client, "Car")

    budgeted = client.post(f"/categories/{car}/budget", data={"budget": "200"}, headers=HX)
    regrouped = client.post(f"/categories/{car}", headers=HX,
                            data={"name": "Car", "type": "spending", "group_id": group_id(client, "Needs")})

    assert budgeted.status_code == regrouped.status_code == 422
    assert "Only Spending categories have a budget." in budgeted.text
    assert "Car" not in [r["name"] for r in rows(client.get("/?month=2026-12").text)
                         if r["id"].startswith(("category-", "group-"))]
    assert "Car" not in client.get("/categories/groups").text
    assert [f["name"] for f in funds_table(client)] == ["Car"]
