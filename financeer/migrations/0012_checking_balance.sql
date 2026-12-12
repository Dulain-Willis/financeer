-- The Checking balance: the checking account's `available` balance as Plaid
-- last cached it, read on every successful sync. One row per account (one
-- checking account is assumed for now). as_of is when the app read it.
CREATE TABLE checking_balances (
    account_id      TEXT    PRIMARY KEY,
    available_cents INTEGER NOT NULL,
    as_of           TEXT    NOT NULL
);
