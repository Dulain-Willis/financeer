"""Monthly fund contributions on the 1st (ticket #32).

After the daily sync, the daily jobs set aside each Fund's Monthly fund
contribution, once per month, as soon as the app is up on or after the 1st.
The tests move the app's clock by hand (see tests/test_daily.py).
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from financeer.app import create_app
from tests.conftest import FAKE_ACCESS_TOKEN
from tests.html import rows
from tests.test_daily import CHECK_EVERY, Clock, settle, wait_until
from tests.test_fund_contributions import cards, contribute, fund_id, new_fund


@pytest.fixture
def clock():
    return Clock(datetime(2026, 11, 20, 9, 0))


@pytest.fixture
def daily_app(db_path, fake_plaid, clock):
    fake_plaid.set_checking_balance("1000.00")
    return create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                      clock=clock, daily_jobs_every=CHECK_EVERY)


def fund_row(client, name: str) -> dict:
    return next(r for r in rows(client.get("/funds").text) if r["id"].startswith("fund-") and r["name"] == name)


def balance(client, name: str) -> str:
    return fund_row(client, name)["balance"]


def synced(fake_plaid, times: int):
    wait_until(lambda: len(fake_plaid.sync_calls) >= times)
    settle()


def test_on_the_1st_each_fund_gets_its_monthly_amount(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")
        new_fund(client, "Trip", "500", monthly="50")
        new_fund(client, "Wedding", "300")  # no monthly contribution

        clock.now = datetime(2026, 12, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$200.00")

        assert balance(client, "Trip") == "$50.00"
        assert balance(client, "Wedding") == "$0.00"
        assert cards(client)["available"] == "$750.00"


def test_a_monthly_contribution_adds_only_what_fits_under_the_target(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        car = new_fund(client, "Car", "1000", monthly="200")
        contribute(client, car, "900")

        clock.now = datetime(2026, 12, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$1,000.00")
        settle()

        assert balance(client, "Car") == "$1,000.00"
        assert cards(client)["available"] == "$0.00"


def test_it_runs_once_a_month_not_every_day(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")

        clock.now = datetime(2026, 12, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$200.00")
        for day in range(2, 32):  # every day of December, a sync each day
            clock.now = datetime(2026, 12, day, 0, 5)
            synced(fake_plaid, day)
        assert balance(client, "Car") == "$200.00"

        clock.now = datetime(2027, 1, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$400.00")
        settle()
        assert balance(client, "Car") == "$400.00"


def test_a_month_the_app_was_down_on_the_1st_runs_when_it_is_back(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")

    clock.now = datetime(2026, 12, 3, 14, 0)  # down from Nov 20 until Dec 3
    with TestClient(daily_app) as client:
        wait_until(lambda: balance(client, "Car") == "$200.00")
        settle()
        assert balance(client, "Car") == "$200.00"


def test_it_runs_when_the_app_first_runs_on_the_3rd(db_path, fake_plaid):
    clock = Clock(datetime(2026, 12, 3, 8, 0))
    fake_plaid.set_checking_balance("1000.00")
    first_run = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN, clock=clock)
    with TestClient(first_run) as client:  # no daily jobs yet: the owner sets a Fund up
        client.post("/sync")
        new_fund(client, "Car", "1000", monthly="200")

    clock.now = datetime(2027, 1, 3, 8, 0)  # the daily jobs first run a month later, on the 3rd
    daily = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                       clock=clock, daily_jobs_every=CHECK_EVERY)
    with TestClient(daily) as client:
        wait_until(lambda: balance(client, "Car") == "$200.00")
        settle()
        assert balance(client, "Car") == "$200.00"


def test_a_restart_does_not_run_it_twice(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")
        clock.now = datetime(2026, 12, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$200.00")

    for hours in (1, 30, 200):  # restarts the same day and later that month
        clock.now = datetime(2026, 12, 1) + timedelta(hours=hours)
        with TestClient(daily_app) as client:
            settle()
            assert balance(client, "Car") == "$200.00"


def test_a_fund_created_mid_month_gets_its_first_contribution_on_the_next_1st(daily_app, fake_plaid, clock):
    clock.now = datetime(2026, 12, 15, 9, 0)
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")
        clock.now = datetime(2026, 12, 16, 9, 0)
        synced(fake_plaid, 2)
        assert balance(client, "Car") == "$0.00"

        clock.now = datetime(2027, 1, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$200.00")


def test_a_fund_created_before_the_months_step_ran_still_waits_for_the_next_1st(db_path, fake_plaid):
    clock = Clock(datetime(2026, 12, 2, 8, 0))  # the app runs without daily jobs on the 2nd
    fake_plaid.set_checking_balance("1000.00")
    with TestClient(create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                               clock=clock)) as client:
        client.post("/sync")
        new_fund(client, "Car", "1000", monthly="200")

    clock.now = datetime(2026, 12, 3, 8, 0)
    daily = create_app(db_path=db_path, plaid=fake_plaid, access_token=FAKE_ACCESS_TOKEN,
                       clock=clock, daily_jobs_every=CHECK_EVERY)
    with TestClient(daily) as client:
        synced(fake_plaid, 2)
        assert balance(client, "Car") == "$0.00"


def test_a_fund_at_its_target_shows_full_and_its_monthly_contribution_paused(daily_app, fake_plaid, clock):
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        car = new_fund(client, "Car", "300", monthly="200")
        new_fund(client, "Trip", "1000", monthly="50")
        contribute(client, car, "150")

        clock.now = datetime(2026, 12, 1, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$300.00")

        car_row, trip_row = fund_row(client, "Car"), fund_row(client, "Trip")
        assert car_row["full"] == "Full"
        assert car_row["monthly"] == "+$200.00 on the 1st · paused, target reached"
        assert "full" not in trip_row or not trip_row["full"]
        assert trip_row["monthly"] == "+$50.00 on the 1st"

        clock.now = datetime(2027, 1, 1, 0, 5)
        synced(fake_plaid, 3)
        assert balance(client, "Car") == "$300.00"
        assert balance(client, "Trip") == "$100.00"


def test_nothing_is_set_aside_when_available_cannot_cover_every_fund(daily_app, fake_plaid, clock):
    fake_plaid.set_checking_balance("300.00")
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")
        new_fund(client, "Trip", "1000", monthly="150")

        clock.now = datetime(2026, 12, 1, 0, 5)
        synced(fake_plaid, 2)
        assert (balance(client, "Car"), balance(client, "Trip")) == ("$0.00", "$0.00")

        fake_plaid.set_checking_balance("2000.00")  # a paycheck later that month: no retry on its own
        clock.now = datetime(2026, 12, 2, 0, 5)
        synced(fake_plaid, 3)
        assert (balance(client, "Car"), balance(client, "Trip")) == ("$0.00", "$0.00")


def test_a_month_waits_for_the_first_checking_balance(daily_app, fake_plaid, clock):
    fake_plaid.set_checking_balance(None)  # the bank reports no balance yet
    with TestClient(daily_app) as client:
        synced(fake_plaid, 1)
        new_fund(client, "Car", "1000", monthly="200")

        clock.now = datetime(2026, 12, 1, 0, 5)
        synced(fake_plaid, 2)
        assert balance(client, "Car") == "$0.00"

        fake_plaid.set_checking_balance("1000.00")
        clock.now = datetime(2026, 12, 2, 0, 5)
        wait_until(lambda: balance(client, "Car") == "$200.00")
