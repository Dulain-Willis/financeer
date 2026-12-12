-- Monthly runs (ticket #32): one row per month whose Monthly fund
-- contributions have been handled, so the monthly step runs exactly once per
-- month, even across restarts. month is 'YYYY-MM'.
--
-- status:
--   done     the contributions were set aside (or none were due)
--   waiting  Available could not cover them all: nothing was set aside and the
--            month waits for the owner's decision (ticket #33)
--   skipped  the owner chose to skip the month (ticket #33)
-- due_cents / available_cents: what was due and what was Available when the
-- step ran (what a "short on the 1st" banner says).
CREATE TABLE monthly_runs (
    month           TEXT    PRIMARY KEY,
    status          TEXT    NOT NULL CHECK (status IN ('done', 'waiting', 'skipped')),
    ran_at          TEXT    NOT NULL,  -- ISO time, by the app's clock
    due_cents       INTEGER NOT NULL,
    available_cents INTEGER NOT NULL
);
