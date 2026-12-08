"""Browser check: Connect, the slot warning, Refresh now and the Reconnect banner.

Plaid Link's script is replaced by a stand-in: it never reaches Plaid and
"signs in" at once, handing the page a public token the fake Plaid knows.
"""
import pytest
from playwright.sync_api import expect

from financeer.app import create_app
from tests.conftest import NOW

PLAID_LINK_STAND_IN = """
window.Plaid = {
  create(options) {
    window.plaidLinkOptions = options;
    return { open() { setTimeout(() => options.onSuccess(%r, {institution: {name: "Fake Bank"}}), 50); } };
  },
};
"""


@pytest.fixture
def app(db_path, fake_plaid):
    """No token in the environment: a new user."""
    return create_app(db_path=db_path, plaid=fake_plaid, access_token="", clock=lambda: NOW)


@pytest.fixture
def plaid_link(page, fake_plaid):
    """Serve the stand-in instead of cdn.plaid.com's Link script."""
    def serve(route):
        route.fulfill(content_type="application/javascript",
                      body=PLAID_LINK_STAND_IN % fake_plaid.next_public_token())
    page.route("https://cdn.plaid.com/**", serve)


def test_connect_then_slot_warning_then_reconnect(live_server, page, screenshot, fake_plaid, plaid_link):
    page.goto(live_server + "/settings")
    expect(page.get_by_text("Not connected")).to_be_visible()
    screenshot("not-connected")

    page.get_by_role("button", name="Connect a bank").click()
    expect(page.get_by_text("Connected", exact=True)).to_be_visible()
    expect(page.get_by_text("Fake Bank")).to_be_visible()
    expect(page.get_by_role("button", name="Connect a bank")).to_have_count(0)
    assert fake_plaid.link_token_calls == [{"access_token": None, "redirect_uri": None}]
    assert len(fake_plaid.issued_access_tokens) == 1

    fake_plaid.add("tx-1", date="2026-12-03", amount="4.50", name="CORNER CAFE")
    page.get_by_role("button", name="Refresh now").click()
    expect(page.get_by_text("Synced: 1 new transaction")).to_be_visible()
    expect(page.get_by_text("Last synced: Dec 15, 9:30 AM")).to_be_visible()
    screenshot("connected")

    # A brand-new connection sits behind the slot warning.
    page.get_by_text("Connect a different bank (advanced)").click()
    page.get_by_role("button", name="Connect a new bank...").click()
    dialog = page.get_by_role("dialog", name="Use up a Plaid slot?")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("slots cannot be given back")
    expect(dialog.get_by_role("button", name="Continue to Plaid")).to_be_disabled()
    dialog.get_by_label("I understand this uses a slot").check()
    expect(dialog.get_by_role("button", name="Continue to Plaid")).to_be_enabled()
    screenshot("slot-warning")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    assert len(fake_plaid.link_token_calls) == 1  # cancelling never asked Plaid

    # The bank login expires: a banner on every page offers Reconnect.
    fake_plaid.expire_login()
    page.get_by_role("button", name="Refresh now").click()
    page.goto(live_server + "/")
    banner = page.locator("#reconnect-banner")
    expect(banner).to_contain_text("Your bank login has expired")
    screenshot("reconnect-banner")

    fake_plaid.fix_login()  # what the owner does inside Plaid Link
    banner.get_by_role("button", name="Reconnect").click()
    expect(page).to_have_url(live_server + "/settings")
    expect(page.locator("#reconnect-banner")).to_have_count(0)
    expect(page.get_by_text("Last synced: Dec 15, 9:30 AM")).to_be_visible()
    assert fake_plaid.link_token_calls[-1]["access_token"] == fake_plaid.issued_access_tokens[0]
    assert len(fake_plaid.issued_access_tokens) == 1  # update mode: no new connection
    screenshot("reconnected")
